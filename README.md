# GST Credit Guardian (ITC Patrol)

GST Credit Guardian is a local development project with a **Next.js frontend** and a **FastAPI/Python backend**.

This repository includes VS Code tasks and helper scripts for Ubuntu/Linux so you can install the requirements and start both servers without manually opening two terminals.

## 1. Requirements

- **VS Code** (recommended editor)
- **Python 3.12 or newer** — `uv` can download a compatible Python if needed
- **uv** — Python package/environment manager
- **Node.js 20.9 or newer**
- **npm** — included with Node.js
- **Gemini API key** — optional for starting the app, but required for Gemini Vision invoice reading. Without it, the backend reports `qr-only` reading mode.

You do not need PostgreSQL or Docker for the default local setup. The app uses SQLite by default.

### Install uv on Ubuntu

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Close and reopen VS Code after installing `uv` so the integrated terminal can find it.

Check the installed tools:

```bash
python3 --version
node --version
npm --version
uv --version
```

## 2. Open the project in VS Code

Extract the ZIP, then open the **ITC_Patrol** folder (the folder containing this README) in VS Code.

From a terminal:

```bash
cd /path/to/ITC_Patrol
code .
```

VS Code may recommend installing the Python, Pylance, ESLint and Tailwind CSS extensions. Install the recommended extensions when prompted.

## 3. First-time setup (one command)

Open the VS Code integrated terminal (Ctrl + backtick) and run:

```bash
bash scripts/setup.sh
```

The script:

1. Checks that `uv`, Node.js and npm are available.
2. Creates `backend/.env` from `backend/.env.example` if it does not already exist.
3. Installs the Python dependencies using the committed `backend/uv.lock` file.
4. Installs the exact frontend dependencies using `npm ci` and `web/package-lock.json`.

The script is intended for Ubuntu/Linux. It does not overwrite an existing `backend/.env`.

## 4. Configure Gemini (recommended)

Open `backend/.env` and add your Gemini API key:

```env
GCG_GEMINI_API_KEY=YOUR_GEMINI_API_KEY
GCG_GEMINI_MODEL=gemini-2.5-flash
```

The model name above matches the current code default. If you do not have a key yet, leave the value blank. The app can start, but invoice reading will use QR-only mode rather than Gemini Vision.

**Never share `backend/.env` or commit it to Git.** The `.gitignore` excludes `.env` files.

## 5. Supplier communication and Gmail

The Supplier directory is available at `/suppliers`; the workflow is at `/communication`. Supplier contacts are keyed by GSTIN. Emails found on invoices and imported from CSV/Excel are unverified until the owner confirms the address. When more than one verified address exists, select the intended one before generating a draft.

To enable Gmail sending:

