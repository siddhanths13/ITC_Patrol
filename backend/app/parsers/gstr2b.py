"""GSTR-2B parser: portal Excel or JSON -> identical normalized rows.

Only the B2B section (invoices from registered suppliers) is read. Credit notes (B2B-CDNR) and the other
sections are ignored for now. The real portal layout must be confirmed against one real file (spec, step 7);
everything layout-specific lives in this module.
"""
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.matching.clean import clean_gstin, clean_invoice_no, to_money

ZERO = Decimal("0.00")


class ParseError(Exception):
    """Raised with a message that is safe to show the owner."""


@dataclass
class Gstr2bRow:
    supplier_gstin: str
    supplier_name: str
    invoice_no: str
    invoice_no_clean: str
    invoice_date: date
    invoice_value: Decimal = ZERO
    taxable: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    itc_available: bool = True
    reason: str = ""
    irn: str = ""


@dataclass
class ParsedGstr2b:
    rows: list[Gstr2bRow]
    recipient_gstin: str | None = None
    period: str | None = None  # YYYY-MM when the file says which month it is for
    warnings: list[str] = field(default_factory=list)


# ---------- shared helpers ----------

_DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%Y", "%d-%b-%y", "%d.%m.%Y")


def parse_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ParseError(f"Could not read invoice date {text!r}.")


def _truthy_itc(value: object) -> bool:
    return str(value or "").strip().lower() in {"y", "yes", "true"}


def _period_from_rtnprd(value: object) -> str | None:
    m = re.fullmatch(r"(\d{2})(\d{4})", str(value or "").strip())
    return f"{m.group(2)}-{m.group(1)}" if m else None


def _merge(rows: list[Gstr2bRow]) -> list[Gstr2bRow]:
    """One row per invoice. A bill with several tax rates arrives as several lines and is summed."""
    merged: dict[tuple[str, str, date], Gstr2bRow] = {}
    for r in rows:
        key = (r.supplier_gstin, r.invoice_no_clean, r.invoice_date)
        cur = merged.get(key)
        if cur is None:
            merged[key] = r
            continue
        cur.invoice_value += r.invoice_value
        cur.taxable += r.taxable
        cur.igst += r.igst
        cur.cgst += r.cgst
        cur.sgst += r.sgst
        cur.cess += r.cess
        cur.itc_available = cur.itc_available and r.itc_available
        cur.reason = cur.reason or r.reason
    return list(merged.values())


def _row(gstin: str, name: str, inum: str, dt: object, **kw) -> Gstr2bRow:
    inum = str(inum).strip()
    if not inum:
        raise ParseError("A row has no invoice number.")
    return Gstr2bRow(
        supplier_gstin=clean_gstin(gstin),
        supplier_name=name.strip(),
        invoice_no=inum,
        invoice_no_clean=clean_invoice_no(inum),
        invoice_date=parse_date(dt),
        **kw,
    )


# ---------- JSON ----------

def parse_json(data: bytes) -> ParsedGstr2b:
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise ParseError("The JSON file could not be read.")
    root = doc.get("data", doc) if isinstance(doc, dict) else None
    docdata = root.get("docdata") if isinstance(root, dict) else None
    if not isinstance(docdata, dict):
        raise ParseError("This does not look like a GSTR-2B JSON (no 'docdata' section).")

    rows: list[Gstr2bRow] = []
    for supplier in docdata.get("b2b") or []:
        gstin, name = supplier.get("ctin", ""), supplier.get("trdnm", "")
        for inv in supplier.get("inv") or []:
            # Tax amounts sit on the items (one per rate); fall back to the invoice level if there are none.
            items = inv.get("items") or [inv]
            try:
                money = {
                    k: sum((to_money(i.get(k)) for i in items), ZERO) for k in ("txval", "igst", "cgst", "sgst", "cess")
                }
                value = to_money(inv.get("val")) if inv.get("val") is not None else (
                    money["txval"] + money["igst"] + money["cgst"] + money["sgst"] + money["cess"]
                )
                rows.append(
                    _row(
                        gstin, name, inv.get("inum", ""), inv.get("dt"),
                        invoice_value=value, taxable=money["txval"], igst=money["igst"], cgst=money["cgst"],
                        sgst=money["sgst"], cess=money["cess"], itc_available=_truthy_itc(inv.get("itcavl")),
                        reason=str(inv.get("rsn") or ""), irn=str(inv.get("irn") or ""),
                    )
                )
            except ValueError as e:
                raise ParseError(f"Invoice {inv.get('inum')!r}: {e}")
    return ParsedGstr2b(
        rows=_merge(rows),
        recipient_gstin=clean_gstin(root["gstin"]) if root.get("gstin") else None,
        period=_period_from_rtnprd(root.get("rtnprd")),
    )


