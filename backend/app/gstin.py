"""GSTIN validation: format, state code and check character (spec A2)."""
import re

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_FORMAT = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]$")

# Valid GST state / UT codes.
STATE_CODES = {
    *(f"{i:02d}" for i in range(1, 39)),  # 01-38 (28 = old Andhra Pradesh, 37 = current, 38 = Ladakh)
    "97",  # Other Territory
    "99",  # Centre Jurisdiction
}


def normalize(gstin: str) -> str:
    return "".join(gstin.split()).upper()


def check_char(first14: str) -> str:
    """GSTIN check character: mod-36 weighted sum over the first 14 characters."""
    total = 0
    for i, ch in enumerate(first14):
        factor = 1 if i % 2 == 0 else 2
        product = _CHARS.index(ch) * factor
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def validate(gstin: str) -> str | None:
    """Return None if valid, else a clear error message."""
    g = normalize(gstin)
    if len(g) != 15:
        return "GSTIN must be exactly 15 characters."
    if not _FORMAT.match(g):
        return "GSTIN format is wrong. Expected 2 digits, 5 letters, 4 digits, 1 letter, 1 letter or digit, 'Z', 1 check character."
    if g[:2] not in STATE_CODES:
        return f"State code {g[:2]} is not a valid GST state code."
    if check_char(g[:14]) != g[14]:
        return "GSTIN check character does not match. Please re-check for a typing mistake."
    return None
