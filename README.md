# RPH-Sovereign (`e-RPH Luar Bandar & PDPA Edge`)

An offline-first, PDPA-compliant **Rancangan Pengajaran Harian (RPH)** & **Pentaksiran Bilik Darjah (PBD)** copilot built for Malaysian schools using a **Hybrid Edge-to-Sovereign Architecture**:

1. **Stage 1 — Local Edge Inference (100% Offline)**
   - **Local Quantized LLM (Ollama)**: Calls `http://localhost:11434` (`qwen2.5:3b` / `phi4-mini`) for structured JSON Borang RPH generation with automatic DSKP-grounded fallback when Ollama is not running.
   - **Local Voice-to-Refleksi (`faster-whisper`)**: Transcribes spoken Bahasa Melayu / Rojak teacher reflections locally, with browser `MediaRecorder` support and a demo-mode fallback.
   - **Local PDPA Sanitizer**: Strips and tokenizes student full names (`[MURID_01]`), MyKid/MyKad numbers (`[MYKID_01]`), class names (`[KELAS_01]`), phone numbers, and emails before any cloud sync.

2. **Stage 2 — Local RAG over KPM DSKP (SQLite + Vector Embeddings)**
   - Indexes KPM KSSR/KSSM Dokumen Standard Kurikulum dan Pentaksiran (DSKP) chunks locally in SQLite with cosine similarity search (`bge-m3` via Ollama when available, plus deterministic offline multilingual TF-IDF/n-gram embeddings).
   - Supports ingesting official KPM DSKP PDFs via `pypdf`.

3. **Stage 3 — ILMU Sovereign Cloud Sync & Refinement (Online Mode)**
   - Routes **only PDPA-sanitized** prompts to YTL AI Labs' **ILMU API** (`ILMU_API_BASE` / `ILMU_API_KEY`) to polish formal Bahasa Melayu *Refleksi* for *Guru Besar / Pengetua* inspection and generate differentiated **Latihan Pemulihan / Pengukuhan / Pengayaan** worksheets.

4. **1-Click KPM Export**
   - Exports Borang RPH and Pemulihan worksheets to `.docx` and `.pdf`.

## Quick Start

```bash
cd /home/kaslana/.gemini/antigravity/scratch/rph-sovereign
cp .env.example .env
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open `http://127.0.0.1:8000` in your browser.

## Running Tests

```bash
pytest -v
```
