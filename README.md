# CosmoTrack — Live Manufacturing Intelligence System

A single-URL, role-based live dashboard for a Beauty & Cosmetics manufacturing
plant. Shift operators (Production / QC / Maintenance / Store) submit digital
entries that back up the paper register; the Factory Manager gets a live,
auto-refreshing view of the whole plant, a shop-floor TV display, shift
handover reports, and one-click Telegram/Email alerts.

> **Physical paper registers remain the primary legal record.** CosmoTrack is a
> live visibility and reporting layer on top of them, not a replacement.

---

## 1. Contents

```
cosmotrack/
├── app.py                          # Main Streamlit app (pages, RBAC, dashboards)
├── db.py                           # SQLAlchemy models, migrations, all CRUD
├── auth.py                         # Login, password hashing, RBAC page map
├── reports.py                      # Excel/CSV export, shift summary, DB backup
├── notifications.py                # Telegram + Email alerting
├── ui_theme.py                     # Shared dark-mode "SCADA" UI components (pure front-end)
├── requirements.txt
├── .streamlit/
│   ├── config.toml                 # Native Streamlit dark theme (palette, radius, etc.)
│   └── secrets.toml.example        # Copy to secrets.toml and fill in
├── tests/
│   └── test_db.py                  # RBAC, duplicate-batch, audit log, migration tests
└── README.md
```

**Look & feel**: the app ships with a dark, high-contrast "industrial command
center" theme — a native Streamlit theme (`.streamlit/config.toml`) handles
every built-in widget (buttons, inputs, tabs, sidebar, dataframes), and
`ui_theme.py` supplies the KPI cards, status badges, machine cards, empty
states, and chart styling used across the dashboard pages. None of it touches
the database, auth, or notification logic — it's purely presentational.

A light layer of pure-CSS and inline-SVG motion sits on top of that theme: a
staggered fade-in on cards and KPIs, a soft emerald/rose-gold shimmer on KPI
top-bars and progress bars, a pulsing "radar" ring on live/running indicators,
and a couple of minimalist cosmetic-themed illustrations (a serum bottle, a
lab beaker) for empty states. All of it is plain CSS `@keyframes` and small
inline SVGs — no GIFs, no JS animation libraries, nothing fetched from a CDN —
and it automatically turns itself off for anyone with "reduce motion" set in
their OS or browser.

---

## 2. Roles & Default Logins

| Username                              | Role                     | Sees only…                                   |
|----------------------------------------|--------------------------|-----------------------------------------------|
| `prod_shift1` / `prod_shift2` / `prod_shift3` | Production Operator | Production Entry Form |
| `qc_shift1` / `qc_shift2` / `qc_shift3` | QC Inspector            | QC Inspection Entry Form |
| `maint_shift1` / `maint_shift2` / `maint_shift3` | Maintenance Tech  | Breakdown & Downtime Form |
| `store_admin`                          | Store / Inventory        | Material Ledger + Material Master Data |
| `tv_display`                           | Shop-Floor TV             | Full-screen, read-only TV Mode |
| `admin`                                | Factory Manager / Owner   | Everything |

On first run, every account above is created automatically with the password
**`ChangeMe@123`**.

> ⚠️ **Change every default password immediately** after first login, from
> **admin → User Management → Reset Password**. Anyone who can reach the app's
> URL can try the default password until you do.

---

## 3. Windows 11 Setup (Python 3.11, local `.venv`)

1. **Install Python 3.11+** from [python.org](https://www.python.org/downloads/)
   — during install, tick **"Add python.exe to PATH"**.

2. **Unzip** this project, e.g. to `C:\CosmoTrack\`.

3. **Open PowerShell** in that folder (Shift + Right-click inside the folder →
   *Open PowerShell window here*), then:

   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

   If PowerShell blocks the activation script, run once as Administrator:
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then retry.

4. **Create your secrets file**:

   ```powershell
   copy .streamlit\secrets.toml.example .streamlit\secrets.toml
   ```

   Open `.streamlit\secrets.toml` in Notepad and fill in Telegram/Email
   details (optional — the app runs fine without them; see §6).

5. **Run it**:

   ```powershell
   streamlit run app.py
   ```

   Streamlit opens `http://localhost:8501` in your browser automatically. Log
   in as `admin` / `ChangeMe@123`, then go to **User Management** and reset
   every password.

The first run auto-creates `cosmotrack.db` (SQLite) in the project folder with
all tables, indexes, starter master data, and the default users above.

---

## 4. Running Over the Company Wi-Fi / LAN

To let every shift-floor PC/tablet reach the same dashboard from one laptop or
a small office PC acting as the "server":

```powershell
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```

- `--server.address 0.0.0.0` makes Streamlit listen on **all** network
  interfaces, not just `localhost`.
- Find the host machine's LAN IP with `ipconfig` (look for **IPv4 Address**,
  e.g. `192.168.1.50`).
