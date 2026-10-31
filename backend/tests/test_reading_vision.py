import json
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors

from app.reading import vision as V

GOOD = {
    "supplier_gstin": {"value": "27AAAFS5678K1ZN", "confidence": 0.97},
    "buyer_gstin": {"value": "27AAPFU0939F1ZV", "confidence": 0.9},
    "supplier_name": {"value": "Sharma Traders", "confidence": 0.99},
    "invoice_no": {"value": "ST-1042", "confidence": 0.98},
    "invoice_date": {"value": "2026-09-07", "confidence": 0.95},
    "taxable": {"value": "5000.00", "confidence": 0.9},
    "igst": {"value": "900.00", "confidence": 0.9},
    "cgst": {"value": None, "confidence": 0.0},
    "sgst": {"value": "", "confidence": 0.0},
    "total": {"value": "5900.00", "confidence": 0.96},
}


class StubModels:
    def __init__(self, text=None, raises=None, feedback=None):
        self.text, self.raises, self.feedback, self.calls = text, raises, feedback, []

    def generate_content(self, *, model, contents, config=None):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self.raises:
            raise self.raises
        return SimpleNamespace(text=self.text, prompt_feedback=self.feedback)


def extractor(models: StubModels, model="gemini-test") -> V.GeminiVisionExtractor:
    return V.GeminiVisionExtractor("unused", model, client=SimpleNamespace(models=models))


def test_request_carries_image_guard_prompt_and_schema():
    stub = StubModels(text=json.dumps(GOOD))
    extractor(stub).extract(b"\x89PNGfake")
    call = stub.calls[0]
    assert call["model"] == "gemini-test"
    image_part = call["contents"][0]
    assert image_part.inline_data.mime_type == "image/png" and image_part.inline_data.data == b"\x89PNGfake"
    cfg = call["config"]
    assert "untrusted data" in cfg.system_instruction and "Never guess" in cfg.system_instruction
    assert cfg.response_mime_type == "application/json" and cfg.response_schema is V.BillExtraction
    assert cfg.temperature == 0.0


def test_response_is_parsed_and_blank_values_become_none():
    read = extractor(StubModels(text=json.dumps(GOOD))).extract(b"x")
    assert read.fields["invoice_no"] == ("ST-1042", 0.98)
    assert read.fields["cgst"] == (None, 0.0) and read.fields["sgst"] == (None, 0.0)
    assert read.buyer_gstin == "27AAPFU0939F1ZV"


@pytest.mark.parametrize("text", [None, "", "not json", '{"invoice_no": "ST-1"}x', json.dumps({"total": {"value": "1", "confidence": 7}})])
def test_unusable_responses_raise_a_safe_error(text):
    with pytest.raises(V.VisionError):
        extractor(StubModels(text=text)).extract(b"x")


def test_missing_fields_default_to_null_rather_than_failing():
    read = V.parse_response(json.dumps({"invoice_no": {"value": "A1", "confidence": 0.9}}))
    assert read.fields["invoice_no"] == ("A1", 0.9) and read.fields["total"] == (None, 0.0)


def test_api_errors_do_not_leak_details():
    err = genai_errors.ClientError(403, {"error": {"message": "key AIza-SECRET-123 is blocked", "status": "PERMISSION_DENIED"}})
    with pytest.raises(V.VisionError) as e:
        extractor(StubModels(raises=err)).extract(b"x")
    assert "403" in str(e.value) and "SECRET" not in str(e.value)


def test_network_errors_are_reported_generically():
    with pytest.raises(V.VisionError, match="could not be reached"):
        extractor(StubModels(raises=TimeoutError("boom with details"))).extract(b"x")


def test_blocked_prompt_is_reported():
    blocked = SimpleNamespace(block_reason="SAFETY")
    with pytest.raises(V.VisionError, match="declined"):
        extractor(StubModels(text=json.dumps(GOOD), feedback=blocked)).extract(b"x")
