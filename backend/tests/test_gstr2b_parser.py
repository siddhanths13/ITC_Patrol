import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.parsers import gstr2b

FIX = Path(__file__).parent / "fixtures"
XLSX = (FIX / "gstr2b_2026-09.xlsx").read_bytes()
JSON = (FIX / "gstr2b_2026-09.json").read_bytes()
EXPECTED = json.loads((FIX / "expected_2026-09.json").read_text())


def key(r):
    return (r.supplier_gstin, r.invoice_no_clean, r.invoice_date)


def test_xlsx_and_json_give_identical_rows():
    x, j = gstr2b.parse_xlsx(XLSX), gstr2b.parse_json(JSON)
    assert sorted(x.rows, key=key) == sorted(j.rows, key=key)
    assert len(x.rows) == EXPECTED["gstr2b_invoice_count"]


def test_metadata_read_from_both():
    for parsed in (gstr2b.parse_xlsx(XLSX), gstr2b.parse_json(JSON)):
        assert parsed.recipient_gstin == EXPECTED["shop_gstin"]
        assert parsed.period == "2026-09"


@pytest.mark.parametrize("parse", [gstr2b.parse_xlsx, gstr2b.parse_json])
def test_multi_rate_invoice_is_summed(parse):
    rows = {r.invoice_no: r for r in parse(XLSX if parse is gstr2b.parse_xlsx else JSON).rows}
    bp = rows["BP/2209"]
    assert (bp.taxable, bp.cgst, bp.sgst, bp.igst) == (Decimal("10000.00"), Decimal("660.00"), Decimal("660.00"), Decimal("0.00"))
    assert bp.invoice_value == Decimal("11320.00")


@pytest.mark.parametrize("parse", [gstr2b.parse_xlsx, gstr2b.parse_json])
def test_itc_blocked_and_cleaned_numbers(parse):
    rows = {r.invoice_no: r for r in parse(XLSX if parse is gstr2b.parse_xlsx else JSON).rows}
    assert rows["ST-1060"].itc_available is False and "17(5)" in rows["ST-1060"].reason
    assert rows["ST-1042"].itc_available is True
    assert rows["EO/MH/7731"].invoice_no_clean == "EOMH7731"
    assert rows["EO/MH/7731"].invoice_date == date(2026, 9, 3)


def test_json_without_data_wrapper_and_item_less_invoice():
    doc = {"docdata": {"b2b": [{"ctin": "27AABCE1234F1Z5", "trdnm": "X", "inv": [
        {"inum": "A1", "dt": "01-09-2026", "val": 118, "txval": 100, "cgst": 9, "sgst": 9, "itcavl": "Y"}]}]}}
    p = gstr2b.parse_json(json.dumps(doc).encode())
    assert p.rows[0].taxable == Decimal("100.00") and p.rows[0].cgst == Decimal("9.00")
    assert p.recipient_gstin is None and p.period is None


def test_xlsx_tolerates_extra_columns_and_blank_rows():
    from io import BytesIO

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "B2B"
    ws.append(["junk", "above"])
    ws.append(["Extra", "GSTIN of supplier", "Invoice number", "Invoice Date", "Taxable Value (₹)", "Central Tax(₹)", "Surprise"])
    ws.append([])
    ws.append(["", "27AABCE1234F1Z5", "inv 001", "05/09/2026", "1,000.50", "90", "?"])
    buf = BytesIO()
    wb.save(buf)
    p = gstr2b.parse_xlsx(buf.getvalue())
    r = p.rows[0]
    assert r.invoice_no_clean == "INV001" and r.taxable == Decimal("1000.50") and r.cgst == Decimal("90.00")
    assert r.invoice_date == date(2026, 9, 5)


@pytest.mark.parametrize(
    "fn,data,msg",
    [
        (gstr2b.parse_json, b'{"hello": 1}', "docdata"),
        (gstr2b.parse_json, b"nope", "could not be read"),
        (gstr2b.parse_xlsx, b"PK\x03\x04junk", "could not be opened"),
    ],
)
def test_clear_errors(fn, data, msg):
    with pytest.raises(gstr2b.ParseError, match=msg):
        fn(data)


def test_xlsx_without_b2b_sheet():
    from io import BytesIO

    from openpyxl import Workbook

    buf = BytesIO()
    Workbook().save(buf)
    with pytest.raises(gstr2b.ParseError, match="B2B"):
        gstr2b.parse_xlsx(buf.getvalue())