- On every other device **on the same Wi-Fi/LAN**, open:
  `http://192.168.1.50:8501`

**Windows Firewall**: the first time you run this, Windows will ask to allow
Python through the firewall for Private networks — click **Allow**. If it
doesn't ask, add a rule manually: *Windows Defender Firewall → Advanced
Settings → Inbound Rules → New Rule → Port → TCP 8501 → Allow*.

**Keep it running unattended**: use a tool like
[NSSM](https://nssm.cc/) to run the `streamlit run ...` command as a Windows
service, or simply leave the PowerShell window open and let the PC sleep
settings be disabled (*Settings → System → Power → Screen and sleep → Never*
for "when plugged in").

**TV Display setup**: on the shop-floor TV's browser (or a Raspberry Pi/mini-PC
connected to it), open `http://<server-ip>:8501`, log in once as
`tv_display`, and set the browser to full-screen (F11). It will stay logged in
and auto-refresh.

---

## 5. Running the Test Suite

```powershell
pytest tests/test_db.py -v
```

This verifies, against a **throwaway temporary database** (your real
`cosmotrack.db` is never touched):

- RBAC: each role's page list contains only what it should, with no
  cross-department leakage.
- Duplicate Batch Number lock (same product + batch is blocked; same batch
  across *different* products is allowed).
- Form validations (negative quantities, Rejected > Actual, Failed > Tested,
  mandatory Batch/Machine).
- Admin corrections and deletions require a Correction Reason and write a
  before/after snapshot to `audit_log`.
- Operators have no update/delete functions available to them at all (only
  `admin_update_record` / `admin_delete_record` can mutate existing rows).
- Shift auto-detection boundaries (06:00/14:00/22:00).
- Inventory IN/OUT stock math, overdraw blocking, and low-stock alerts.
- **Legacy schema migration**: a hand-built "old" database missing a newer
  column is upgraded in place without losing existing rows.

---

## 6. Configuring Telegram & Email Alerts

Both are optional — the **Shift Handover Summary** page works without them,
you just won't be able to click "Send Now" until configured.

### Telegram
1. In Telegram, message **@BotFather** → `/newbot` → follow the prompts → copy
   the **bot token** it gives you.
2. Add your new bot to the shift-handover group chat (or just message it
   directly for a 1-on-1 alert channel).
3. Get the **chat id**: send any message to the bot/group, then visit
   `https://api.telegram.org/bot<token>/getUpdates` in a browser and read the
   `"chat":{"id": ...}` value from the JSON.
4. In `.streamlit/secrets.toml`:
   ```toml
   [telegram]
   telegram_bot_token = "123456789:AA...your-token..."
   telegram_chat_id = "-1001234567890"
   ```

### Email (SMTP)
Works with Gmail, Outlook, or any SMTP provider. For Gmail, generate an
[App Password](https://myaccount.google.com/apppasswords) (not your normal
password) and use:

```toml
[smtp]
smtp_host = "smtp.gmail.com"
smtp_port = 587
smtp_user = "yourfactory@gmail.com"
smtp_password = "your-16-char-app-password"
smtp_from = "yourfactory@gmail.com"
smtp_to = "manager@example.com,owner@example.com"
```

Restart `streamlit run app.py` after editing secrets so it picks up the new
values.

### Automatic end-of-shift trigger (optional)
`notifications.send_shift_summary_now()` can be called from anywhere, so you
can wire an automatic trigger with Windows Task Scheduler running a small
script at 06:00 / 14:00 / 22:00 that calls:

```python
from datetime import date
import db, reports, notifications

db.init_db()
summary = reports.build_shift_summary(date.today(), db.get_current_shift())
text = reports.format_shift_summary_text(summary)
notifications.send_shift_summary_now(text)
```

---

## 7. Database: SQLite today, PostgreSQL tomorrow

