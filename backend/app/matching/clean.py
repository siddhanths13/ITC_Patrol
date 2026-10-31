"""Cleaning rules applied before any comparison (spec, matching rules)."""
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_INVOICE_STRIP = re.compile(r"[\s/\-]")
_NAME_PUNCT = re.compile(r"[^a-z0-9]+")
_NAME_DROP = {"pvt", "ltd", "llp"}


def clean_gstin(value: str) -> str:
    return "".join(value.split()).upper()


def clean_invoice_no(value: str) -> str:
    """EO-MH-7731 and EO/MH/7731 both become EOMH7731; leading zeros dropped."""
    text = _INVOICE_STRIP.sub("", value.upper())
    stripped = text.lstrip("0")
    return stripped or text[:1]


def clean_supplier_name(value: str) -> str:
    text = _NAME_PUNCT.sub(" ", value.lower())
    text = re.sub(r"\bprivate limited\b", " ", text)
    return " ".join(w for w in text.split() if w not in _NAME_DROP)


def to_money(value: object) -> Decimal:
    """Rupees to 2 decimals. Accepts numbers or strings like '1,234.50'; blanks are zero."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return Decimal("0.00")
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise ValueError(f"Not an amount: {value!r}")
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
