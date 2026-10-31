"""Turn an uploaded file (JPG, PNG or PDF) into pixel arrays and PNG bytes for the reading stages."""
import cv2
import pymupdf  # PyMuPDF
import numpy as np

MAX_PDF_PAGES = 2  # the first pages carry the invoice header, parties and totals
PDF_DPI = 200


class UnreadableFile(Exception):
    pass


def load_pages(data: bytes, content_type: str) -> list[np.ndarray]:
    """BGR images, one per page (a JPG/PNG is a single page)."""
    if content_type == "application/pdf":
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as e:  # PyMuPDF raises several error types for damaged files
            raise UnreadableFile("The PDF could not be opened.") from e
        pages = []
        for page in list(doc)[:MAX_PDF_PAGES]:
            pix = page.get_pixmap(dpi=PDF_DPI, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            pages.append(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        if not pages:
            raise UnreadableFile("The PDF has no pages.")
        return pages
    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise UnreadableFile("The image could not be decoded.")
    return [img]


def to_png(img: np.ndarray, max_side: int = 2000) -> bytes:
    """PNG bytes for the vision model; very large scans are scaled down first."""
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise UnreadableFile("The image could not be re-encoded.")
    return buf.tobytes()
