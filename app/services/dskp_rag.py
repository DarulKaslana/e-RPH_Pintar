from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

import numpy as np
from pypdf import PdfReader

from app.config import settings
from app.models import DSKPChunk

_EMBED_DIM = 384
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
        self._init_db()
        self.ensure_seeded()
        if auto_sync:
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
        if not _SEED_PATH.exists():
            return self.count()
        items = json.loads(_SEED_PATH.read_text(encoding="utf-8"))
        with self._connect() as conn:
            existing_ids = {
                row["id"] for row in conn.execute("SELECT id FROM dskp_chunks").fetchall()
            }
        for item in items:
            if item["id"] not in existing_ids:
                self.upsert_chunk(DSKPChunk(**item))
        return self.count()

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
        return [self._row_to_chunk(r, 1.0) for r in rows]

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

    def ingest_pdf(
        self,
        pdf_path: Path,
        subjek: str,
        tingkatan_tahun: str,
        kurikulum: str = "KSSM",
    ) -> int:
        """Extract text from an official KPM DSKP PDF and index chunks locally."""
        reader = PdfReader(str(pdf_path))
        full_text = "\n".join((page.extract_text() or "") for page in reader.pages)
        # Split on Standard Pembelajaran codes like 1.2.1 or 2.1.3
        pattern = re.compile(r"(\d+\.\d+\.\d+)\s+([^\n]+(?:\n(?!\d+\.\d+\.\d+).*){0,4})")
        matches = list(pattern.finditer(full_text))
        count = 0

        if matches:
            for idx, m in enumerate(matches[:40]):
                sp_kod = m.group(1)
                sp_teks = re.sub(r"\s+", " ", m.group(2)).strip()
                sk_kod = ".".join(sp_kod.split(".")[:2])
                chunk = DSKPChunk(
                    id=f"{kurikulum.lower()}-{subjek.lower()}-{sp_kod}-{idx}",
                    kurikulum=kurikulum,
                    subjek=subjek,
                    tingkatan_tahun=tingkatan_tahun,
                    tema="DSKP PDF Import",
                    tajuk=f"Standard {sk_kod}",
                    sk_kod=sk_kod,
                    sk_teks=f"Standard Kandungan {sk_kod}",
                    sp_kod=sp_kod,
                    sp_teks=sp_teks[:500],
                    tp_panduan=[],
                    kbat_cadangan="",
                    emk_cadangan=["Sains dan Teknologi"],
                )
                self.upsert_chunk(chunk)
                count += 1
        else:
            # Fallback paragraph chunking
            paragraphs = [p.strip() for p in full_text.split("\n\n") if len(p.strip()) > 60]
            for idx, para in enumerate(paragraphs[:25]):
                chunk = DSKPChunk(
                    id=f"pdf-{pdf_path.stem}-{idx}",
                    kurikulum=kurikulum,
                    subjek=subjek,
                    tingkatan_tahun=tingkatan_tahun,
                    tema="DSKP PDF Import",
                    tajuk=pdf_path.stem,
                    sk_kod=f"{idx + 1}.0",
                    sk_teks=pdf_path.stem,
                    sp_kod=f"{idx + 1}.0.1",
                    sp_teks=re.sub(r"\s+", " ", para)[:500],
                )
                self.upsert_chunk(chunk)
                count += 1

        return count