1. In Google Cloud Console, create/select a project and enable the Gmail API.
2. Configure the OAuth consent screen for your intended audience and allow `https://www.googleapis.com/auth/gmail.send` plus the OpenID `openid email` scopes. Gmail is still send-only; ITC Patrol does not read the inbox.
3. Create an OAuth client ID of type **Web application**. Add exactly `http://localhost:3000/api/gmail/callback` as an authorized redirect URI. Google must redirect to this frontend origin so the login cookie is forwarded by the existing Next.js `/api` rewrite.
4. Put the client ID and secret in `backend/.env` as `GCG_GOOGLE_CLIENT_ID` and `GCG_GOOGLE_CLIENT_SECRET`; set `GCG_GOOGLE_REDIRECT_URI=http://localhost:3000/api/gmail/callback` and `GCG_FRONTEND_URL=http://localhost:3000`.
5. Generate a Fernet key with `cd backend && uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Save it as `GCG_TOKEN_ENCRYPTION_KEY` in `backend/.env`. Back it up securely: losing this key means stored Gmail credentials must be reconnected.
6. For deployment, use HTTPS for the frontend, callback URI, and frontend URL; set `GCG_COOKIE_SECURE=true`.
7. Restart the backend and frontend, sign in, open **Supplier communication → Gmail integration**, optionally enter the account label, and click **Connect Gmail**. Google handles account selection and consent; ITC Patrol never asks for your Gmail password and never reads your inbox.

After connecting Gmail, add/confirm supplier addresses in the directory. Reconciliation prepares drafts for discrepancies that have exactly one verified address. Review the complete message, edit if needed, and explicitly approve with **SEND EMAIL**. If multiple verified addresses exist, choose one from the invoice detail before preparing the draft. Resolved discrepancies cancel unsent drafts and retain sent communication in history with resolution evidence.

The displayed Gmail account comes from a Google-verified OpenID email claim, not from the optional account-selection hint. Google secrets and encrypted OAuth credentials are never sent to the frontend. Message language is prepared from templates; all invoice and GSTR-2B values are read from validated database records rather than generated by an LLM.

To run the mocked communication tests without sending messages:

```bash
cd backend
uv run pytest -q tests/test_communications.py
```

## 6. Start the complete application (one command)

From the project root:

```bash
bash scripts/run.sh
```

This starts both services:

| Service | Address |
|---|---|
| Frontend | http://localhost:3000 |
| Backend health | http://127.0.0.1:8000/api/health |
| Backend API docs | http://127.0.0.1:8000/docs |

Keep that terminal open while using the application. Press **Ctrl+C** in that terminal to stop both services.

### Start from the VS Code task menu

1. Open the project root in VS Code.
2. Press `Ctrl+Shift+P`.
3. Search for **Tasks: Run Task**.
4. Select **ITC Patrol: First-time setup** once.
5. After setup finishes, run **ITC Patrol: Run frontend + backend**.

You can also use the integrated terminal commands shown above.

## 7. Run tests and lint checks

Backend tests:

```bash
cd backend
uv run --frozen pytest
```

Frontend lint:

```bash
cd web
npm run lint
```

Frontend production build check:

```bash
cd web
npm run build
```

VS Code also provides tasks for backend tests and frontend linting under **Tasks: Run Task**.

## 8. Test with the included sample documents

Sample files are in:

```text
backend/tests/fixtures/
├── bills/
│   ├── bill1_EO-MH-7700.jpg
│   ├── bill2_ST-1042.png
│   ├── bill3_BP-2209.jpg
│   ├── bill4_ST-1051.png
│   ├── bill5_EO-MH-7790.jpg
│   ├── bill6_EO-MH-7731.png
│   └── bill7_blurry_ST-1042.jpg
├── gstr2b_2026-09.xlsx
├── gstr2b_2026-09.json
└── expected_2026-09.json
```

The sample fixture guide is `backend/tests/fixtures/bills/README.txt`. It explains the expected result for each sample invoice. Use the sample shop GSTIN specified there: `27AAPFU0939F1ZV`.

These are development fixtures, not real taxpayer records.

## 9. Requirements files

The preferred and most reproducible backend install is:

```bash
cd backend
uv sync --frozen
```

`backend/uv.lock` is the canonical lockfile used by the setup script.

For environments that require pip, the repository also contains:

- `backend/requirements.txt` — pinned runtime dependencies.
- `backend/requirements-dev.txt` — pinned runtime and development/test dependencies.

A pip-based alternative (Python 3.12+):

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
```

Use either the `uv` workflow or the pip workflow, not both in the same environment.

## 10. Common problems

- **`uv: command not found`:** install uv, then close and reopen VS Code.
- **Node version too old:** install Node.js 20.9 or newer, then reopen VS Code.
- **Gemini reading unavailable:** check `GCG_GEMINI_API_KEY` in `backend/.env`, then restart the backend.
- **Frontend cannot reach backend:** check that both services are running. The Next.js proxy defaults to `http://127.0.0.1:8000`.
- **Gmail connection unavailable:** check the `GCG_GOOGLE_*`, `GCG_TOKEN_ENCRYPTION_KEY`, and `GCG_FRONTEND_URL` settings, confirm that Google Cloud's redirect URI exactly matches `http://localhost:3000/api/gmail/callback`, and restart both services.
- **Gmail credential decryption failed:** restore the original `GCG_TOKEN_ENCRYPTION_KEY` or disconnect/reconnect Gmail if that key was lost.
- **Port already in use:** stop the existing process using port 3000 or 8000 before starting the app again.

## Current prototype limitations

The included application is a development prototype. A Gemini key is needed for Gemini Vision reading. The included code does not provide live GST portal integration or supplier WhatsApp sending. Gmail delivery requires the owner to configure Google OAuth and approve each email draft. Do not use real taxpayer documents for a public demo unless you have appropriate authorisation and data safeguards.
