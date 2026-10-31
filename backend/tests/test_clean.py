from decimal import Decimal

import pytest

from app.matching import clean


def test_dashes_and_slashes_equal():
    assert clean.clean_invoice_no("EO-MH-7731") == clean.clean_invoice_no("EO/MH/7731") == "EOMH7731"


@pytest.mark.parametrize("raw,expected", [("00123", "123"), (" inv 007 ", "INV007"), ("000", "0"), ("a/b-c", "ABC")])
def test_invoice_cleaning(raw, expected):
    assert clean.clean_invoice_no(raw) == expected


def test_gstin():
    assert clean.clean_gstin(" 27aapfu0939f1zv ") == "27AAPFU0939F1ZV"


def test_supplier_name():
    assert clean.clean_supplier_name("Eastern Office Supplies Pvt. Ltd.") == "eastern office supplies"
    assert clean.clean_supplier_name("Bright Packaging LLP") == "bright packaging"
    assert clean.clean_supplier_name("ACME Private Limited") == "acme"


def test_money():
    assert clean.to_money("1,234.505") == Decimal("1234.51")
    assert clean.to_money(None) == Decimal("0.00")
    assert clean.to_money("") == Decimal("0.00")
    with pytest.raises(ValueError):
        clean.to_money("abc")
