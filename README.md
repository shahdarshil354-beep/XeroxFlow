# XeroxFlow — Smart WhatsApp-to-Print Automation for Local Photocopy Shops

**XeroxFlow** is a complete desktop-ready automation application designed for photocopy and printing shops in India. It receives customer PDFs and images via WhatsApp, extracts page counts, understands natural-language printing instructions, calculates INR (`₹`) charges, prepares print jobs in a real-time dashboard, and **strictly waits for the customer's exact `START` command** before sending anything to the printer.

---

## Key Features Built

- **Smart WhatsApp Integration (Dual Mode)**
  - **Official Meta WhatsApp Business Cloud API** webhook (`GET /api/webhook/whatsapp`, `POST /api/webhook/whatsapp` with HMAC-SHA256 signature verification, media download, and Graph API text replies).
  - **Built-in Interactive WhatsApp Simulator** (multiple customer profiles, 1-click sample PDFs, file upload, quick command chips, and full chat thread) so you can test the entire workflow immediately without Meta keys.
- **Natural-Language Command Parser**
  - Understands English and common Indian shop phrasing: *"Print 20 copies, black and white, double side, A4"*, *"5 sets, colour, A3, pages 1 to 10 only"*, *"3 copies rangin dono side"*, `START`, `CANCEL`, `STATUS`, `HELP`.
  - Asks for clarification whenever instructions are missing or ambiguous.
- **PDF & Document Processing**
  - Uses **PyMuPDF (`fitz`)** and **Pillow** to validate integrity, reject encrypted/corrupted files, extract page count & paper size, and render safe static raster previews.
- **Windows Printer Integration + Virtual Printer Simulator**
  - Detects installed Windows USB/network printers.
  - Supports silent automated duplex, colour/B&W, A4/A3/Letter/Legal, copies, and page-range printing via **SumatraPDF CLI** (recommended), with `pywin32` fallback.
  - Includes **Virtual Printer (XeroxFlow Simulator)** that writes JSON spool tickets to `backend/data/virtual_prints/` and supports simulated paper-jam error recovery testing.
- **Modern SaaS Dashboard (React + TypeScript + Tailwind CSS)**
  - Live Print Queue with WebSocket real-time updates, status filters, keyboard shortcuts (`/` search, `Esc` close modal, `Ctrl+Shift+E` Emergency Stop).
  - Safe document preview modal, editable print settings, customer chat history, safety audit trail, UPI/Cash payment tracking, and printable `₹` receipts.
  - 7-day revenue bar chart, customer-wise order history, and CSV report export.
- **Business & Pricing Engine (`₹` INR)**
  - Configurable per-sheet rates for B&W/Colour × Single/Double × A4/A3 (plus Letter/Legal multipliers).
  - Spiral binding, stapling fees, bulk sheet discount, and optional GST invoicing.
- **Security & Reliability**
  - Shop owner login (PBKDF2-SHA256 + HMAC expiring session tokens), masked API credentials, magic-byte upload validation, heuristic PDF screening (+ optional ClamAV hook), path sanitization, SQLite WAL storage, and automated file retention cleanup.

---

## Strict 10 Printing Safety Rules (Enforced Server-Side)

1. Receiving a PDF/document **never** triggers printing (even if the caption says `START`).
2. Receiving print instructions **never** triggers printing.
3. Printing begins **only** after the exact command `START` from the **same sender** who submitted the job.
4. `START` is cryptographically bound to the job's confirmed settings hash.
5. Multiple pending jobs for one customer force disambiguation (`START 1` or `START XF-1002`).
6. Missing or ambiguous copies, colour mode, or duplex mode blocks `START` until clarified.
7. `CANCEL` permanently stops a pending job; future `START` messages cannot revive it.
8. Duplicate `START` messages or duplicate webhook message IDs never produce duplicate print jobs.
9. **Master Emergency Stop** button immediately halts all printing (including customer `START` and admin override).
10. Corrupted, empty, password-protected, zero-page, or unsupported files are rejected safely.

---

## Project Structure

