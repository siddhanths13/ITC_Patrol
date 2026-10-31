"""Generates the September 2026 sample GSTR-2B (xlsx + json) and the expected results.

Run from backend/:  uv run python tests/fixtures/make_fixtures.py

Layouts imitate the GST portal's GSTR-2B downloads as best known. Replace/extend with a real
(anonymised) file before any pilot - see spec "Test data and the GSTR-2B download".
"""
import json
import sys
from datetime import date
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app import gstin  # noqa: E402

OUT = Path(__file__).parent
SHOP = "27AAPFU0939F1ZV"


def g(prefix14: str) -> str:
    return prefix14 + gstin.check_char(prefix14)


S1 = g("27AABCE1234F1Z")  # Eastern Office Supplies
S2 = g("27AAAFS5678K1Z")  # Sharma Traders
S3 = g("29AABFB4321L1Z")  # Bright Packaging
S4 = g("27AAACM9876P1Z")  # Metro Stationers
NAMES = {
    S1: "Eastern Office Supplies Pvt Ltd",
    S2: "Sharma Traders",
    S3: "Bright Packaging LLP",
    S4: "Metro Stationers",
}

# One entry per tax rate line. (gstin, invoice no as the supplier filed it, date, rate, taxable, igst, cgst, sgst, itc, reason)
B2B_LINES = [
    (S1, "EO/MH/7700", date(2026, 9, 2), 18, "10000.00", "0.00", "900.00", "900.00", "Y", ""),
    (S1, "EO/MH/7731", date(2026, 9, 3), 18, "10000.00", "0.00", "900.00", "900.00", "Y", ""),
    (S2, "ST-1042", date(2026, 9, 7), 18, "5000.00", "900.00", "0.00", "0.00", "Y", ""),
    # Bill BP/2209 carries two tax rates -> two lines, summed before comparing.
    (S3, "BP/2209", date(2026, 9, 9), 12, "8000.00", "0.00", "480.00", "480.00", "Y", ""),
    (S3, "BP/2209", date(2026, 9, 9), 18, "2000.00", "0.00", "180.00", "180.00", "Y", ""),
    # Supplier filed a lower amount than the bill shows -> mismatch.
    (S2, "ST-1051", date(2026, 9, 12), 18, "6500.00", "1170.00", "0.00", "0.00", "Y", ""),
    # ITC blocked, no bill uploaded.
    (S2, "ST-1060", date(2026, 9, 15), 18, "2000.00", "360.00", "0.00", "0.00", "N", "Blocked u/s 17(5)"),
    # Reported to the shop but no bill uploaded -> "In 2B, no bill".
    (S4, "MS/0099", date(2026, 9, 18), 5, "1000.00", "0.00", "25.00", "25.00", "Y", ""),
]

# The six test bills (what the owner uploads) and the result each should give once the matcher exists.
BILLS = [
    dict(file="bill1", supplier_gstin=S1, supplier_name=NAMES[S1], invoice_no="EO/MH/7700", invoice_date="2026-09-02",
         taxable="10000.00", igst="0.00", cgst="900.00", sgst="900.00", total="11800.00", expected="matched"),
    dict(file="bill2", supplier_gstin=S2, supplier_name=NAMES[S2], invoice_no="ST-1042", invoice_date="2026-09-07",
         taxable="5000.00", igst="900.00", cgst="0.00", sgst="0.00", total="5900.00", expected="matched"),
    dict(file="bill3", supplier_gstin=S3, supplier_name=NAMES[S3], invoice_no="BP/2209", invoice_date="2026-09-09",
         taxable="10000.00", igst="0.00", cgst="660.00", sgst="660.00", total="11320.00", expected="matched"),
    dict(file="bill4", supplier_gstin=S2, supplier_name=NAMES[S2], invoice_no="ST-1051", invoice_date="2026-09-12",
         taxable="7000.00", igst="1260.00", cgst="0.00", sgst="0.00", total="8260.00", expected="mismatch"),
    dict(file="bill5", supplier_gstin=S1, supplier_name=NAMES[S1], invoice_no="EO/MH/7790", invoice_date="2026-09-20",
         taxable="3000.00", igst="0.00", cgst="270.00", sgst="270.00", total="3540.00", expected="pending_or_missing"),
    # Bill printed with dashes; the supplier filed it with slashes. Must still match (tier 1).
    dict(file="bill6", supplier_gstin=S1, supplier_name=NAMES[S1], invoice_no="EO-MH-7731", invoice_date="2026-09-03",
         taxable="10000.00", igst="0.00", cgst="900.00", sgst="900.00", total="11800.00", expected="matched"),
]


