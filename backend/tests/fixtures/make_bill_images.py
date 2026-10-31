"""Renders printable sample bill images for the September 2026 fixtures.

Run from backend/:  uv run --with pillow python tests/fixtures/make_bill_images.py

Values come from expected_2026-09.json, so each image agrees with the GSTR-2B fixture except where a
bill is meant to differ (see README in the output folder).
"""
import base64
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).parent
OUT = HERE / "bills"
EXP = json.loads((HERE / "expected_2026-09.json").read_text())

W, H = 900, 1200
INK, GREY, LINE = (25, 25, 25), (110, 110, 110), (190, 190, 190)

ADDRESS = {
    "Eastern Office Supplies Pvt Ltd": "14, Ghodbunder Road, Thane, Maharashtra 400607",
    "Sharma Traders": "Shop 7, Market Yard, Pune, Maharashtra 411037",
    "Bright Packaging LLP": "Plot 22, Peenya Industrial Area, Bengaluru, Karnataka 560058",
}
ITEMS = {
    "EO/MH/7700": [("A4 copier paper, 500 sheets", 40, 100.00), ("Stapler pins, box", 100, 60.00)],
    "ST-1042": [("Stationery assortment", 1, 5000.00)],
    "BP/2209": [("Corrugated cartons 12 x 10 x 8 in", 400, 20.00, 12), ("Printed bubble wrap roll", 20, 100.00, 18)],
    "ST-1051": [("Office chairs, mesh back", 2, 3500.00)],
    "EO/MH/7790": [("Whiteboard 4 x 3 ft", 3, 1000.00)],
    "EO-MH-7731": [("Laser toner cartridge", 4, 2500.00)],
}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size, index=1 if bold and path.endswith(".ttc") else 0)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def money(v) -> str:
    return f"{Decimal(str(v)):,.2f}"


# Bills that carry a GST e-invoice style QR (large suppliers); the rest must be read from the printed text.
WITH_QR = {"bill1", "bill6"}


def qr_payload(bill: dict) -> str:
    """Unsigned JWT-shaped payload like a real e-invoice QR: header.payload.signature, payload.data is a JSON string."""
    def b64(obj) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode()).decode().rstrip("=")

    data = {
        "SellerGstin": bill["supplier_gstin"], "BuyerGstin": EXP["shop_gstin"], "DocNo": bill["invoice_no"],
        "DocTyp": "INV", "DocDt": date.fromisoformat(bill["invoice_date"]).strftime("%d/%m/%Y"),
        "TotInvVal": float(bill["total"]),
    }
    return f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'data': json.dumps(data, separators=(',', ':')), 'iss': 'SAMPLE'})}.c2lnbmF0dXJl"


