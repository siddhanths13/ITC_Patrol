"""Is the picture good enough to read? (B5: blurry bills are marked 'needs retake'.)"""
from dataclasses import dataclass

import cv2
import numpy as np

REFERENCE_WIDTH = 1000


@dataclass(frozen=True)
class Quality:
    sharpness: float
    too_small: bool

    def problem(self, min_sharpness: float) -> str | None:
        if self.too_small:
            return "The picture is too small to read. Please upload a larger image."
        if self.sharpness < min_sharpness:
            return "The picture is blurry. Please retake it in better light, holding the camera steady."
        return None


def assess(img: np.ndarray, min_side: int) -> Quality:
    """Variance of the Laplacian, measured at a fixed width so big and small images are comparable."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if w != REFERENCE_WIDTH:
        gray = cv2.resize(gray, (REFERENCE_WIDTH, max(1, int(h * REFERENCE_WIDTH / w))), interpolation=cv2.INTER_AREA)
    return Quality(sharpness=float(cv2.Laplacian(gray, cv2.CV_64F).var()), too_small=min(h, w) < min_side)
