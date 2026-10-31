# GST Credit Guardian — Website Specification

Oct 31, 2026 · @yash gupta

## Summary and decisions

A shop owner signs up with email, password and GSTIN, uploads a month's bill images and that month's GSTR-2B file, sees which bills the suppliers have reported, and emails the problem suppliers from their own Gmail.

| Your note | What this spec does |
| --- | --- |
| A website, not an app | Responsive website that works in a phone browser; no install |
| No camera for now | Image upload only, picked from the gallery or files (JPG, PNG, PDF) |
| Email, password, GSTIN entered by hand | Signup has exactly these three fields; the GSTIN is checked for format and checksum |
| They have to upload | The dashboard stays empty until both bills and the GSTR-2B are uploaded for the month |
| One shop per account, many suppliers | The GSTIN belongs to the account; suppliers are added automatically from the bills and the GSTR-2B |
| Email through the owner's own Gmail | Google sign-in with permission to send only; no separate email service |
| A real GSTR-2B download | You supply one; until then the sample file from earlier is the test data (section 8) |

## Tech stack

Use Python for everything that reads bills and matches them, and a React website on top. These are the tags to use.

| Layer | Use | Why |
| --- | --- | --- |
| Website | Next.js, React, TypeScript, Tailwind CSS | Responsive pages that work on a phone browser |
| Upload and tables | react-dropzone, TanStack Table | Drag-and-drop plus gallery picker; sortable, filterable dashboard |
| Backend API | Python 3.12, FastAPI, Pydantic | Same language as OCR, pandas and the AI libraries |
| Database | PostgreSQL (SQLite while developing), SQLAlchemy 2, Alembic | Real database with versioned migrations |
| Login | argon2-cffi, session cookie (httpOnly, Secure) | Safe password storage; no tokens exposed to page scripts |
| File storage | Local folder `storage/<user_id>/<YYYY-MM>/` | Simple now; can move to S3 later without changing the pages |
| Reading bills | pyzbar and OpenCV (QR first), Claude vision API, PaddleOCR (cross-check), PyMuPDF (PDF to image) | QR gives exact data; AI reads the rest; OCR double-checks |
| GSTR-2B parsing | pandas, openpyxl, json | Reads the portal's Excel and JSON |
| Matching | Plain Python rules, rapidfuzz | Deterministic rules; fuzzy score for supplier names |
| Email | Gmail API: google-api-python-client, google-auth-oauthlib | Sends from the owner's own Gmail |
| Background work | FastAPI BackgroundTasks now; RQ with Redis later | Bill reading runs without blocking the page |
| Testing | pytest, Playwright | Matcher unit tests; click-through tests of the pages |
| Running it | Docker Compose, HTTPS | Gmail sign-in needs an HTTPS address once live |

**Fastest alternative for a 24-hour build:** FastAPI with Jinja2 templates and HTMX in one codebase instead of Next.js. It gives the same four pages with half the setup, and the API stays the same if you move to Next.js later.

## Pages and requirements

Four screens: sign up or log in, upload, dashboard, emails. Each requirement has an ID so you can refer to it in comments and tests.

**A. Sign up and log in**

| ID | Requirement |
| --- | --- |
| A1 | Signup asks for email, password and GSTIN, and nothing else |
| A2 | GSTIN is checked for 15-character format, valid state code and checksum; a wrong one is rejected with a clear message |
| A3 | Email must be unique; password at least 8 characters, stored only as an argon2 hash |
| A4 | Login sets a session cookie that expires after 7 days idle; logout ends it immediately |
| A5 | One shop per account. The GSTIN can be corrected later in Settings, with a warning that results will be recalculated |

**B. Upload**

