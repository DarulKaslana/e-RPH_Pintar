# e-RPH Pintar

Generate curriculum-accurate **Rancangan Pengajaran Harian (RPH)** for Malaysian Primary Schools (**KSSR Tahun 1–6**) in seconds. Edit interactively in the browser or generate on the go via Telegram, then export straight to official 8-column KPM `.docx` and `.pdf`.

**Live:** https://e-rphpintar-production.up.railway.app/  
**Telegram Bot:** https://t.me/RPH_AI_Partner_Bot

## About

Hello Malaysian teachers & builder community! 📚🍎

We're participating in the IlmuCode Hackathon, building **e-RPH Pintar**.

It started as a simple idea after seeing how many hours Malaysian primary school (*Sekolah Rendah*) teachers spend every week manually writing and formatting daily lesson plans (*RPH*) — constantly cross-referencing long BPK **DSKP** PDFs, matching *Standard Kandungan (SK)* with *Standard Pembelajaran (SP)*, and looking up KPM textbook pages.

Then it grew into something bigger. Teachers aren't always sitting at a desk with fast Wi-Fi — sometimes they're planning lessons between classes on their phone, or teaching in *luar bandar* schools with spotty internet. That's where the **offline-first RAG + 24/7 Hermes Telegram companion** idea came from 🤝

Here's how it works: you pick your subject, **Tahun 1–6**, class, and **Standard Kandungan**, add your lesson idea, and get a complete KPM-ready Borang RPH right away.

- 📖 **DSKP & Textbook Grounded**: Powered by local RAG over official BPK KSSR DSKP standards and KPM primary textbooks (with automatic *Bahasa Inggeris* localization for English lessons).
- 📝 **Interactive 8-Column KPM Borang**: Tweak text inline, click `/` checkboxes right on the preview, and export identical **Word (`.docx`)** and **PDF (`.pdf`)** files ready for inspection.
- 🤖 **Hermes Telegram Bot (`@RPH_AI_Partner_Bot`)**: Build RPHs step-by-step via `/rph` on your phone, download `.docx` / `.pdf` directly in chat, and keep your history synced with the web app.

We'd really appreciate your input: for teachers (or anyone with *cikgu* friends and family!), which part of preparing weekly RPH takes the most time, and what would you want added next (weekly timetable batching, custom school templates, PBD trackers, something else)?

Try it here: https://e-rphpintar-production.up.railway.app/ (or chat with `@RPH_AI_Partner_Bot` on Telegram!)

Built for our *cikgu-cikgu*, with a lil help from AI tools (pinky promise hihi 🤞). Thank you so much! 🙏  
Selamat mengajar! 🎉

## Who It's For

At its heart, this project was built for **my mom** — who isn't super tech-savvy — and our main target of **senior Malaysian primary school teachers aged 50+**.

Many modern AI and EdTech tools feel overwhelming with complicated prompts, cluttered dashboards, and confusing settings. For veteran *cikgu-cikgu* who have dedicated decades to teaching, technology shouldn't feel intimidating or add extra stress after school hours. **e-RPH Pintar** is designed specifically so they feel comfortable and confident preparing their daily RPH reports:

- **Zero prompt engineering**: Simple dropdowns for *Subjek*, *Tahun*, and *Standard Kandungan* — no complicated AI commands needed.
- **Calm, familiar paper look**: Looks just like the real 8-column school *Borang RPH* they already know, with simple click-to-tick `/` checkboxes and direct click-to-edit text.
- **Telegram step-by-step guide**: Senior teachers already use chat apps every day — with Hermes (`@RPH_AI_Partner_Bot`), they just tap `/rph`, answer simple step-by-step questions, and receive a ready-to-print `.docx` or `.pdf` right on their phone.

## Features

- **Primary School KSSR Focus (Tahun 1–6)**: Strict year and subject isolation across official BPK primary subjects, with automatic SK-to-SP expansion and numeric curriculum sorting.
- **Bilingual Auto-Localization**: Automatically switches Borang RPH headers, *Hari*, and lesson structure to full English when **Bahasa Inggeris** is selected.
- **WYSIWYG Borang RPH Preview**: Warm editorial workspace with inline `contenteditable` fields, interactive `/` checkboxes (*Kriteria Kejayaan*, *BBM*, *Pentaksiran*, *Aras Pemikiran*), *Kehadiran* counter, and saved RPH history.
- **1:1 `.docx` & `.pdf` Export**: Generates clean 8-column Malaysian school tables in Word and converts via headless LibreOffice so PDFs match 100%.
- **24/7 Telegram Companion**: Guided 7-step `/rph` wizard, quick single-line `/rph`, `/docx`, `/pdf`, `/history`, and `/load <id>`.

## Tech

FastAPI + Python 3.12, Vanilla HTML/CSS/JS (HopeRise warm editorial design tokens in `static/styles.css`), SQLite + deterministic 384-d NumPy vector RAG (indexing official BPK KSSR DSKP PDFs via `pdftotext` and KPM textbooks via `pypdf` / OCR). Local LLM support via Ollama (`qwen2.5:3b`) with an instant deterministic DSKP-grounded fallback when running without a GPU. `python-docx` + headless LibreOffice Writer handle `.docx` and `.pdf` generation, `httpx` powers the async Hermes Telegram Bot, and everything runs together in a single Docker container on Railway.

## Run

```bash
git clone https://github.com/DarulKaslana/e-RPH_Pintar.git
cd e-RPH_Pintar
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Web UI (http://127.0.0.1:8000)
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Optional: Hermes Telegram Bot (set TELEGRAM_BOT_TOKEN in .env)
python3 -m app.hermes_bot
```
