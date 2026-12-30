"""Bill reading pipeline: quality check -> QR -> vision -> cross-checks. No database, no network of its own.

Policy: a value is written to the bill only when it is confident enough. Anything doubtful is kept as a
*suggestion* for the owner to confirm, never silently used. Nothing is guessed.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app import gstin as gstin_mod
from app.config import settings
from app.matching.clean import clean_gstin, clean_invoice_no, to_money
from app.parsers.gstr2b import ParseError, parse_date
from app.reading import images, qr, quality
from app.reading.ocr import OcrEngine
from app.reading.vision import FIELD_NAMES, VisionError, VisionExtractor

AMOUNTS = ("taxable", "igst", "cgst", "sgst", "cess", "total")
TAXES = ("igst", "cgst", "sgst")
LABEL = {
    "supplier_gstin": "Supplier GSTIN", "supplier_name": "Supplier name", "invoice_no": "Invoice number",
    "invoice_date": "Invoice date", "taxable": "Taxable value", "igst": "IGST", "cgst": "CGST", "sgst": "SGST", "cess": "Cess",
    "total": "Invoice total",
}
READ, NEEDS_RETAKE, UNREAD = "read", "needs_retake", "unread"


@dataclass
class Candidate:
    value: str
    confidence: float
    source: str  # qr | qr+vision | vision
    accepted: bool = False


@dataclass
class ReadResult:
    status: str
    fields: dict[str, Candidate] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    buyer_gstin: str | None = None
    buyer_gstin_confidence: float = 0.0
    buyer_gstin_source: str = "vision"
    supplier_email: str | None = None
    supplier_email_confidence: float = 0.0

    @property
    def doubtful(self) -> list[str]:
        return [n for n, c in self.fields.items() if not c.accepted]

    def accepted_values(self) -> dict[str, str]:
        return {n: c.value for n, c in self.fields.items() if c.accepted}


def _normalise(name: str, value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    value = str(value).strip()
    try:
        if name == "supplier_gstin":
            return clean_gstin(value)
        if name == "invoice_date":
            return parse_date(value).isoformat()
        if name in AMOUNTS:
            return str(to_money(value))
    except (ValueError, ParseError):
        return None
    return value


def _same(name: str, a: str, b: str) -> bool:
    return clean_invoice_no(a) == clean_invoice_no(b) if name == "invoice_no" else a.casefold() == b.casefold()


def _ocr_variants(name: str, value: str) -> list[str]:
    if name == "supplier_gstin":
        return [value.upper()]
    if name == "invoice_no":
        return [clean_invoice_no(value)]
    if name == "invoice_date":
        d = date.fromisoformat(value)
        return [d.strftime(f) for f in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y")]
    if name in AMOUNTS:
        d = Decimal(value)
        out = [f"{d:.2f}", f"{d:,.2f}"]
        if d == d.to_integral_value():
            out += [f"{d:.0f}", f"{d:,.0f}"]
        return out
    return []


class BillReader:
    def __init__(
        self,
        vision: VisionExtractor | None,
        ocr: OcrEngine | None = None,
        min_confidence: float | None = None,
        min_sharpness: float | None = None,
        min_side: int | None = None,
    ):
        self.vision, self.ocr = vision, ocr
        self.min_confidence = settings.read_min_confidence if min_confidence is None else min_confidence
        self.min_sharpness = settings.blur_min_sharpness if min_sharpness is None else min_sharpness
        self.min_side = settings.min_image_side_px if min_side is None else min_side

    def read(self, data: bytes, content_type: str) -> ReadResult:
        try:
            pages = images.load_pages(data, content_type)
        except images.UnreadableFile as e:
            return ReadResult(UNREAD, notes=[str(e)])
        page = pages[0]

        problem = quality.assess(page, self.min_side).problem(self.min_sharpness)
        qr_data = next((q for q in (qr.decode(p) for p in pages) if q), None)
        if problem and qr_data is None:
            return ReadResult(NEEDS_RETAKE, notes=[problem])

        result = ReadResult(READ)
        vision_fields: dict[str, tuple[str | None, float]] = {}
        if problem:
            result.notes.append(problem + " Only the QR code could be read.")
        elif self.vision is not None:
            try:
                got = self.vision.extract(images.to_png(page))
                vision_fields, result.buyer_gstin = got.fields, got.buyer_gstin
                result.buyer_gstin_confidence = got.buyer_gstin_confidence
                result.supplier_email = got.supplier_email
                result.supplier_email_confidence = got.supplier_email_confidence
            except VisionError as e:
                result.notes.append(str(e))
        else:
            result.notes.append("Automatic reading is not configured, so only the QR code (if any) was read.")

        self._merge(result, qr_data, vision_fields)
        if qr_data and qr_data.buyer_gstin:
            result.buyer_gstin = qr_data.buyer_gstin
            result.buyer_gstin_confidence = 1.0
            result.buyer_gstin_source = "qr"
        if result.buyer_gstin:
            if gstin_mod.validate(result.buyer_gstin) is not None:
                result.notes.append(f"Buyer GSTIN read from the bill ({result.buyer_gstin}) is not a valid GSTIN and needs checking.")
                result.buyer_gstin_confidence = 0.0
            result.buyer_gstin = clean_gstin(result.buyer_gstin)
        self._validate(result)
        if self.ocr is not None and not problem:
            self._ocr_check(result, page)
        for c in result.fields.values():
            c.accepted = c.confidence >= self.min_confidence
        if not result.fields:
            result.status = UNREAD
            result.notes.append("Nothing could be read from this bill. Please enter the fields by hand.")
        return result

    # --- stages ---

    def _merge(self, result: ReadResult, qr_data: qr.QrData | None, vision: dict[str, tuple[str | None, float]]) -> None:
        from_qr = {}
        if qr_data:
            from_qr = {
                "supplier_gstin": qr_data.supplier_gstin, "invoice_no": qr_data.invoice_no,
                "invoice_date": qr_data.invoice_date.isoformat() if qr_data.invoice_date else None, "total": qr_data.total,
            }
        for name in FIELD_NAMES:
            q = _normalise(name, from_qr.get(name))
            v_raw, v_conf = vision.get(name, (None, 0.0))
            v = _normalise(name, v_raw)
            if v_raw is not None and v is None:
                result.notes.append(f"{LABEL[name]}: the value read ({v_raw!r}) is not in a usable format, so it was dropped.")
            if q:
                agrees = v is not None and _same(name, q, v)
                if v is not None and not agrees:
                    result.notes.append(f"{LABEL[name]}: the printed text read as {v}, but the QR code says {q}. The QR code value was used.")
                result.fields[name] = Candidate(q, 1.0, "qr+vision" if agrees else "qr")
            elif v:
                result.fields[name] = Candidate(v, v_conf, "vision")

    def _lower(self, result: ReadResult, names: list[str], note: str) -> None:
        hit = False
        for n in names:
            c = result.fields.get(n)
            if c and c.source != "qr" and c.source != "qr+vision":
                c.confidence = min(c.confidence, 0.5)
                hit = True
        if hit:
            result.notes.append(note)

    def _validate(self, result: ReadResult) -> None:
        f = result.fields
        g = f.get("supplier_gstin")
        if g and gstin_mod.validate(g.value) is not None:
            g.confidence = 0.0
            result.notes.append(f"The supplier GSTIN read from the bill ({g.value}) is not a valid GSTIN, so it was not used.")

        def amount(n: str) -> Decimal | None:
            return Decimal(f[n].value) if n in f else None

        one = Decimal("1.00")
        igst, cgst, sgst, taxable, total = (amount(n) for n in ("igst", "cgst", "sgst", "taxable", "total"))
        if igst and (cgst or sgst):
            self._lower(result, list(TAXES), "The bill shows IGST together with CGST/SGST, which cannot both apply. Please check the taxes.")
        if cgst is not None and sgst is not None and abs(cgst - sgst) > one:
            self._lower(result, ["cgst", "sgst"], f"CGST ({cgst}) and SGST ({sgst}) should be equal. Please check them.")
        cess = amount("cess")
        taxes = [a for a in (igst, cgst, sgst, cess) if a is not None]
        if taxable is not None and total is not None and taxes:
            expected = taxable + sum(taxes, Decimal(0))
            if abs(expected - total) > one:
                self._lower(
                    result,
                    ["taxable", *TAXES, "total"],
                    f"Taxable value plus taxes ({expected}) does not equal the invoice total ({total}). Please check the amounts.",
                )

    def _ocr_check(self, result: ReadResult, page) -> None:
        raw = self.ocr.text(page)
        spaced = re.sub(r"\s+", "", raw).upper()
        cleaned = clean_invoice_no(raw) if raw else ""
        for name, c in result.fields.items():
            if c.source != "vision":
                continue
            variants = _ocr_variants(name, c.value)
            haystack = cleaned if name == "invoice_no" else spaced
            if variants and not any(v.replace(" ", "").upper() in haystack for v in variants):
                c.confidence *= 0.5
                result.notes.append(f"{LABEL[name]} ({c.value}) was not found in the OCR text of the bill, so it needs checking.")