```text
Photo_Copyy/
├── backend/
│   ├── app/
│   │   ├── main.py           # FastAPI REST API, WebSocket hub, Meta webhook & SPA serving
│   │   ├── workflow.py       # Strict safety-rule state machine & background print queue
│   │   ├── parser.py         # Smart natural-language command parser (EN + Hinglish)
│   │   ├── pdf_processor.py  # PyMuPDF page counting, size detection & raster previews
│   │   ├── printer.py        # Windows Print Spooler (SumatraPDF/win32) + Virtual Printer
│   │   ├── whatsapp.py       # Meta WhatsApp Business Cloud API + Simulation mode
│   │   ├── pricing.py        # Configurable INR pricing engine
│   │   ├── security.py       # File validation, magic bytes, sanitization, ClamAV hook
│   │   ├── auth.py           # PBKDF2-SHA256 & HMAC session auth
│   │   ├── database.py       # SQLite WAL schema & helpers
│   │   ├── retention.py      # Configurable temporary file cleanup
│   │   ├── models.py         # Pydantic schemas
│   │   └── config.py         # Paths & runtime defaults
│   └── requirements.txt
├── frontend/                 # React + TypeScript + Vite + Tailwind CSS dashboard
│   └── dist/                 # Built production SPA served by FastAPI
├── electron/                 # Windows desktop shell with system tray support
│   ├── main.js
│   ├── preload.js
│   └── package.json
├── scripts/
│   ├── start_xeroxflow.bat   # One-click Windows launcher
│   └── generate_samples.py   # Creates sample multi-page PDFs for simulator
└── tests/
    └── test_xeroxflow.py     # Automated tests for parser, pricing, security & all 10 rules
```

---

## Quick Start (Windows)

### 1. Prerequisites
- **Python 3.10+** (already installed)
- **Node.js 18+** (already installed)

### 2. Run XeroxFlow (Fastest Way)
Double-click `scripts\start_xeroxflow.bat` or run:
```powershell
cd "c:\C++ Coding\Photo_Copyy\backend"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```
Open **http://127.0.0.1:8765** in your browser.

- **Default Shop Owner Login:** `admin` / `xerox123` *(change immediately in Settings)*

### 3. Run as a Native Windows Desktop App (Electron + System Tray)
```powershell
cd "c:\C++ Coding\Photo_Copyy\electron"
npm.cmd install
npm.cmd start
```
Closing the window minimizes XeroxFlow to the Windows **System Tray** so it continues monitoring WhatsApp orders in the background. Right-click the tray icon and choose **Quit XeroxFlow Completely** to exit.

### 4. Rebuilding the Frontend After Edits
```powershell
cd "c:\C++ Coding\Photo_Copyy\frontend"
npm.cmd run build
```

### 5. Running Automated Tests
```powershell
cd "c:\C++ Coding\Photo_Copyy"
python tests\test_xeroxflow.py
```

---

## Connecting Live Printers (Windows)

1. Connect your USB or network printer in Windows Settings.
2. **Recommended:** Install **SumatraPDF** (free & lightweight) so XeroxFlow can pass silent CLI flags (`copies`, `duplex`/`simplex`, `color`/`monochrome`, `paper=A4/A3`, page ranges).
3. *(Optional)* Install `pywin32` (`python -m pip install pywin32`) for faster native printer enumeration and fallback printing.
4. Go to **Printers** tab in XeroxFlow, click **Detect Printers**, and click **Set Default** on your shop printer.

---

## Connecting Real WhatsApp — Easy Mode (Recommended for Indian Shops!)

XeroxFlow now uses a **Central Managed WhatsApp Relay Hub (`hub/`)** so **local photocopy shop owners NEVER touch Meta Developer accounts, webhooks, ngrok, or API tokens.**

### Architecture
```text
Customer Phone (scans counter QR sticker → wa.me/91XXXXXXXXXX?text=SHOP101)
   ▼
ONE Official Meta WhatsApp Number (configured once by you, the founder)
   ▼
XeroxFlow Central Relay Hub (`hub/` on port 8766 or your cloud server)
   • Routes each customer strictly to their chosen Shop Code (SHOP101, SHOP102...)
   • Deletes buffered customer PDFs immediately after the shop PC downloads & ACKs
   ▼
Shop PC XeroxFlow Desktop App (works behind any Wi-Fi / 4G hotspot, no port forwarding!)
   • Prints locally on shop printer ONLY after exact customer START
   • Sends WhatsApp replies back through the Hub automatically
```