By default, CosmoTrack uses a local SQLite file (`cosmotrack.db`) — zero setup,
perfect for a single-site LAN deployment. The entire data layer (`db.py`) is
written against **SQLAlchemy**, so switching to PostgreSQL is a **one-line
config change**, not a rewrite:

```toml
# .streamlit/secrets.toml
DATABASE_URL = "postgresql+psycopg2://USER:PASSWORD@HOST:5432/DBNAME"
```

Indexes on `entry_date`, `shift_name`, `batch_no`, and `department` are
defined in the ORM models and are created on both engines, so 5+ years of
records (60+ months) stay fast to query on either backend. `migrate_db()` runs
automatically on every startup and only **adds** anything missing — it never
drops data — so upgrading an existing database (schema changes between
CosmoTrack versions) is safe.

### Migrating to Supabase PostgreSQL + Streamlit Cloud (for remote access)

1. Create a free project at [supabase.com](https://supabase.com) → **Project
   Settings → Database** → copy the **Connection string** (URI format).
2. **Export your existing SQLite data** (optional, if you have history to
   carry over): use the **Backups** page (admin) to download `cosmotrack.db`,
   then use a tool like [`pgloader`](https://pgloader.io/) to migrate it into
   the new Supabase database, or re-enter recent records manually if the
   history is short.
3. Push this project to a **private GitHub repository**.
4. Go to [share.streamlit.io](https://share.streamlit.io) → **New app** → pick
   your repo/branch → **Advanced settings → Secrets** → paste the contents of
   your local `secrets.toml`, replacing `DATABASE_URL` with the Supabase
   connection string (and adding `psycopg2-binary` is already covered by
   `requirements.txt`).
5. Deploy. Streamlit Cloud now serves CosmoTrack over the internet with the
   same codebase, same roles, same everything — only the database location
   changed.
6. For PostgreSQL, take backups via Supabase's own dashboard (**Database →
   Backups**) or `pg_dump "$DATABASE_URL" > backup.sql` instead of the
   SQLite-file download on the **Backups** page (that page detects the engine
   and tells you so automatically).

---

## 8. Data Integrity Rules (what the app enforces, and where)

| Rule | Enforced in |
|---|---|
| Duplicate Batch Number blocked (per product) | `db.add_production_entry()` / `db.check_duplicate_batch()` |
| Operators can only INSERT, never edit/delete | No update/delete functions exist for operator entries in `db.py` — only `admin_update_record()` / `admin_delete_record()` |
| Admin edits/deletes require a Correction Reason + audit snapshot | `db.admin_update_record()` / `db.admin_delete_record()` → `audit_log` table |
| Auto shift detection (A 06–14, B 14–22, C 22–06) with manual override | `db.get_current_shift()`; every entry form shows the auto value and lets the operator pick a different one for delayed register entries (flagged via `shift_override`) |
| No negative numbers; Rejected ≤ Actual; Failed ≤ Tested; mandatory Batch/Machine | `db.py` validation helpers, raised as `ValueError` and shown as a form error |

---

## 9. Troubleshooting

- **"Batch Number already exists!"** — that Batch ID was already used for the
  same Product/SKU (possibly by another shift). Check with QC/Production lead
  before changing it; use the admin Correction Console if the batch really
  was mis-keyed.
- **Can't reach the app from another PC on LAN** — confirm you started it with
  `--server.address 0.0.0.0`, confirm both devices are on the same Wi-Fi/LAN
  (not guest Wi-Fi, which usually isolates devices), and check the Windows
  Firewall rule from §4.
- **Telegram/Email "not configured" error** — double-check
  `.streamlit/secrets.toml` exists (not just the `.example` file) and restart
  the app after editing it.
- **Forgot the admin password** — stop the app, open `cosmotrack.db` with any
  SQLite browser (e.g. "DB Browser for SQLite"), and update the `users` table
  row for `admin` — or simplest: delete `cosmotrack.db` to reset everything to
  defaults (⚠️ this erases all data, so only do this before go-live).
- **"Copy for WhatsApp" button doesn't copy anything** — on a plain `http://`
  LAN address, some browsers restrict the modern clipboard API; the button
  already falls back to an older copy method for that case, but if it still
  doesn't work, use the copy icon on the report box right above it (Streamlit's
  own code-block copy icon), which always works regardless of connection type.
