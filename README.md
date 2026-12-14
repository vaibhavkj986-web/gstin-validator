# GSTIN Validator — Live Website + Excel Export

> Built by **Vaibhav Jain** — CA Finalist

Validate GSTINs against the **Indian GST portal** (`services.gst.gov.in`) from a web UI and export the results as a styled **Excel report**.

- Paste up to **600 GSTINs** per run — format + check-digit precheck before hitting the portal
- **Live portal lookup** with automatic captcha solving and per-GSTIN status (Active / Cancelled / Suspended / …)
- **Warm cache**: ships with `cache.jsonl` containing 513 pre-verified GSTINs → instant results
- **Excel export** (20 columns + Summary sheet), Copy CSV, and a *Load 513 GSTINs* button
- Progress bar with the current GSTIN, ETA, Stop (keeps completed rows), mid-run export
- Standalone **offline** version included: `GSTIN_Validator_Offline.html` (no server needed)

## Quick start

```bash
pip install -r requirements.txt
playwright install chromium
python3 server.py
# open http://localhost:8765
```

## Configuration (environment variables)

| Variable       | Default   | Purpose                          |
|----------------|-----------|----------------------------------|
| `PORT`         | `8765`    | HTTP port                        |
| `HOST`         | `0.0.0.0` | Bind address                     |
| `DATE_OVERRIDE`| —         | Pin the report date (YYYY-MM-DD) |

## API

| Method | Path                | Description                                  |
|--------|---------------------|----------------------------------------------|
| GET    | `/`                 | Web UI                                       |
| GET    | `/api/ping`         | Health check → `{"ok": true}`                |
| POST   | `/api/validate`     | `{"gstins": [...]}` → `{"job", "total"}`     |
| GET    | `/api/job/<id>?offset=N` | Progress + results (streaming, deduped) |
| POST   | `/api/cancel`       | `{"job": "<id>"}` — stop, keep finished rows |
| GET    | `/api/export?job=a,b` | Merged Excel for job(s)                    |
| POST   | `/api/export`       | `{"results": [...]}` → Excel                 |
| GET    | `/api/full-list`    | Bundled 513 GSTINs                           |

## Notes

- First validation starts a fresh portal session (~30–40 s warm-up), then ~2–4 s per GSTIN; cached GSTINs return instantly.
- The captcha solver uses `rapidocr` + Pillow; portal queries use Playwright (headless Chromium).
- Results append to `cache.jsonl` — delete it to force fresh portal lookups.
- This tool queries the GST portal for personal/educational use — respect the portal's Terms of Service.

## Files

| File                          | Purpose                                    |
|-------------------------------|--------------------------------------------|
| `server.py`                   | stdlib HTTP server, worker queue, Excel    |
| `index.html`                  | Web UI (no external assets)                |
| `solver.py`                   | Captcha OCR solver                         |
| `gstins_final.txt`            | 513 portal-verified GSTINs                 |
| `cache.jsonl`                 | Warm cache of portal results               |
| `GSTIN_Validator_Offline.html`| Offline single-file validator              |
