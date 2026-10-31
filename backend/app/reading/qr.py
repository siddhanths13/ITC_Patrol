"""Read the GST e-invoice QR code, when the bill has one. Exact data, so it beats anything read by a model.

The QR on an e-invoice is a JWT whose payload holds a JSON string with SellerGstin, BuyerGstin, DocNo, DocDt and
TotInvVal. We decode the payload but do not verify NIC's signature, so treat the values as exact reads of what
is printed in the code, not as proof the invoice is genuine. Tax breakup is not in the QR; that comes from the
vision stage.
"""
import base64
import json
from dataclasses import dataclass
from datetime import date, datetime

import cv2
import numpy as np

from app.matching.clean import clean_gstin, to_money


@dataclass(frozen=True)
class QrData:
    supplier_gstin: str | None = None
    buyer_gstin: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    total: str | None = None  # 2-decimal rupees as text


def _b64url(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _date(text: object) -> date | None:
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(text).strip(), fmt).date()
        except ValueError:
            continue
    return None


def parse_payload(text: str) -> QrData | None:
    """Accept the JWT form used on real e-invoices, or a bare JSON object with the same keys."""
    text = text.strip()
    try:
        if text.count(".") == 2 and not text.startswith("{"):
            body = json.loads(_b64url(text.split(".")[1]))
            data = body.get("data", body)
            if isinstance(data, str):
                data = json.loads(data)
        else:
            data = json.loads(text)
    except (ValueError, UnicodeDecodeError, IndexError):
        return None
    if not isinstance(data, dict) or not (data.get("SellerGstin") or data.get("DocNo")):
        return None
    try:
        total = str(to_money(data["TotInvVal"])) if data.get("TotInvVal") is not None else None
    except ValueError:
        total = None
    return QrData(
        supplier_gstin=clean_gstin(str(data["SellerGstin"])) if data.get("SellerGstin") else None,
        buyer_gstin=clean_gstin(str(data["BuyerGstin"])) if data.get("BuyerGstin") else None,
        invoice_no=str(data["DocNo"]).strip() if data.get("DocNo") else None,
        invoice_date=_date(data["DocDt"]) if data.get("DocDt") else None,
        total=total,
    )


def decode(img: np.ndarray) -> QrData | None:
    """Try the image as is, then enlarged and sharpened: dense e-invoice codes are small on the page."""
    detector = cv2.QRCodeDetector()
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    attempts = [img, gray, cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)]
    for candidate in attempts:
        try:
            text, _, _ = detector.detectAndDecode(candidate)
        except cv2.error:
            continue
        if text and (parsed := parse_payload(text)):
            return parsed
    return None