| ID | Requirement |
| --- | --- |
| B1 | Month picker, defaulting to the previous month |
| B2 | Bills: many files at once by drag-and-drop or the file picker (on a phone the picker opens the gallery). JPG, PNG or PDF, up to 10 MB each. No camera button. |
| B3 | GSTR-2B: one Excel or JSON file per month; uploading again replaces the old one |
| B4 | Files are saved under the owner's monthly folder with random names; the same file uploaded twice is flagged as a duplicate |
| B5 | Each bill shows its state: uploaded, reading, read, or needs retake (blurry) |
| B6 | Dashboard and emails stay locked until at least one bill and the GSTR-2B are uploaded for that month; the page says which one is missing |
| B7 | The owner can correct any field the app read from a bill |

**C. Dashboard**

| ID | Requirement |
| --- | --- |
| C1 | Top cards: bills per status with rupee totals, and one large "claimable ITC this month" number |
| C2 | Table with filters for supplier and status; rows show thumbnail, supplier, invoice number, bill amount, 2B amount, status |
| C3 | Clicking a row shows the bill photo beside its GSTR-2B row, with differing fields highlighted |
| C4 | Each result shows which matching tier found it, so the owner can see why |
| C5 | Likely matches wait for one-tap confirm or reject |
| C6 | GSTR-2B rows with no uploaded bill are listed as "In 2B, no bill" |
| C7 | Any new upload re-runs matching; bills still pending are rechecked against the next month's GSTR-2B |

**D. Suppliers and emails**

| ID | Requirement |
| --- | --- |
| D1 | Suppliers are added automatically from bills and the GSTR-2B (GSTIN and name); an account can have many |
| D2 | The owner types each supplier's email once; it is reused every month |
| D3 | One draft per supplier lists all open problem invoices; the AI writes it, the owner edits and approves |
| D4 | No email on file means the send button is disabled and the row says "Add email" |
| D5 | Approved emails go out through the owner's Gmail (section 5) |
| D6 | The app warns before a second email about the same invoice within 7 days, and suggests a reminder after 7 days of silence |
| D7 | Delete asks for confirmation. Deleting a draft or approved email cancels it; deleting a sent one only hides it. Deleted rows can be shown again. |
| D8 | A case closes by itself when a later GSTR-2B shows the invoice |

## Matching rules

The matcher tries the strongest clue first and steps down only when it is missing, so a bill with an unreadable GSTIN is still checked. Plain code decides; the AI only writes the explanation.

**Cleaning before comparing**

- GSTIN: uppercase, no spaces
- Invoice number: uppercase, remove spaces, `/`, `-` and leading zeros, so `EO-MH-7731` equals `EO/MH/7731`
- Amounts: rupees to 2 decimals; a bill with two tax rates is summed before comparing
- Supplier name: lowercase, drop "pvt", "ltd", "llp", "private limited" and punctuation

**Matching ladder (stops at the first tier that finds a match)**

| Tier | Clues | Result |
| --- | --- | --- |
| 1 | GSTIN + invoice number + date, amounts within ₹1 | Matched |
| 1b | GSTIN + invoice number, but amount or date differs | Mismatch, both values shown |
| 2 | GSTIN present, invoice number unreadable: same GSTIN, amount within ₹1, date within 7 days | Likely match |
| 3 | GSTIN unreadable: supplier name 85% similar or more, amount within ₹1, date within 7 days | Likely match; the GSTIN from 2B is suggested |
| 4 | Amount and date window only, across all suppliers | One candidate: weak match for review. Several: needs review |
| 5 | Nothing found | Not in this GSTR-2B yet |

The tolerances (₹1, 7 days, 85%) live in one settings file so they can be tuned.

**Description:** GSTR-2B has no item descriptions, only the supplier's trade name, so goods descriptions on a bill cannot be compared. The supplier name does the same job in tier 3.

**Statuses**

| Status | Meaning | Claimable? |
| --- | --- | --- |
| Matched | Tier 1 and ITC availability is Yes | Yes |
| Likely match | Tier 2 or 3, waiting for the owner | After confirming |
| Mismatch | Found, but amount or date differs | Not until fixed |
| Pending | Not in this month's 2B, first time | Not yet; recheck next month |
| Missing | Still absent after a recheck | No; draft an email |
| ITC blocked | Found, but ITC availability is No | No; show the reason |
| In 2B, no bill | Reported to you, no bill uploaded | Unknown |
| Needs review | Unreadable bill or several candidates | Unknown |

