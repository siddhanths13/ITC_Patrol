"""OCR cross-check hook.

If an OCR engine is plugged in, every value the vision model read (and QR did not) must also appear in the OCR
text, or its confidence is halved and it is flagged. No engine is bundled yet: PaddleOCR and RapidOCR are heavy
CPU/ONNX installs, and their result APIs should be wired up and tested against real bills first. Until then this
stage is skipped and the other cross-checks (QR, GSTIN checksum, arithmetic) apply.

An engine is anything with `text(img) -> str`.
"""
from typing import Protocol

import numpy as np


class OcrEngine(Protocol):
    def text(self, img: np.ndarray) -> str: ...


def load_engine() -> OcrEngine | None:
    return None
