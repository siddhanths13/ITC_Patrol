import pytest

from app import gstin


def make(prefix14: str) -> str:
    return prefix14 + gstin.check_char(prefix14)


def test_generated_gstin_is_valid():
    assert gstin.validate(make("27AAPFU0939F1Z")) is None


def test_known_real_format_gstin():
    # Widely published sample GSTIN (Maharashtra)
    assert gstin.validate("27AAPFU0939F1ZV") is None


def test_lowercase_and_spaces_normalised():
    assert gstin.validate(" 27aapfu0939f1zv ") is None


def test_wrong_check_char():
    assert "check character" in gstin.validate("27AAPFU0939F1ZX")


def test_wrong_length():
    assert "15 characters" in gstin.validate("27AAPFU0939F1Z")


def test_bad_state_code():
    bad = make("00AAPFU0939F1Z")
    assert "State code" in gstin.validate(bad)


@pytest.mark.parametrize("g", ["27AAPFU0939F1AV", "2AAAPFU0939F1ZV", "27AAPFU09391FZV"])
def test_bad_format(g):
    assert "format" in gstin.validate(g)