def write_json() -> None:
    by_supplier: dict[str, dict[str, list]] = {}
    for gst, inum, dt, rate, tx, ig, cg, sg, itc, rsn in B2B_LINES:
        invs = by_supplier.setdefault(gst, {})
        inv = invs.setdefault(
            inum,
            {"inum": inum, "typ": "R", "dt": dt.strftime("%d-%m-%Y"), "val": 0.0, "pos": gst[:2], "rev": "N",
             "itcavl": itc, "rsn": rsn, "diffprcnt": 1, "items": []},
        )
        inv["items"].append({"num": len(inv["items"]) + 1, "rt": rate, "txval": float(tx), "igst": float(ig),
                             "cgst": float(cg), "sgst": float(sg), "cess": 0.0})
        inv["val"] = round(inv["val"] + float(tx) + float(ig) + float(cg) + float(sg), 2)
    b2b = [
        {"ctin": gst, "trdnm": NAMES[gst], "supfildt": "11-10-2026", "supprd": "092026",
         "inv": list(invs.values())}
        for gst, invs in by_supplier.items()
    ]
    doc = {"data": {"gstin": SHOP, "rtnprd": "092026", "version": "1.0", "gendt": "14-10-2026",
                    "docdata": {"b2b": b2b}}}
    (OUT / "gstr2b_2026-09.json").write_text(json.dumps(doc, indent=2))


def write_xlsx() -> None:
    wb = Workbook()
    wb.active.title = "Read me"
    wb.active["A1"] = "Goods and Services Tax - GSTR-2B"
    ws = wb.create_sheet("B2B")
    ws["A1"] = "Goods and Services Tax - GSTR-2B"
    ws["A2"] = "GSTIN"
    ws["B2"] = SHOP
    ws["A3"] = "Return period"
    ws["B3"] = "092026"
    ws["A4"] = "Taxable inward supplies received from registered persons"
    ws.append([])
    ws.append(["", "", "Invoice details", None, None, None, None, None, "Tax Amount", None, None, None, None])
    ws.append([
        "GSTIN of supplier", "Trade/Legal name", "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)",
        "Place of supply", "Supply Attract Reverse Charge", "Rate(%)", "Taxable Value (₹)", "Integrated Tax(₹)",
        "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)", "GSTR-1/IFF/GSTR-5 Period",
        "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability", "Reason", "Applicable % of Tax Rate", "Source", "IRN",
        "IRN Date",
    ])
    for gst, inum, dt, rate, tx, ig, cg, sg, itc, rsn in B2B_LINES:
        value = float(tx) + float(ig) + float(cg) + float(sg)
        ws.append([
            gst, NAMES[gst], inum, "Regular", dt.strftime("%d-%m-%Y"), value, gst[:2], "No", rate, float(tx), float(ig),
            float(cg), float(sg), 0, "Sep-26", "11-10-2026", "Yes" if itc == "Y" else "No", rsn, "", "e-Invoice", "", "",
        ])
    wb.save(OUT / "gstr2b_2026-09.xlsx")


def write_expected() -> None:
    (OUT / "expected_2026-09.json").write_text(json.dumps(
        {
            "shop_gstin": SHOP,
            "month": "2026-09",
            "bills": BILLS,
            "gstr2b_invoice_count": len({(r[0], r[1]) for r in B2B_LINES}),
            "gstr2b_line_count": len(B2B_LINES),
            "unmatched_in_2b": ["ST-1060", "MS/0099"],
        },
        indent=2,
    ))


if __name__ == "__main__":
    write_json()
    write_xlsx()
    write_expected()
    print("wrote fixtures to", OUT)
