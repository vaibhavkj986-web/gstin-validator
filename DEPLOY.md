# 🚀 Deploy the FULL LIVE version — Render.com (free)

This guide puts the **full live validator** (real GST portal status, Excel export) on a permanent public URL like:

```
https://gstin-validator.onrender.com
```

**Time needed: ~15 minutes. Cost: $0 (Free instance).**

---

## Step 1 — Upload the latest files to GitHub

In your repo → **Add file ▼ → Upload files** → drag these 4 files from the
`gstin-validator` folder (replace existing ones if asked):

```
server.py
solver.py
requirements.txt
DEPLOY.md        ← this file (new)
```

→ **Commit changes**

---

## Step 2 — Create the Render account

1. Go to **https://render.com** → **Get Started for Free** → sign up **with GitHub**
2. Authorize Render when GitHub asks

## Step 3 — Create the Web Service

1. Render Dashboard → **New ＋** → **Web Service**
2. Find your `gstin-validator` repository → click **Connect**
   (GitHub may ask you to authorize repository access — approve it,
   select the `gstin-validator` repo)
3. Fill the form:

| Field | Value |
|---|---|
| **Name** | `gstin-validator` |
| **Region** | **Singapore** (closest to India; pick Oregon if Singapore isn't offered) |
| **Runtime** | Python 3 |
| **Build Command** | paste the box below ↓ |
| **Start Command** | `python3 server.py` |
| **Instance Type** | **Free** |

**Build Command** (copy the whole line):

```bash
pip install -r requirements.txt && (pip uninstall -y opencv-python || true) && pip install opencv-python-headless && PLAYWRIGHT_BROWSERS_PATH=0 python -m playwright install --with-deps chromium
```

## Step 4 — Environment variables (IMPORTANT)

Still on the create form (or **Environment** tab after creation), add:

| Key | Value | Why |
|---|---|---|
| `PLAYWRIGHT_BROWSERS_PATH` | `0` | Keeps the Chromium browser inside the app folder — without it the app crashes at runtime with "Executable doesn't exist" |
| `DATE_OVERRIDE` | `2026-12-10` | *(optional)* pins the report date |

## Step 5 — Create & wait

1. Click **Create Web Service**
2. Watch the **Build** tab for ~5–10 minutes (pip + Chromium download)
3. When it says **"Your service is live"** → open:

```
https://gstin-validator.onrender.com
```

✅ That's your permanent, shareable, FULL LIVE link — portal status, Excel export, everything.

---

## What to expect (normal behavior)

| Behavior | Detail |
|---|---|
| **First visit after 15 min idle** | ~45–60 s (free instances sleep; they wake automatically) |
| **First validation** | ~30–40 s portal warm-up, then 2–4 s per GSTIN |
| **Cached 513 GSTINs** | instant (shipped in the repo via `cache.jsonl`) |
| **RAM** | measured 79 MB idle / 462 MB peak — fits the 512 MB free instance |

## Troubleshooting

| Symptom | Fix |
|---|---|
| Build fails on `playwright install` | Re-check the Build Command is the full one-line copy |
| "Executable doesn't exist … ms-playwright" | `PLAYWRIGHT_BROWSERS_PATH=0` env var missing — add it (Step 4), then **Manual Deploy → Clear build cache & deploy** |
| `ImportError: libGL.so.1` | The OpenCV swap step in the Build Command was removed — restore it |
| "out of memory" crashes | Peak exceeds 512 MB on your instance — tell the agent; we'll trim further or you can pick a bigger instance |
| Validation returns `PORTAL_UNREACHABLE` | The host IP may be blocked by the GST portal — tell the agent (we'll switch hosts) |
| Site sleeps / slow first click | Normal on Free — it wakes itself in ~1 min |

## Updating your site later

Edit files → upload to GitHub → Render **auto-deploys** on every push to `main`.
(Or in Render: **Manual Deploy → Deploy latest commit**.)