## Gmail sending

Emails go out from the owner's own Gmail address and appear in their Sent folder, so suppliers see a message from a person they know, not from a system.

**How it connects**

1. Owner clicks **Connect Gmail** and signs in with Google
2. The only permission requested is `gmail.send`, which lets the app send mail and nothing else (it cannot read the inbox)
3. The app stores a refresh token, encrypted, so later emails don't need a new sign-in
4. Disconnect in Settings revokes the token and deletes it

**Setup you need once:** a Google Cloud project with an OAuth consent screen and the Gmail API turned on. While the project is in Testing mode, only people you list as test users can connect (up to 100), and their sign-in lapses after 7 days. That is fine for a hackathon or a small pilot. Opening it to any shop later means Google reviews the app, because `gmail.send` counts as a sensitive permission.

**What the app can and cannot track**

| Status | Tracked? |
| --- | --- |
| Sent | Yes: Gmail accepted the message |
| Delivered or bounced | No. Seeing bounces and replies needs permission to read the inbox, which Google treats as a restricted permission with a stricter review. A bounce notice lands in the owner's own inbox instead. |
| Replied | Owner marks it by hand |
| Resolved | Yes, automatically: the next GSTR-2B shows the invoice. This is the check that matters most. |

**Email content:** a short plain-text message that names the shop and its GSTIN, lists each invoice (number, date, amount) and asks the supplier to confirm it was filed in GSTR-1. It is always a draft first; nothing is sent without the owner's approval (D3, D5).

**Limits:** a personal Gmail account allows roughly 500 recipients a day, far above what one shop needs.

**Not recommended:** sending through Gmail's SMTP with an app password. It is quicker to set up, but the owner would have to create the password and the app would hold it.

**If Google setup isn't ready for the demo,** the send button logs the email and marks it Sent in the dashboard, as the team's slides already planned.

## Data model

One account is one shop, so the shop's GSTIN sits on the user row. Every other table carries `user_id` and every query filters by it.

| Table | Key columns | Purpose |
| --- | --- | --- |
| users | email (unique), password\_hash, shop\_gstin, created\_at | The account and its one shop |
| sessions | user\_id, token\_hash, expires\_at, last\_seen | Login sessions |
| gmail\_connections | user\_id, gmail\_address, refresh\_token\_encrypted, connected\_at | Owner's Gmail link |
| invoices | user\_id, month, file\_path, file\_hash, supplier\_gstin, supplier\_name, invoice\_no, invoice\_no\_clean, invoice\_date, taxable, igst, cgst, sgst, total, field\_confidence, read\_status | One row per uploaded bill |
| gstr2b\_rows | user\_id, month, supplier\_gstin, supplier\_name, invoice\_no\_clean, invoice\_date, taxable, igst, cgst, sgst, cess, itc\_available, reason, irn | One row per line of the GSTR-2B |
| matches | invoice\_id, gstr2b\_row\_id (empty if none), tier, score, status, owner\_confirmed, checked\_at | Result of each comparison |
| suppliers | user\_id, gstin (unique per user), name, email, auto\_added | Many per account; email filled in by the owner |
| emails | user\_id, supplier\_id, subject, body, status, approved\_at, sent\_at, deleted\_at | One row per message |
| email\_items | email\_id, invoice\_id | Which bills each email covers |

`invoice_no_clean` is the invoice number after the cleaning rules in section 4. `deleted_at` on `emails` is what makes deletion reversible. A supplier row is created the first time its GSTIN appears in a bill or in the GSTR-2B.

## Security and validation

The site holds tax data and can send email as the owner, so these rules are part of the spec, not extras.