### A. Shop Owner Setup (30 Seconds!)
1. Open **XeroxFlow → Settings → WhatsApp Connection Mode**.
2. Select **Shared WhatsApp (Recommended)**.
3. Enter your **Shop Code** (e.g., `SHOP101`) and **Shop Pairing Key** (provided by you).
4. Click **Test & Sync Now**.
5. Click **Print Standee** on the generated **Counter QR Sticker** and place it on the shop counter!

### B. Running the Central Hub Locally (For Testing)
1. Double-click `scripts\start_hub.bat` (runs on `http://127.0.0.1:8766`).
2. Demo credentials created automatically on first start:
   - **Shop Code:** `SHOP101`
   - **Shop Pairing Key:** `xf-demo-key-shop101`
   - **Founder Admin Key:** `xf-hub-admin-dev-key` *(override via `XF_HUB_ADMIN_KEY` env var in production)*
3. Create a new shop as founder:
   ```powershell
   curl -X POST http://127.0.0.1:8766/api/hub/admin/shops `
     -H "Content-Type: application/json" `
     -H "X-Hub-Admin-Key: xf-hub-admin-dev-key" `
     -d '{"shop_name":"Patel Xerox Center","owner_phone":"+919811112222"}'
   ```
4. Simulate a customer scanning `SHOP101` QR code and sending a message (no Meta keys needed!):
   ```powershell
   curl -X POST http://127.0.0.1:8766/api/hub/simulate/inbound `
     -H "Content-Type: application/json" `
     -d '{"customer_phone":"919820001111","customer_name":"Aarav","text":"SHOP101"}'
   ```

### C. Founder One-Time Production Setup (For Selling to Many Shops)
Deploy `hub/` once to any cloud host with HTTPS (Render, Railway, Fly.io, or a small VPS) and set these environment variables:
- `XF_HUB_ADMIN_KEY` — strong random secret for creating/revoking shops
- `XF_HUB_WHATSAPP_NUMBER` — your single central WhatsApp Business number (digits only, e.g. `919876543210`)
- `XF_META_PHONE_NUMBER_ID` — from Meta *WhatsApp → API Setup*
- `XF_META_ACCESS_TOKEN` — **Permanent System User Access Token**
- `XF_META_APP_SECRET` — from Meta *App Settings → Basic*
- `XF_META_VERIFY_TOKEN` — your chosen verify string

Point Meta's webhook **once** to `https://<your-hub-domain>/api/hub/webhook/whatsapp` (subscribe to `messages`). After that, every new photocopy shop you onboard takes **30 seconds** — generate their Shop Code, send them their key, and they print their QR sticker!

### D. Advanced Alternative: Single-Shop Direct Cloud API
If a large shop ever wants to connect its **own** Meta Developer app directly without the central Hub, select **Own Meta Cloud API** in **Settings** and point Meta's webhook to `https://<your-public-https-domain>/api/webhook/whatsapp`.

---

## First Test Walkthrough (Simulation Mode)

1. Sign in with `admin` / `xerox123`.
2. Open **WhatsApp Simulator**.
3. Select **Rahul Sharma** and click **Send** next to `rahul_college_notes.pdf` (8 pages).
   - Notice the job sits safely in **Document Received** — nothing prints!
4. Click the quick message chip: `Print 20 copies, black and white, double side, A4`.
   - Status moves to **Waiting for START** — still nothing prints!
5. Click the green **START** chip.
   - Watch status move to **Printing → Completed**, revenue update in INR (`₹`), and the virtual spool ticket appear under **Printers → Virtual Printer Spool Tickets**.
6. Click **START** again to verify **duplicate print prevention**.
7. Open **Live Print Queue** → click the job row → click **Printable Receipt** for a customer bill.

---

## Future Production Deployment Notes

- Migrate SQLite schema to PostgreSQL for multi-shop cloud SaaS deployment.
- Place behind HTTPS reverse proxy and set `XEROXFLOW_ADMIN_PASSWORD` / strong owner credentials.
- Optionally install ClamAV (`clamscan`) on the shop PC — XeroxFlow automatically invokes it on incoming customer files when present.
