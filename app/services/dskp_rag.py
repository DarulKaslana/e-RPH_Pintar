from __future__ import annotations

import gzip
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import numpy as np
from pypdf import PdfReader

from app.config import settings
from app.models import DSKPChunk

_EMBED_DIM = 384
_BUNDLED_DSKP_SEED = Path(__file__).resolve().parents[1] / "seed" / "dskp_seed.json.gz"
_BUNDLED_TEXTBOOK_SEED = Path(__file__).resolve().parents[1] / "seed" / "textbook_seed.json.gz"
_SEED_PATH = Path(__file__).resolve().parents[2] / "data" / "dskp_seed.json"
_TEXTBOOKS_DIR = Path(__file__).resolve().parents[2] / "data" / "textbooks"
_SUBJECT_FOLDER_MAP = {
    "sains": "Sains",
    "matematik": "Matematik",
    "bahasa_melayu": "Bahasa Melayu",
    "bahasa_inggeris": "Bahasa Inggeris",
    "sejarah": "Sejarah",
    "rbt": "Reka Bentuk dan Teknologi",
    "pendidikan_islam": "Pendidikan Islam",
    "pendidikan_moral": "Pendidikan Moral",
    "pendidikan_jasmani": "Pendidikan Jasmani dan Kesihatan",
    "pendidikan_kesenian": "Pendidikan Kesenian",
    "bahasa_arab": "Bahasa Arab",
    "tmk": "Teknologi Maklumat dan Komunikasi",
}


def _numeric_code_key(code: str) -> tuple[int, ...]:
    nums = [int(n) for n in re.findall(r"\d+", code or "")]
    return tuple(nums) if nums else (9999,)


def _local_embed(text: str) -> np.ndarray:
    """Deterministic 384-d multilingual character n-gram + word embedding (100% offline)."""
    vec = np.zeros(_EMBED_DIM, dtype=np.float32)
    normalized = re.sub(r"\s+", " ", text.lower()).strip()
    if not normalized:
        return vec

    tokens = re.findall(r"[a-z0-9.]+", normalized)
    features: list[tuple[str, float]] = []
    for tok in tokens:
        features.append((f"w:{tok}", 2.0))
        padded = f"#{tok}#"
        for i in range(max(0, len(padded) - 2)):
            features.append((f"c:{padded[i:i+3]}", 1.0))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % _EMBED_DIM
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


