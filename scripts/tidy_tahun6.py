"""One-off cleanup: file Tahun 6 downloads into subject folders and fix DB labels."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T6 = ROOT / "data" / "textbooks" / "tahun_6"
DB = ROOT / "data" / "rph_sovereign.db"

# file name -> subject folder (None = delete: duplicate / mis-filed / corrupt)
PLAN: dict[str, str | None] = {
    "Bahasa Melayu Tahun 1 SK_.pdf": None,          # Tahun 1 book mis-filed on Tahun 6 page
    "Bahasa Melayu Tahun 6 SK.pdf": None,           # duplicate of bahasa_melayu/ copy
    "Matematik Tahun 6 SK.pdf": None,               # truncated download (no PDF trailer)
    "Sejarah Tahun 6 SK.pdf": None,                 # truncated download (no PDF trailer)
    "English Year 6 SK Textbook.pdf": "bahasa_inggeris",
    "Pendidikan Islam Tahun 6.pdf": "pendidikan_islam",
    "Pendidikan Jasmani Tahun 6 SK.pdf": "pendidikan_jasmani",
    "Pendidikan Kesihatan Tahun 6 SK.pdf": "pendidikan_jasmani",
    "Pendidikan Moral Tahun 6 SK.pdf": "pendidikan_moral",
    "Pendidikan Muzik Tahun 6 SK.pdf": "pendidikan_kesenian",
    "Pendidikan Seni Visual Tahun 6 SK.pdf": "pendidikan_kesenian",
    "Reka Bentuk dan Teknologi Tahun 6 SK.pdf": "rbt",
    "Sains Tahun 6 SK.pdf": "sains",
    "Tahun 6 TMK.pdf": "tmk",
    "BUKU TEKS BAHASA ARAB TAHUN 6 (KSSR).pdf": "bahasa_arab",
}

conn = sqlite3.connect(DB, timeout=60)
for name, folder in PLAN.items():
    src = T6 / name
    if folder is None:
        conn.execute(
            "DELETE FROM textbook_chunks WHERE source_name = ? AND tingkatan_tahun = 'Tahun 6'", (name,)
        )
        conn.execute("DELETE FROM textbook_sources WHERE source_name = ?", (name,))
        if src.exists():
            src.unlink()
            print(f"deleted  {name}")
        continue
    dest_dir = T6 / folder
    dest_dir.mkdir(exist_ok=True)
    if src.exists():
        shutil.move(str(src), str(dest_dir / name))
    new_rel = f"tahun_6/{folder}/{name}"
    conn.execute("UPDATE textbook_chunks SET source_name = ? WHERE source_name = ?", (new_rel, name))
    conn.execute("DELETE FROM textbook_sources WHERE source_name = ?", (name,))
    n = conn.execute("SELECT COUNT(*) FROM textbook_chunks WHERE source_name = ?", (new_rel,)).fetchone()[0]
    conn.execute(
        "INSERT OR REPLACE INTO textbook_sources (source_name, chunk_count, status) VALUES (?, ?, ?)",
        (new_rel, n, "indexed" if n else "no_text_needs_ocr"),
    )
    print(f"filed    {new_rel}  ({n} chunks)")

# stray zero-chunk markers with short names
conn.execute("DELETE FROM textbook_sources WHERE source_name NOT LIKE 'tahun_%/%'")
conn.commit()
print("total chunks:", conn.execute("SELECT COUNT(*) FROM textbook_chunks").fetchone()[0])
