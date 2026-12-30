ITC PATROL — NOVEMBER 2026 TWO-SUPPLIER COMMUNICATION TEST
===========================================================

SYNTHETIC DEMO DATA ONLY
All invoices and GSTR-2B records in this pack are fictional. They are
not official tax documents and must not be used for GST filing or ITC claims.

WHY THIS PACK EXISTS
--------------------
Your earlier September cases were corrected/reported in the October upload.
This pack creates TWO NEW discrepancies using the SAME supplier GSTINs already
saved in your Supplier Directory. It does not reuse the old invoice numbers.

SUPPLIERS (same GSTINs as the existing directory)
--------------------------------------------------
1. Eastern Office Supplies Pvt Ltd
   GSTIN: 27AABCE1234F1Z5
   New invoice: EO/MH/7812
   Purchase bill amount: Rs 7,080
   Expected: PENDING / NOT FOUND (no matching row in November GSTR-2B)

2. Sharma Traders
   GSTIN: 27AAAFS5678K1ZN
   New invoice: ST-1088
   Purchase bill amount: Rs 14,160
   GSTR-2B reported amount: Rs 13,570
   Difference: Rs 590
   Expected: MISMATCH

ACCOUNT / PERIOD
----------------
Recipient/shop GSTIN: 27AAPFU0939F1ZV
Upload period: November 2026 (2026-11 / return period 112026)

UPLOAD STEPS
------------
1. Ensure you are signed in to ITC Patrol with shop GSTIN 27AAPFU0939F1ZV.
2. Open Upload.
3. Select November 2026 as the period.
4. Upload BOTH PNG files from 1_Bills_to_upload.
5. Upload ONE GSTR-2B file from 2_GSTR2B_to_upload:
   Recommended: gstr2b_2026-11.xlsx
   Alternative: gstr2b_2026-11.json
   Do NOT upload both alternatives.
6. Wait for invoice extraction and reconciliation to finish.
7. Open Dashboard and confirm:
   - ST-1088 = Mismatch (bill Rs 14,160 vs 2B Rs 13,570)
   - EO/MH/7812 = Pending / Not found in uploaded 2B
8. Open Supplier Communication -> Pending drafts.
9. There should be one eligible draft for each invoice, provided each supplier
   has exactly one verified recipient email in Supplier Directory.
10. Review each draft. Send only to the verified demo inboxes whose owners have
    agreed to receive test emails.

IMPORTANT
---------
- Supplier GSTINs must match exactly; this pack is designed for the supplier
  records already present in your Supplier Directory.
- Your connected Gmail account is the sender. The CSV supplier email addresses
  are recipients.
- This workbook represents a synthetic November 2026 statement for testing.
- If November 2026 is not selectable in your app, do not change existing
  production data or overwrite the October return; ask for a compatible test
  period or use a separate demo database.
