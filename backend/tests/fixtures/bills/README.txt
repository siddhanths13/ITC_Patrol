Sample bills for September 2026 (upload with gstr2b_2026-09.json or .xlsx, shop GSTIN 27AAPFU0939F1ZV).

- bill1_EO-MH-7700.jpg: Eastern Office Supplies Pvt Ltd, total 11,800.00 -> expected: matched
- bill2_ST-1042.png: Sharma Traders, total 5,900.00 -> expected: matched
- bill3_BP-2209.jpg: Bright Packaging LLP, total 11,320.00 -> expected: matched
- bill4_ST-1051.png: Sharma Traders, total 8,260.00 -> expected: mismatch
- bill5_EO-MH-7790.jpg: Eastern Office Supplies Pvt Ltd, total 3,540.00 -> expected: pending_or_missing
- bill6_EO-MH-7731.png: Eastern Office Supplies Pvt Ltd, total 11,800.00 -> expected: matched
- bill7_blurry_ST-1042.jpg: a deliberately blurry copy of bill2 -> expected: 'Needs retake (blurry)'

bill4 is the deliberate MISMATCH: the bill shows Rs 8,260 but the supplier filed Rs 7,670 in GSTR-2B.
bill5 is not in the GSTR-2B at all (Pending, then Missing after next month's GSTR-2B).
bill6 prints its invoice number with dashes but the supplier filed it with slashes (still matches).
bill1 and bill6 carry a GST e-invoice style QR code (read exactly); the others are read from the printed text.
bill7 is blurry on purpose, to show the 'needs retake' status.