- **Passwords:** argon2id hash; never logged or shown. Lock a login for 15 minutes after 5 failed tries.
- **Sessions:** cookie marked httpOnly, Secure and SameSite=Lax, plus a CSRF token on every action that changes data.
- **Each owner sees only their own data:** every query filters by `user_id`. Add a test that owner A cannot open owner B's bill by guessing its ID.
- **Uploads:** check the real file type by content, not the extension; 10 MB limit; random file names; files kept outside the public web folder and served only through a page that checks ownership.
- **GSTIN check:** 15 characters in the format `2 digits + 5 letters + 4 digits + 1 letter + 1 letter or digit + Z + 1 check character`, a valid state code, and the check character recomputed and compared.
- **Gmail tokens:** encrypted in the database with a key kept in an environment variable, never in the code or the repository.
- **AI limits:** the AI reads bills and writes drafts only. It never decides a match, never sends mail, and text found inside a bill photo is treated as data, not as instructions.
- **Control over data:** the owner can delete a month's uploads, and deleting the account removes all files and rows.

## Test data and the GSTR-2B download

**I can't download a real GSTR-2B.** It sits behind the owner's own login on the GST portal, with a one-time code sent to their phone and a captcha, and I have no access to any of that. Asking an owner to share those details would also be unsafe, which is why section 1 has the owner upload the file instead.

**What I can supply:**

- The sample GSTR-2B for September 2026 (Excel and JSON) made earlier, with 6 matching test bills and the result each should give: 3 matched, 1 mismatch, 1 missing, and one with dashes in the invoice number
- More sample months and extra cases on request: a credit note, an invoice with ITC blocked, a bill with no readable GSTIN to exercise tiers 2 to 4
- Printable sample bill images for the same invoices, so the upload and reading steps can be tested end to end

**How to get a real one** (the owner or their CA can do this in a minute):

1. Log in to the GST portal and open the Returns Dashboard
2. Choose the financial year and the month
3. Open the GSTR-2B tile and download the file as Excel or JSON

The parser should be built and checked against one real file before any pilot, because real column layouts have extra rows and columns that a sample cannot fully copy. Names and GSTINs can be blurred or replaced first; only the layout matters for the parser.

## Build plan and checks

Build in this order. Steps 1 to 5 are the core demo; step 6 can use simulated sending if Google setup isn't ready.

| Step | Build | Done when |
| --- | --- | --- |
| 1 | Accounts: signup, login, GSTIN check (A1 to A5) | A wrong GSTIN is refused, a valid one creates the account, login and logout work |
| 2 | Upload page and monthly folders (B1 to B6) | Sample bills and the GSTR-2B upload; a repeat file is flagged; the dashboard stays locked until both are present |
| 3 | GSTR-2B parser | The sample Excel and the sample JSON give identical rows |
| 4 | Bill reading: QR, then AI, then OCR cross-check (B5, B7) | Key fields are read from the test bill images; doubtful ones are flagged, never guessed |
| 5 | Matcher and dashboard (C1 to C7, section 4) | The 6 sample bills give 3 matched, 1 mismatch, 1 missing, and the dashed invoice number still matches |
| 6 | Suppliers, emails, Gmail (D1 to D8) | A test email arrives from the owner's Gmail with the right invoices; delete and undo-delete work |
| 7 | Real GSTR-2B check, then a pilot with 2 or 3 shops | The parser reads a real file; owners finish a month without help |

**Checks that apply everywhere**

- Owner A can never see owner B's bills, matches or emails
- No email leaves without the owner's approval
- A bill shows Matched only when tier 1 held
- Every status on the dashboard can be explained by its tier and the two values compared

**Out of scope for now:** camera capture, item-level and HSN extraction, a live GST portal connection, bounce and reply tracking, several shops per account, a phone app, WhatsApp messages.

**Open questions**

- [x] Next.js with FastAPI,
- [ ] Which Google account will own the Google Cloud project, and who are the test users?
- [ ] Can you supply one real GSTR-2B file for the parser (names may be blurred)?
- [x] Should the dashboard export a PDF or CSV for the owner's accountant?