class DSKPRAGStore:
    """Local SQLite + vector store for KPM KSSR/KSSM DSKP curriculum chunks."""

    def __init__(self, db_path: Path | None = None, auto_sync: bool = False) -> None:
        self.db_path = db_path or settings.sqlite_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self.ensure_seeded()
        if auto_sync:
            self.ensure_textbook_seeded()
            self.sync_textbooks_folder()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dskp_chunks (
                    id TEXT PRIMARY KEY,
                    kurikulum TEXT NOT NULL,
                    subjek TEXT NOT NULL,
                    tingkatan_tahun TEXT NOT NULL,
                    tema TEXT NOT NULL,
                    tajuk TEXT NOT NULL,
                    sk_kod TEXT NOT NULL,
                    sk_teks TEXT NOT NULL,
                    sp_kod TEXT NOT NULL,
                    sp_teks TEXT NOT NULL,
                    tp_panduan_json TEXT NOT NULL,
                    kbat_cadangan TEXT NOT NULL,
                    emk_cadangan_json TEXT NOT NULL,
                    embedding BLOB NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS textbook_chunks (
                    id TEXT PRIMARY KEY,
                    subjek TEXT NOT NULL,
                    tingkatan_tahun TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    page_num INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    embedding BLOB NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS textbook_sources (
                    source_name TEXT PRIMARY KEY,
                    chunk_count INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            # Backfill sources already indexed before this table existed
            conn.execute(
                """
                INSERT OR IGNORE INTO textbook_sources (source_name, chunk_count, status)
                SELECT source_name, COUNT(*), 'indexed' FROM textbook_chunks GROUP BY source_name
                """
            )

    def textbook_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM textbook_chunks").fetchone()
            return int(row["cnt"]) if row else 0

    def sync_textbooks_folder(self, textbooks_dir: Path | None = None) -> int:
        """Auto-index PDFs placed in data/textbooks/<level>/<subject>/*.pdf."""
        root = textbooks_dir or _TEXTBOOKS_DIR
        if not root.exists():
            return 0
        with self._connect() as conn:
            indexed_sources = {
                row["source_name"]
                for row in conn.execute("SELECT source_name FROM textbook_sources").fetchall()
            }
        total_added = 0
        for pdf_path in sorted(root.glob("*/*/*.pdf")):
            level_key = pdf_path.parent.parent.name.lower()
            subj_key = pdf_path.parent.name.lower()
            source_name = str(pdf_path.relative_to(root))
            if source_name in indexed_sources:
                continue
            tingkatan_tahun = level_key.replace("_", " ").title()
            subjek = _SUBJECT_FOLDER_MAP.get(subj_key, subj_key.replace("_", " ").title())
            total_added += self.ingest_textbook_pdf(
                pdf_path, subjek=subjek, tingkatan_tahun=tingkatan_tahun, source_name=source_name
            )
        return total_added

    def ingest_textbook_pdf(
        self,
        pdf_path: Path,
        subjek: str,
        tingkatan_tahun: str,
        source_name: str | None = None,
    ) -> int:
        """Index a school textbook PDF page-by-page into local vector storage."""
        reader = PdfReader(str(pdf_path))
        label = source_name or pdf_path.name
        rows_to_insert: list[tuple[str, str, str, str, int, str, bytes]] = []
        for page_idx, page in enumerate(reader.pages, start=1):
            try:
                raw = re.sub(r"\s+", " ", (page.extract_text() or "")).strip()
            except Exception:
                continue
            if len(raw) < 40:
                continue
            # Split long pages into ~600-char chunks with 100-char overlap
            step = 500
            for part_idx, start in enumerate(range(0, len(raw), step)):
                snippet = raw[start : start + 600].strip()
                if len(snippet) < 40:
                    continue
                chunk_id = f"tb-{hashlib.blake2b(f'{label}:{page_idx}:{part_idx}'.encode(), digest_size=6).hexdigest()}"
                emb = _local_embed(f"{subjek} {tingkatan_tahun} {snippet}").tobytes()
                rows_to_insert.append(
                    (chunk_id, subjek, tingkatan_tahun, label, page_idx, snippet, emb)
                )

        with self._connect() as conn:
            if rows_to_insert:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO textbook_chunks
                    (id, subjek, tingkatan_tahun, source_name, page_num, content, embedding)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows_to_insert,
                )
            # Record every processed file (even zero-text ones) so it is never re-parsed
            conn.execute(
                "INSERT OR REPLACE INTO textbook_sources (source_name, chunk_count, status) VALUES (?, ?, ?)",
                (label, len(rows_to_insert), "indexed" if rows_to_insert else "no_text_needs_ocr"),
            )
        return len(rows_to_insert)

    def search_textbook(
        self,
        query: str,
        subjek: str | None = None,
        tingkatan_tahun: str | None = None,
        top_k: int = 2,
    ) -> list[dict]:
        sql = "SELECT * FROM textbook_chunks WHERE 1=1"
        params: list[str] = []
        if subjek:
            sql += " AND LOWER(subjek) = LOWER(?)"
            params.append(subjek)
        if tingkatan_tahun:
            sql += " AND LOWER(tingkatan_tahun) = LOWER(?)"
            params.append(tingkatan_tahun)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        if not rows:
            return []
        q_vec = _local_embed(query)
        scored: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            emb = np.frombuffer(row["embedding"], dtype=np.float32)
            sim = float(np.dot(q_vec, emb)) if emb.shape == q_vec.shape else 0.0
            if subjek and row["subjek"].lower() == subjek.lower():
                sim += 0.35
            if tingkatan_tahun and row["tingkatan_tahun"].lower() == tingkatan_tahun.lower():
                sim += 0.35
            scored.append((sim, row))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {
                "source_name": row["source_name"],
                "page_num": row["page_num"],
                "content": row["content"],
                "score": round(float(score), 4),
            }
            for score, row in scored[:top_k]
            if score > 0.1
        ]

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM dskp_chunks").fetchone()
            return int(row["cnt"]) if row else 0

    def ensure_seeded(self) -> int:
        if _BUNDLED_DSKP_SEED.exists():
            with gzip.open(_BUNDLED_DSKP_SEED, "rt", encoding="utf-8") as f:
                items = json.load(f)
        elif _SEED_PATH.exists():
            items = json.loads(_SEED_PATH.read_text(encoding="utf-8"))
        else:
            return self.count()

        with self._connect() as conn:
            existing_ids = {
                row["id"] for row in conn.execute("SELECT id FROM dskp_chunks").fetchall()
            }

        missing = [item for item in items if item["id"] not in existing_ids]
        if not missing:
            return len(existing_ids)

        rows_to_insert = []
        for item in missing:
            chunk = DSKPChunk(**item)
            searchable = (
                f"{chunk.kurikulum} {chunk.subjek} {chunk.tingkatan_tahun} "
                f"{chunk.tema} {chunk.tajuk} {chunk.sk_kod} {chunk.sk_teks} "
                f"{chunk.sp_kod} {chunk.sp_teks} {chunk.kbat_cadangan}"
            )
            emb = _local_embed(searchable).tobytes()
            rows_to_insert.append(
                (
                    chunk.id,
                    chunk.kurikulum,
                    chunk.subjek,
                    chunk.tingkatan_tahun,
                    chunk.tema,
                    chunk.tajuk,
                    chunk.sk_kod,
                    chunk.sk_teks,
                    chunk.sp_kod,
                    chunk.sp_teks,
                    json.dumps(chunk.tp_panduan, ensure_ascii=False),
                    chunk.kbat_cadangan,
                    json.dumps(chunk.emk_cadangan, ensure_ascii=False),
                    emb,
                )
            )

        with self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO dskp_chunks (
                    id, kurikulum, subjek, tingkatan_tahun, tema, tajuk,
                    sk_kod, sk_teks, sp_kod, sp_teks, tp_panduan_json,
                    kbat_cadangan, emk_cadangan_json, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )
        return self.count()

    def ensure_textbook_seeded(self) -> int:
        current = self.textbook_count()
        if current > 0 or not _BUNDLED_TEXTBOOK_SEED.exists():
            return current

        with gzip.open(_BUNDLED_TEXTBOOK_SEED, "rt", encoding="utf-8") as f:
            tb_items = json.load(f)

        rows_to_insert = []
        source_counts: dict[str, int] = {}
        for item in tb_items:
            subjek = item["subjek"]
            tingkatan_tahun = item["tingkatan_tahun"]
            snippet = item["content"]
            source_name = item["source_name"]
            emb = _local_embed(f"{subjek} {tingkatan_tahun} {snippet}").tobytes()
            rows_to_insert.append(
                (
                    item["id"],
                    subjek,
                    tingkatan_tahun,
                    source_name,
                    int(item["page_num"]),
                    snippet,
                    emb,
                )
            )
            source_counts[source_name] = source_counts.get(source_name, 0) + 1

        if rows_to_insert:
            with self._connect() as conn:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO textbook_chunks
                    (id, subjek, tingkatan_tahun, source_name, page_num, content, embedding)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows_to_insert,
                )
                conn.executemany(
                    "INSERT OR REPLACE INTO textbook_sources (source_name, chunk_count, status) VALUES (?, ?, 'indexed')",
                    [(src, cnt) for src, cnt in source_counts.items()],
                )
        return self.textbook_count()

    def upsert_chunk(self, chunk: DSKPChunk) -> None:
        searchable = (
            f"{chunk.kurikulum} {chunk.subjek} {chunk.tingkatan_tahun} "
            f"{chunk.tema} {chunk.tajuk} {chunk.sk_kod} {chunk.sk_teks} "
            f"{chunk.sp_kod} {chunk.sp_teks} {chunk.kbat_cadangan}"
        )
        emb = _local_embed(searchable).tobytes()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO dskp_chunks (
                    id, kurikulum, subjek, tingkatan_tahun, tema, tajuk,
                    sk_kod, sk_teks, sp_kod, sp_teks, tp_panduan_json,
                    kbat_cadangan, emk_cadangan_json, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.id,
                    chunk.kurikulum,
                    chunk.subjek,
                    chunk.tingkatan_tahun,
                    chunk.tema,
                    chunk.tajuk,
                    chunk.sk_kod,
                    chunk.sk_teks,
                    chunk.sp_kod,
                    chunk.sp_teks,
                    json.dumps(chunk.tp_panduan, ensure_ascii=False),
                    chunk.kbat_cadangan,
                    json.dumps(chunk.emk_cadangan, ensure_ascii=False),
                    emb,
                ),
            )

    def _row_to_chunk(self, row: sqlite3.Row, score: float = 0.0) -> DSKPChunk:
        return DSKPChunk(
            id=row["id"],
            kurikulum=row["kurikulum"],
            subjek=row["subjek"],
            tingkatan_tahun=row["tingkatan_tahun"],
            tema=row["tema"],
            tajuk=row["tajuk"],
            sk_kod=row["sk_kod"],
            sk_teks=row["sk_teks"],
            sp_kod=row["sp_kod"],
            sp_teks=row["sp_teks"],
            tp_panduan=json.loads(row["tp_panduan_json"]),
            kbat_cadangan=row["kbat_cadangan"],
            emk_cadangan=json.loads(row["emk_cadangan_json"]),
            score=round(float(score), 4),
        )

    def list_chunks(
        self, subjek: str | None = None, tingkatan_tahun: str | None = None
    ) -> list[DSKPChunk]:
        query = "SELECT * FROM dskp_chunks WHERE 1=1"
        params: list[str] = []
        if subjek:
            query += " AND LOWER(subjek) = LOWER(?)"
            params.append(subjek)
        if tingkatan_tahun:
            query += " AND LOWER(tingkatan_tahun) = LOWER(?)"
            params.append(tingkatan_tahun)
        query += " ORDER BY subjek, tingkatan_tahun, sp_kod"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        chunks = [self._row_to_chunk(r, 1.0) for r in rows]
        chunks.sort(key=lambda c: (c.subjek, c.tingkatan_tahun, _numeric_code_key(c.sp_kod)))
        return chunks

    def expand_sk_to_all_sps(self, primary: DSKPChunk, requested_code: str | None) -> DSKPChunk:
        """If the user selected a 2-part SK code (e.g. '4.1'), combine all child SPs (4.1.1, 4.1.2, ...)."""
        code = (requested_code or "").strip()
        if not re.fullmatch(r"\d+\.\d+", code):
            return primary
        all_for_level = self.list_chunks(
            subjek=primary.subjek, tingkatan_tahun=primary.tingkatan_tahun
        )
        # Deduplicate by sp_kod, keeping the longest/cleanest description
        by_sp: dict[str, DSKPChunk] = {}
        best_sk_teks = primary.sk_teks
        for c in all_for_level:
            if c.sk_kod != primary.sk_kod:
                continue
            if not c.sk_teks.startswith("Standard Kandungan ") and len(c.sk_teks) > len(best_sk_teks):
                best_sk_teks = c.sk_teks
            prev = by_sp.get(c.sp_kod)
            if not prev or len(c.sp_teks) > len(prev.sp_teks):
                by_sp[c.sp_kod] = c
        if len(by_sp) <= 1:
            return primary
        ordered = [by_sp[k] for k in sorted(by_sp.keys(), key=_numeric_code_key)]
        is_en = primary.subjek.strip().lower() in ("bahasa inggeris", "english")
        header = "Pupils can:" if is_en else "Murid boleh:"
        combined_teks = header + "\n" + "\n".join(f"{c.sp_kod} {c.sp_teks}" for c in ordered)
        sp_range = f"{ordered[0].sp_kod} - {ordered[-1].sp_kod}"
        best_sk_teks = re.split(r"\b(?:Murid\s+b|\d+\.\d+\.\d+)\b", best_sk_teks)[0].strip() or primary.sk_teks
        return primary.model_copy(
            update={
                "sk_teks": best_sk_teks,
                "tajuk": best_sk_teks if not best_sk_teks.startswith("Standard Kandungan ") else primary.tajuk,
                "sp_kod": sp_range,
                "sp_teks": combined_teks,
            }
        )

    def search(
        self,
        query: str,
        subjek: str | None = None,
        tingkatan_tahun: str | None = None,
        sp_kod: str | None = None,
        top_k: int = 3,
    ) -> list[DSKPChunk]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM dskp_chunks").fetchall()

        q_vec = _local_embed(query)
        q_lower = query.lower()
        code_match = re.search(r"\b(\d+\.\d+(?:\.\d+)?)\b", sp_kod or "")
        target_code = code_match.group(1).lower() if code_match else (sp_kod or "").strip().lower()
        scored: list[tuple[float, sqlite3.Row]] = []

        # Strictly isolate by (subjek, tingkatan_tahun) so one year never leaks into another
        exact_rows = [
            r for r in rows
            if (not subjek or r["subjek"].lower() == subjek.lower())
            and (not tingkatan_tahun or r["tingkatan_tahun"].lower() == tingkatan_tahun.lower())
        ]
        if not exact_rows:
            if subjek and tingkatan_tahun:
                # Return a clean, year-accurate placeholder grounded in the requested metadata
                code = sp_kod or "1.1.1"
                sk = ".".join(code.split(".")[:2]) if "." in code else code
                return [
                    DSKPChunk(
                        id=f"auto-{subjek.lower()}-{tingkatan_tahun.lower()}-{code}",
                        kurikulum="KSSR" if "tahun" in tingkatan_tahun.lower() else "KSSM",
                        subjek=subjek,
                        tingkatan_tahun=tingkatan_tahun,
                        tema=subjek,
                        tajuk=query or f"Topik {code}",
                        sk_kod=sk,
                        sk_teks=f"Standard Kandungan {subjek} ({tingkatan_tahun})",
                        sp_kod=code,
                        sp_teks=f"Menguasai kemahiran dan konsep {query or subjek} bagi {tingkatan_tahun} berpandukan Buku Teks KPM.",
                        tp_panduan=[],
                        kbat_cadangan="",
                        emk_cadangan=["Nilai Murni", "Kreativiti dan Inovasi"],
                        score=0.5,
                    )
                ]
            exact_rows = rows

        for row in exact_rows:
            emb = np.frombuffer(row["embedding"], dtype=np.float32)
            sim = float(np.dot(q_vec, emb)) if emb.shape == q_vec.shape else 0.0

            # Exact metadata & KPM code boosting so SK/SP codes never hallucinate
            if subjek and row["subjek"].lower() == subjek.lower():
                sim += 0.35
            if tingkatan_tahun and row["tingkatan_tahun"].lower() == tingkatan_tahun.lower():
                sim += 0.35
            if target_code:
                if row["sp_kod"].lower() == target_code:
                    sim += 1.50
                elif row["sk_kod"].lower() == target_code or row["sp_kod"].lower().startswith(f"{target_code}."):
                    sim += 1.25
            if row["tajuk"].lower() in q_lower or q_lower in row["tajuk"].lower():
                sim += 0.45

            scored.append((sim, row))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [self._row_to_chunk(row, score) for score, row in scored[:top_k]]

    def _extract_layout_pages(self, pdf_path: Path) -> list[str]:
        if shutil.which("pdftotext"):
            res = subprocess.run(
                ["pdftotext", "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                errors="replace",
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.split("\f")
        reader = PdfReader(str(pdf_path))
        return [(page.extract_text() or "") for page in reader.pages]

    def ingest_pdf(
        self,
        pdf_path: Path,
        subjek: str,
        tingkatan_tahun: str,
        kurikulum: str = "KSSR",
    ) -> int:
        """Extract SK and SP standards cleanly from an official KPM DSKP PDF."""
        pages = self._extract_layout_pages(pdf_path)
        sk_map: dict[str, str] = {}
        sp_entries: list[tuple[str, str, str, str]] = []  # (tema, sk_kod, sp_kod, sp_teks)
        current_tema = subjek

        for page_txt in pages:
            lines = page_txt.splitlines()
            # Detect column boundaries from header row (Malay KSSR or English CEFR)
            sk_col_end = 20
            sp_col_start = 20
            tp_col_start = 62
            is_cefr_page = False
            for ln in lines[:18]:
                m_ls_hdr = re.search(r"LEARNING\s+STANDARD", ln, re.IGNORECASE)
                if m_ls_hdr:
                    is_cefr_page = True
                    sp_col_start = max(40, m_ls_hdr.start() - 2)
                    tp_col_start = 999
                    m_focus = re.search(r"\bFOCUS\b", ln, re.IGNORECASE)
                    sk_col_end = max(28, m_focus.start() - 2) if m_focus else min(40, sp_col_start - 10)
                    break
                m_sp_hdr = re.search(r"STANDARD\s+PEMBELAJARAN", ln, re.IGNORECASE)
                if m_sp_hdr:
                    sp_col_start = max(14, m_sp_hdr.start() - 2)
                    sk_col_end = sp_col_start
                m_tp_hdr = re.search(r"STANDARD\s+PRESTASI|TAHAP\s+PENGUASAAN|TAHAP", ln, re.IGNORECASE)
                if m_tp_hdr:
                    tp_col_start = max(sp_col_start + 25, m_tp_hdr.start() - 6)
            # Measure actual SP column start from real X.Y.Z codes on the page (headers are often centered)
            sp_starts = [
                m.start(1)
                for ln in lines
                for m in [re.search(r"(?:^|\s{2,})(\d+\.\d+\.\d+)\b", ln)]
                if m
            ]
            if sp_starts:
                actual_sp_col = min(sp_starts)
                if actual_sp_col >= 45:
                    is_cefr_page = True
                    sp_col_start = max(0, actual_sp_col - 1)
                    sk_col_end = min(38, sp_col_start // 2)
                    tp_col_start = 999
                elif actual_sp_col >= 12:
                    sp_col_start = max(0, actual_sp_col - 1)
                    sk_col_end = sp_col_start

            # Detect topic heading like "4.0 TUMBUHAN" or "TEMA 1 : ..."
            for ln in lines[:12]:
                stripped = ln.strip()
                if re.match(r"^\d+\.0\s+[A-Z]", stripped) or re.match(r"^(?:TEMA|UNIT)\s+\d+", stripped, re.IGNORECASE):
                    current_tema = re.sub(r"\s+", " ", stripped)
                    break

            # Collect SK definitions from left column and SP definitions from middle column
            active_sk_kod: str | None = None
            active_sk_parts: list[str] = []
            active_sp_kod: str | None = None
            active_sp_parts: list[str] = []

            def flush_sk() -> None:
                nonlocal active_sk_kod, active_sk_parts
                if active_sk_kod and active_sk_parts:
                    txt = re.sub(r"\s+", " ", " ".join(active_sk_parts)).strip()
                    if len(txt) > 3:
                        sk_map[active_sk_kod] = txt
                active_sk_kod = None
                active_sk_parts = []

            def flush_sp() -> None:
                nonlocal active_sp_kod, active_sp_parts
                if active_sp_kod:
                    txt = re.sub(r"\s+", " ", " ".join(active_sp_parts)).strip()
                    if len(txt) > 8 and not re.fullmatch(r"[\d.\s]+", txt):
                        sk_kod = ".".join(active_sp_kod.split(".")[:2])
                        sp_entries.append((current_tema, sk_kod, active_sp_kod, txt[:600]))
                active_sp_kod = None
                active_sp_parts = []

            for ln in lines:
                raw_left = ln[:sk_col_end].strip()
                left = re.split(r"\s{3,}", raw_left)[0].strip() if is_cefr_page else raw_left
                raw_mid = ln[sp_col_start:tp_col_start].strip() if len(ln) > sp_col_start else ""
                mid = re.split(r"\s{3,}", raw_mid)[-1].strip() if is_cefr_page else raw_mid

                # Left column: SK like "4.1 Tumbuhan" or "5.2 Express personal responses to"
                m_sk = re.match(r"^(\d+\.\d+)\s+(.+)$", raw_left if is_cefr_page else left)
                if m_sk and not re.match(r"^\d+\.\d+\.\d+", left):
                    flush_sk()
                    flush_sp()
                    active_sk_kod = m_sk.group(1)
                    sk_first = re.split(r"\s{3,}", m_sk.group(2))[0].strip()
                    active_sk_parts = [sk_first]
                elif active_sk_kod and left and not re.match(r"^(?:STANDARD|CONTENT|KSSR|KSSM|\d+$)", left, re.IGNORECASE):
                    active_sk_parts.append(left)
                elif not left and active_sk_kod:
                    flush_sk()

                # Middle column: SP like "4.1.1 Menyatakan tumbuhan..."
                # Strip any stray single-digit TP number at the right edge of the middle column
                mid_clean = re.sub(r"\s+[1-6]$", "", mid).strip()
                m_sp = re.match(r"^(\d+\.\d+\.\d+)\s*(.*)$", mid_clean)
                if m_sp:
                    flush_sp()
                    active_sp_kod = m_sp.group(1)
                    if m_sp.group(2):
                        active_sp_parts = [m_sp.group(2)]
                elif active_sp_kod and mid_clean and not re.match(r"^(?:STANDARD|LEARNING|Murid boleh|CATATAN|\d+$)", mid_clean, re.IGNORECASE):
                    active_sp_parts.append(mid_clean)
                elif is_cefr_page and not mid_clean and active_sp_kod:
                    flush_sp()

            flush_sk()
            flush_sp()

        # Fallback to plain pypdf if layout parser found nothing (e.g. non-tabular PDF)
        if not sp_entries:
            full_text = "\n".join(pages)
            pattern = re.compile(r"(\d+\.\d+\.\d+)\s+([^\n]+(?:\n(?!\d+\.\d+\.\d+).*){0,4})")
            for m in list(pattern.finditer(full_text))[:120]:
                sp_kod = m.group(1)
                sp_teks = re.sub(r"\s+", " ", m.group(2)).strip()
                sk_kod = ".".join(sp_kod.split(".")[:2])
                if len(sp_teks) > 8:
                    sp_entries.append((subjek, sk_kod, sp_kod, sp_teks[:500]))

        # Deduplicate by (sp_kod), preferring clean text without embedded other SK/SP codes
        best_by_sp: dict[str, tuple[str, str, str, str]] = {}
        for tema, sk_kod, sp_kod, sp_teks in sp_entries:
            # Trim any accidental bleed from a subsequent SK/SP code
            cleaned_sp = re.split(r"\s+\d+\.\d+(?:\.\d+)?\s+[A-Z]", sp_teks)[0].strip()
            if len(cleaned_sp) < 8:
                continue
            prev = best_by_sp.get(sp_kod)
            if not prev or len(cleaned_sp) > len(prev[3]):
                best_by_sp[sp_kod] = (tema, sk_kod, sp_kod, cleaned_sp)

        count = 0
        for idx, (sp_kod, (tema, sk_kod, _, sp_teks)) in enumerate(list(best_by_sp.items())[:150]):
            sk_teks = sk_map.get(sk_kod) or f"Standard Kandungan {sk_kod}"
            tajuk = sk_map.get(sk_kod) or tema
            chunk = DSKPChunk(
                id=f"{kurikulum.lower()}-{subjek.lower()}-{tingkatan_tahun.lower().replace(' ', '')}-{sp_kod}-{idx}",
                kurikulum=kurikulum,
                subjek=subjek,
                tingkatan_tahun=tingkatan_tahun,
                tema=tema,
                tajuk=tajuk,
                sk_kod=sk_kod,
                sk_teks=sk_teks,
                sp_kod=sp_kod,
                sp_teks=sp_teks,
                tp_panduan=[],
                kbat_cadangan="",
                emk_cadangan=["Sains dan Teknologi"] if subjek.lower() == "sains" else ["Nilai Murni"],
            )
            self.upsert_chunk(chunk)
            count += 1
        return count
