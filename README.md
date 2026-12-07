# e-RPH Pintar

An offline-first **Rancangan Pengajaran Harian (e-RPH)** generator built for **Malaysian Primary School (KSSR Tahun 1–6)** teachers — featuring a clean Web UI, local DSKP & textbook RAG, exact 8-column KPM `.docx` / `.pdf` export, and a 24/7 **Hermes Telegram Bot** (`@RPH_AI_Partner_Bot`).

## Key Features

- **100% Primary School KSSR (Tahun 1–6)**
  - Strictly isolated by subject and year (`Tahun 1` through `Tahun 6`) so standards never leak across levels.
  - Full **English localization** automatically enabled when generating RPH for **Bahasa Inggeris / English**.
- **Local RAG over Official BPK DSKP & KPM Textbooks**
  - SQLite + deterministic 384-d offline vector embeddings (works with zero internet and zero paid API keys).
  - Supports ingesting official KPM DSKP PDFs (including multi-column BM KSSR and 3-column CEFR English tables) and school textbooks with automatic page references (`Rujukan Buku Teks`).
  - Auto-populates the **Standard Kandungan (SK)** dropdown and expands selected SK codes into all child **Standard Pembelajaran (SP)** codes.
- **Local LLM + Offline DSKP Fallback**
  - Uses local **Ollama** (`qwen2.5:3b`) when available, with an instant deterministic DSKP-grounded fallback when running offline or on lightweight cloud containers.
- **Exact 8-Column KPM Borang RPH Export (`.docx` & `.pdf`)**
  - WYSIWYG interactive web preview with clickable `/` checkboxes and inline editing.
  - Exports identical **Word (`.docx`)** and **PDF (`.pdf`)** files via LibreOffice, with proper *Kehadiran* formatting (`28 / 30` or `____ / 30`) and a clean *Refleksi / Catatan* column for teacher notes.
- **Hermes Telegram Bot (`@RPH_AI_Partner_Bot`)**
  - Full parity with the Web UI: guided 7-step `/rph` wizard (`Subjek` → `Tahun 1–6` → `Kelas` → `Standard Kandungan` → `Aktiviti` → `Kehadiran` → `Tarikh & Masa`), quick one-line `/rph`, `/docx`, `/pdf`, `/history`, and `/load <id>`.
- **Shared RPH History**
  - Generated RPH records are persisted in SQLite and accessible from both the Web UI and Telegram bot.

## Quick Start (Local)

```bash
git clone https://github.com/DarulKaslana/e-RPH_Pintar.git
cd e-RPH_Pintar
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Run the Web App

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open `http://127.0.0.1:8000` in your browser.

### Run the Hermes Telegram Bot

Add your `TELEGRAM_BOT_TOKEN` (from `@BotFather`) to `.env`, then run:

```bash
python3 -m app.hermes_bot
```

### Download Official KSSR DSKP Standards (Optional)

```bash
python3 scripts/download_dskp.py
```

## Cloud Deployment (24/7 Web + Telegram Bot)

This repository includes a production [Dockerfile](Dockerfile) and [scripts/start_cloud.sh](scripts/start_cloud.sh) that runs both the **FastAPI Web UI** and the **Hermes Telegram Bot** inside a single container (with `libreoffice-writer` pre-installed for `.pdf` export).

### Deploy on Railway
1. Create a **New Project → Deploy from GitHub Repo** and select `DarulKaslana/e-RPH_Pintar`.
2. Add your `TELEGRAM_BOT_TOKEN` under **Variables**.
3. Attach a persistent **Volume** at `/app/data`.
4. Click **Settings → Networking → Generate Domain** to get your public HTTPS URL.

### Deploy on a VPS (Docker Compose)
```bash
cp .env.example .env
# Add TELEGRAM_BOT_TOKEN in .env
docker compose up -d --build
```

## Running Tests

```bash
pytest -v
```