def draw_qr(img: Image.Image, bill: dict) -> None:
    code = qrcode.QRCode(box_size=4, border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
    code.add_data(qr_payload(bill))
    code.make(fit=True)
    qr_img = code.make_image(fill_color="black", back_color="white").convert("RGB")
    x, y = W - 50 - qr_img.width, 780
    img.paste(qr_img, (x, y))
    ImageDraw.Draw(img).text((x, y + qr_img.height + 6), "e-invoice QR (sample)", font=font(14), fill=GREY)


def render(bill: dict) -> Image.Image:
    img = Image.new("RGB", (W, H), (252, 252, 250))
    d = ImageDraw.Draw(img)
    f = {k: font(s, b) for k, (s, b) in {"h1": (34, True), "h2": (22, True), "b": (20, False), "bb": (20, True), "s": (16, False)}.items()}
    y = 50

    d.text((50, y), bill["supplier_name"].upper(), font=f["h1"], fill=INK)
    y += 48
    d.text((50, y), ADDRESS.get(bill["supplier_name"], "Maharashtra, India"), font=f["s"], fill=GREY)
    y += 26
    d.text((50, y), f"GSTIN: {bill['supplier_gstin']}", font=f["bb"], fill=INK)
    y += 50
    d.line((50, y, W - 50, y), fill=INK, width=3)
    y += 22
    d.text((50, y), "TAX INVOICE", font=f["h2"], fill=INK)
    y += 50

    inv_date = date.fromisoformat(bill["invoice_date"]).strftime("%d-%m-%Y")
    d.text((50, y), "Invoice No:", font=f["b"], fill=GREY)
    d.text((200, y), bill["invoice_no"], font=f["bb"], fill=INK)
    d.text((520, y), "Date:", font=f["b"], fill=GREY)
    d.text((590, y), inv_date, font=f["bb"], fill=INK)
    y += 60

    d.text((50, y), "Bill to", font=f["s"], fill=GREY)
    y += 24
    d.text((50, y), "Patel General Store", font=f["bb"], fill=INK)
    y += 28
    d.text((50, y), f"GSTIN: {EXP['shop_gstin']}", font=f["b"], fill=INK)
    y += 60

    # Table header
    cols = [50, 410, 490, 610, 720]
    d.rectangle((50, y, W - 50, y + 36), fill=(235, 235, 232))
    for x, label in zip(cols, ["Description", "Qty", "Rate", "GST %", "Amount"]):
        d.text((x + 8, y + 8), label, font=f["bb"], fill=INK)
    y += 36
    for item in ITEMS[bill["invoice_no"]]:
        desc, qty, rate = item[:3]
        pct = item[3] if len(item) > 3 else 18
        amount = qty * rate
        for x, text in zip(cols, [desc, str(qty), money(rate), f"{pct}%", money(amount)]):
            d.text((x + 8, y + 10), text, font=f["b"], fill=INK)
        y += 44
        d.line((50, y, W - 50, y), fill=LINE, width=1)
    y += 24

    def row(label: str, value, strong: bool = False) -> None:
        nonlocal y
        d.text((560, y), label, font=f["bb" if strong else "b"], fill=INK if strong else GREY)
        text = money(value)
        d.text((W - 50 - d.textlength(text, font=f["bb" if strong else "b"]), y), text, font=f["bb" if strong else "b"], fill=INK)
        y += 34

    row("Taxable value", bill["taxable"])
    for label, key in (("CGST", "cgst"), ("SGST", "sgst"), ("IGST", "igst")):
        if Decimal(bill[key]) > 0:
            row(label, bill[key])
    d.line((560, y, W - 50, y), fill=INK, width=2)
    y += 10
    row("Total", bill["total"], strong=True)

    if bill["file"] in WITH_QR:
        draw_qr(img, bill)
    y = H - 150
    d.line((50, y, W - 50, y), fill=LINE, width=1)
    d.text((50, y + 16), "Goods once sold will not be taken back. Subject to local jurisdiction.", font=f["s"], fill=GREY)
    d.text((W - 270, y + 60), "Authorised signatory", font=f["s"], fill=GREY)
    d.text((50, y + 60), "SAMPLE - for testing only", font=f["s"], fill=(180, 60, 60))
    return img


def main() -> None:
    OUT.mkdir(exist_ok=True)
    notes = []
    for i, bill in enumerate(EXP["bills"], start=1):
        img = render(bill)
        ext = "jpg" if i % 2 else "png"  # a mix, so both upload types get exercised
        path = OUT / f"{bill['file']}_{bill['invoice_no'].replace('/', '-')}.{ext}"
        img.save(path, quality=92) if ext == "jpg" else img.save(path)
        notes.append(f"- {path.name}: {bill['supplier_name']}, total {money(bill['total'])} -> expected: {bill['expected']}")
    blurry = render(next(b for b in EXP["bills"] if b["file"] == "bill2")).filter(ImageFilter.GaussianBlur(7))
    blurry.save(OUT / "bill7_blurry_ST-1042.jpg", quality=90)
    notes.append("- bill7_blurry_ST-1042.jpg: a deliberately blurry copy of bill2 -> expected: 'Needs retake (blurry)'")
    (OUT / "README.txt").write_text(
        "Sample bills for September 2026 (upload with gstr2b_2026-09.json or .xlsx, shop GSTIN "
        f"{EXP['shop_gstin']}).\n\n" + "\n".join(notes) + "\n\n"
        "bill4 is the deliberate MISMATCH: the bill shows Rs 8,260 but the supplier filed Rs 7,670 in GSTR-2B.\n"
        "bill5 is not in the GSTR-2B at all (Pending, then Missing after next month's GSTR-2B).\n"
        "bill6 prints its invoice number with dashes but the supplier filed it with slashes (still matches).\n"
        "bill1 and bill6 carry a GST e-invoice style QR code (read exactly); the others are read from the printed text.\n"
        "bill7 is blurry on purpose, to show the 'needs retake' status.\n"
    )
    print("\n".join(notes))


if __name__ == "__main__":
    main()