# ---------- Excel ----------

def _norm(header: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(header or "").lower())


# normalized header text -> field. Matched exactly first, then by prefix, so "Invoice Value(₹)" works.
_XLSX_COLUMNS = {
    "gstinofsupplier": "gstin",
    "tradelegalname": "name",
    "invoicenumber": "inum",
    "invoicedate": "date",
    "invoicevalue": "value",
    "taxablevalue": "txval",
    "integratedtax": "igst",
    "centraltax": "cgst",
    "stateuttax": "sgst",
    "cess": "cess",
    "itcavailability": "itc",
    "reason": "reason",
    "irn": "irn",
}
_REQUIRED = {"gstin", "inum", "date", "txval"}


def _map_columns(header_row: tuple) -> dict[str, int]:
    cols: dict[str, int] = {}
    for idx, cell in enumerate(header_row):
        n = _norm(cell)
        if not n:
            continue
        field_ = _XLSX_COLUMNS.get(n) or next((f for key, f in _XLSX_COLUMNS.items() if len(key) > 4 and n.startswith(key)), None)
        if field_ and field_ not in cols:
            cols[field_] = idx
    return cols


def parse_xlsx(data: bytes) -> ParsedGstr2b:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ParseError("The Excel file could not be opened.")
    sheet = next((wb[n] for n in wb.sheetnames if _norm(n) == "b2b"), None)
    if sheet is None:
        raise ParseError("No 'B2B' sheet found. Please upload the GSTR-2B Excel downloaded from the GST portal.")

    all_rows = list(sheet.iter_rows(values_only=True))
    header_at = next((i for i, r in enumerate(all_rows) if any(_norm(c) == "gstinofsupplier" for c in r)), None)
    if header_at is None:
        raise ParseError("The B2B sheet has no 'GSTIN of supplier' column.")
    cols = _map_columns(all_rows[header_at])
    missing = _REQUIRED - cols.keys()
    if missing:
        raise ParseError(f"The B2B sheet is missing columns: {', '.join(sorted(missing))}.")

    def cell(r: tuple, name: str):
        i = cols.get(name)
        return r[i] if i is not None and i < len(r) else None

    # Header-block metadata (recipient GSTIN, period) lives above the table.
    recipient = period = None
    for r in all_rows[:header_at]:
        label = _norm(r[0]) if r else ""
        if label == "gstin" and len(r) > 1 and r[1]:
            recipient = clean_gstin(str(r[1]))
        elif label == "returnperiod" and len(r) > 1:
            period = _period_from_rtnprd(r[1])

    rows: list[Gstr2bRow] = []
    for n, r in enumerate(all_rows[header_at + 1 :], start=header_at + 2):
        gstin = clean_gstin(str(cell(r, "gstin") or ""))
        if len(gstin) != 15:  # group-header rows, blanks, totals
            continue
        try:
            money = {k: to_money(cell(r, k)) for k in ("txval", "igst", "cgst", "sgst", "cess")}
            value = to_money(cell(r, "value")) if cell(r, "value") not in (None, "") else sum(money.values(), ZERO)
            rows.append(
                _row(
                    gstin, str(cell(r, "name") or ""), cell(r, "inum") or "", cell(r, "date"),
                    invoice_value=value, taxable=money["txval"], igst=money["igst"], cgst=money["cgst"],
                    sgst=money["sgst"], cess=money["cess"], itc_available=_truthy_itc(cell(r, "itc")),
                    reason=str(cell(r, "reason") or ""), irn=str(cell(r, "irn") or ""),
                )
            )
        except (ValueError, ParseError) as e:
            raise ParseError(f"Row {n} of the B2B sheet: {e}")
    # Invoice value repeats on every line of a multi-rate invoice, so recompute it after merging.
    merged = _merge(rows)
    for r in merged:
        r.invoice_value = r.taxable + r.igst + r.cgst + r.sgst + r.cess
    return ParsedGstr2b(rows=merged, recipient_gstin=recipient, period=period)


def parse(data: bytes, kind: str) -> ParsedGstr2b:
    if kind == "xlsx":
        return parse_xlsx(data)
    if kind == "json":
        return parse_json(data)
    raise ParseError("Unsupported GSTR-2B file type.")
