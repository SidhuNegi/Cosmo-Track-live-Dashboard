# 🧴 CosmoTrack — Live Manufacturing Intelligence System

**CosmoTrack** is a role-based, real-time manufacturing intelligence and shop-floor monitoring system built for beauty and cosmetics production plants. It replaces fragmented paper shift registers with live visibility across **Production, Quality Control (QC), Maintenance, Inventory, and Plant Management**.

👉 **Live Cloud-Synced Web PWA (Trial Mode — No signup or password required):**  
https://cosmo-track-live-dashboard.netlify.app

---

## ✨ Key Features

- **Role-Based Access Control (6 Dedicated Views):**
  - 📊 **Factory Manager / Admin:** Full Executive Dashboard, Shop-Floor TV Mode, Shift Handover, CSV Exports, and all entry forms.
  - 🏭 **Production Operator:** Batch production & rejection entry with automatic duplicate batch-number locking per SKU.
  - 🔬 **QC Inspector:** Sample testing, pass/fail validation, and defect category logging.
  - 🛠️ **Maintenance Technician:** Machine breakdown & downtime logging with live machine status updates (`Running` / `Under Maintenance`).
  - 📦 **Store / Inventory Admin:** Raw material & packaging `IN`/`OUT` ledger with automatic low-stock reorder alerts.
  - 📺 **Shop-Floor TV Mode:** Full-screen, read-only live KPI & machine status display with 30-second auto-refresh.
- **☁️ Real-Time Multi-Device Cloud Sync (Supabase):** Entries logged on any mobile device or workstation sync instantly across the Executive Dashboard and Shop-Floor TV.
- **📱 Installable Progressive Web App (PWA):** Lightweight web app (`manifest.json` + `sw.js`) that installs directly to Android, iOS, or Desktop home screens—no app store required.
- **⚡ Built-in Operational Integrity:** Automatic Shift detection (`Shift A / B / C`), strict input validations (`Rejected <= Actual`, `Passed + Failed <= Tested`), and 1-click **Shift Handover Summaries** formatted for manual copy-paste into WhatsApp or Telegram.

---

## 🏗️ Dual-Frontend Architecture

| Layer | Technology | Status / Purpose |
| :--- | :--- | :--- |
| **Web PWA (`cosmotrack-web/`)** | HTML5, Tailwind CSS, Chart.js, Service Worker | **Live on Netlify** — Zero-latency, installable mobile & shop-floor TV frontend |
| **Cloud Database** | **Supabase (PostgreSQL)** | **Live** — Real-time multi-device persistence across `machines`, `materials`, `production`, `qc`, and `maintenance` tables |
| **Python Suite (`app.py`)** | Python, Streamlit, SQLAlchemy, Plotly, Pytest | Analytical dashboard, local LAN SQLite/PostgreSQL support, automated test suite, and Telegram/Email notification module (`notifications.py`) |

---

## 🔔 Alerts & Notifications Status

- **Web PWA (Netlify):** Uses **1-click Shift Handover copy** for WhatsApp/Telegram. Automated bot push alerts are **not live yet** in the PWA (planned via Netlify Functions or Supabase Edge Functions).
- **Python / Streamlit Suite:** Supports configured Telegram/Email alerts via `notifications.py` when secrets are set in `.streamlit/secrets.toml` or Streamlit Cloud Secrets.

---

## 🚀 Quick Start

### 1. Live Web PWA (Instant Access)
Open https://cosmo-track-live-dashboard.netlify.app, select any role card in **Trial Mode**, and start logging or viewing live plant data.  
To install as an app, click **Install App / Add to Home Screen** in your browser.

### 2. Run the Python / Streamlit Suite Locally
```bash
# Clone the repository from GitHub
cd Cosmo-Track-live-Dashboard
python -m venv .venv
.venv\Scripts\activate      # Windows PowerShell
pip install -r requirements.txt
streamlit run app.py
```

---

## 📁 Repository Structure

```text
Cosmo-Track-live-Dashboard/
├── cosmotrack-web/          # Installable Netlify PWA (Supabase-connected)
│   ├── index.html           # Main PWA app, role cards, charts & cloud sync
│   ├── manifest.json        # PWA install manifest
│   └── sw.js                # Service Worker
├── notifications.py         # Python/Streamlit Telegram & Email alert helper
├── app.py                   # Streamlit analytical dashboard
├── tests/                   # Automated pytest verification suite
└── README.md                # Project documentation
```

---

## 👤 Author

**SIDDHARTH NEGI**  
GitHub: @SidhuNegi
