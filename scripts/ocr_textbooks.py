"""OCR scanned (image-only) textbook PDFs and index them into the local RAG store.

Run with the OCR venv:  .venv-ocr/bin/python scripts/ocr_textbooks.py [--max-pages N]
Resumable: finished books are recorded in textbook_sources and skipped next run.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.dskp_rag import DSKPRAGStore, _SUBJECT_FOLDER_MAP, _local_embed  # noqa: E402

TEXTBOOKS = ROOT / "data" / "textbooks"


def todo_books(store: DSKPRAGStore) -> list[Path]:
    with store._connect() as conn:
        pending = {
            r["source_name"]
            for r in conn.execute(
                "SELECT source_name FROM textbook_sources WHERE status = 'no_text_needs_ocr'"
            )
        }
    return [p for p in sorted(TEXTBOOKS.glob("*/*/*.pdf")) if str(p.relative_to(TEXTBOOKS)) in pending]


def ocr_book(store: DSKPRAGStore, engine, pdf: Path, max_pages: int | None) -> int:
    rel = str(pdf.relative_to(TEXTBOOKS))
    level = pdf.parent.parent.name.replace("_", " ").title()
    subj_key = pdf.parent.name.lower()
    subjek = _SUBJECT_FOLDER_MAP.get(subj_key, subj_key.replace("_", " ").title())
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    m = re.search(r"Pages:\s+(\d+)", info)
    pages = int(m.group(1)) if m else 0
    if max_pages:
        pages = min(pages, max_pages)
    rows: list[tuple] = []
    with tempfile.TemporaryDirectory() as tmp:
        for page in range(1, pages + 1):
            prefix = Path(tmp) / "p"
            subprocess.run(
                ["pdftoppm", "-f", str(page), "-l", str(page), "-r", "110", "-jpeg", str(pdf), str(prefix)],
                capture_output=True,
            )
            imgs = sorted(Path(tmp).glob("p*.jpg"))
            if not imgs:
                continue
            try:
                result, _ = engine(str(imgs[0]))
            except Exception:
                result = None
            for img in imgs:
                img.unlink(missing_ok=True)
            text = re.sub(r"\s+", " ", " ".join(r[1] for r in (result or []))).strip()
            for part, start in enumerate(range(0, len(text), 500)):
                snippet = text[start : start + 600].strip()
                if len(snippet) < 40:
                    continue
                cid = "tb-" + hashlib.blake2b(f"{rel}:{page}:{part}".encode(), digest_size=6).hexdigest()
                emb = _local_embed(f"{subjek} {level} {snippet}").tobytes()
                rows.append((cid, subjek, level, rel, page, snippet, emb))
            if page % 10 == 0:
                print(f"    {rel}: {page}/{pages} pages", flush=True)
    with store._connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO textbook_chunks (id, subjek, tingkatan_tahun, source_name, page_num, content, embedding) VALUES (?,?,?,?,?,?,?)",
            rows,
        )
        status = "indexed_ocr" if rows else "ocr_failed"
        conn.execute(
            "INSERT OR REPLACE INTO textbook_sources (source_name, chunk_count, status) VALUES (?,?,?)",
            (rel, len(rows), status),
        )
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=None, help="limit pages per book (for testing)")
    args = ap.parse_args()
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()
    store = DSKPRAGStore()
    books = todo_books(store)
    print(f"{len(books)} scanned book(s) to OCR", flush=True)
    for pdf in books:
        n = ocr_book(store, engine, pdf, args.max_pages)
        print(f"  [OCR] {pdf.name}: {n} chunks", flush=True)
    print("done. total textbook chunks:", store.textbook_count())


if __name__ == "__main__":
    main()
