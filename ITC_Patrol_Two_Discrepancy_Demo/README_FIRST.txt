ITC PATROL - TWO DISCREPANCY DEMO
================================
All records are fictional test data. Do not use for GST filing or tax claims.

This pack is designed to create two reconciliation cases:
1. ST-1051 (Sharma Traders): MISMATCH
   Purchase bill total: Rs 8,260
   September GSTR-2B total: Rs 7,670
   Difference: Rs 590
2. EO/MH/7790 (Eastern Office Supplies Pvt Ltd): not present in September GSTR-2B
   Expected current-period status: PENDING / NOT FOUND (depending on app terminology/workflow).

IMPORTANT SHOP GSTIN
The supplied GSTR-2B belongs to recipient/shop GSTIN:
27AAPFU0939F1ZV
Your ITC Patrol account must use this exact GSTIN or the app may reject the statement.

SUPPLIER GSTINs (must match Supplier Directory)
Eastern Office Supplies Pvt Ltd: 27AABCE1234F1Z5
Sharma Traders: 27AAAFS5678K1ZN

UPLOAD STEPS
1. Confirm your ITC Patrol account GSTIN is 27AAPFU0939F1ZV.
2. Confirm the two supplier records above exist and have one owner-verified email address each.
3. Open Upload. Select month September 2026 (2026-09).
4. Upload both images in Bills/.
5. Upload the single Excel file in GSTR2B/. Do not upload another September statement for the same test unless you know how the app handles duplicate periods.
6. Wait for invoice reading and reconciliation to finish.
7. Check Dashboard for ST-1051 mismatch and EO/MH/7790 not-found/pending status.
8. Open Supplier communication > Pending drafts. Draft generation should occur for eligible issues only.

If no drafts appear after reconciliation, capture the Upload results and Dashboard status. This would indicate the reconciliation-to-communication draft trigger needs investigation; importing contacts alone does not create drafts.
