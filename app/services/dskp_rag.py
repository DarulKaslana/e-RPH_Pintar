from __future__ import annotations

import gzip
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import unicodedata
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


def _decode_jawi_textbook_page(raw_page: str) -> str:
    """Decode DBP TraditionalJawi-Identity-H (U+0180..U+024F) textbook pages into clean Unicode Jawi."""
    if not raw_page:
        return ""
    has_dbp_jawi = sum(1 for c in raw_page if 0x0180 <= ord(c) <= 0x024F) >= 8
    if not has_dbp_jawi:
        return re.sub(r"\s+", " ", raw_page).strip()

    cleaned = re.sub(r"/[A-Za-z()_]+", " ", raw_page)

    def _map_char(ch: str) -> str:
        o = ord(ch)
        if o == 3:
            return " "
        if o == 0x10:
            return "-"
        if o == 0x11:
            return "."
        if o == 0x0184:
            return "لله"
        if 0x0210 <= o <= 0x0213:
            return "لا"
        if 0x0217 <= o <= 0x0218:
            return "ۏ"
        if 0x0219 <= o <= 0x021C:
            return "ڽ"
        if 0x021D <= o <= 0x0220:
            return "چ"
        if 0x0221 <= o <= 0x0224:
            return "ڬ"
        if 0x0225 <= o <= 0x0227:
            return "ڠ"
        if 0x0228 <= o <= 0x022B:
            return "ڤ"
        if 0x022C <= o <= 0x0230:
            return "ك"
        if 0xFE80 <= o + 0xFCED <= 0xFEFC:
            mapped = unicodedata.normalize("NFKC", chr(o + 0xFCED))
            return "ڠ" if mapped == "غ" else mapped
        return ch

    def _decode_run(m: re.Match) -> str:
        return "".join(_map_char(c) for c in reversed(m.group(0)))

    out_lines = []
    for ln in cleaned.splitlines():
        if re.search(r"\.indd\b", ln):
            continue
        out_lines.append(re.sub(r"[\x03\x10\x11\u0180-\u024f]+", _decode_run, ln))
    joined = " ".join(out_lines)
    joined = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u0180-\u024f]", "", joined)
    return re.sub(r"\s+", " ", joined).strip()


def _local_embed(text: str) -> np.ndarray:
    """Deterministic 384-d multilingual character n-gram + word embedding (100% offline)."""
    vec = np.zeros(_EMBED_DIM, dtype=np.float32)
    normalized = re.sub(r"\s+", " ", text.lower()).strip()
    if not normalized:
        return vec

    tokens = re.findall(r"[a-z0-9.\u0600-\u06ff]+", normalized)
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
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seed_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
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
        prelim_offset = 0
        for page_idx, page in enumerate(reader.pages, start=1):
            try:
                extracted = page.extract_text() or ""
                if re.search(r"Prelim.*\.indd\b", extracted):
                    prelim_offset = page_idx
                    continue
                raw = _decode_jawi_textbook_page(extracted)
            except Exception:
                continue
            if len(raw) < 40:
                continue
            book_page = max(1, page_idx - prelim_offset) if prelim_offset else page_idx
            # Split long pages into ~600-char chunks with 100-char overlap
            step = 500
            for part_idx, start in enumerate(range(0, len(raw), step)):
                snippet = raw[start : start + 600].strip()
                if len(snippet) < 40:
                    continue
                chunk_id = f"tb-{hashlib.blake2b(f'{label}:{book_page}:{part_idx}'.encode(), digest_size=6).hexdigest()}"
                emb = _local_embed(f"{subjek} {tingkatan_tahun} {snippet}").tobytes()
                rows_to_insert.append(
                    (chunk_id, subjek, tingkatan_tahun, label, book_page, snippet, emb)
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
        seed_digest = ""
        if _BUNDLED_DSKP_SEED.exists():
            seed_bytes = _BUNDLED_DSKP_SEED.read_bytes()
            seed_digest = hashlib.blake2b(seed_bytes, digest_size=16).hexdigest()
            with self._connect() as conn:
                meta = conn.execute(
                    "SELECT value FROM seed_meta WHERE key = 'dskp_seed_digest'"
                ).fetchone()
                cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM dskp_chunks").fetchone()
                current_cnt = int(cnt_row["cnt"]) if cnt_row else 0
                if meta and meta["value"] == seed_digest and current_cnt >= 2000:
                    return current_cnt
                # Seed bundle changed or upgrading from old truncated cloud DB: wipe stale dskp_chunks cleanly
                if current_cnt > 0 and (not meta or meta["value"] != seed_digest):
                    conn.execute("DELETE FROM dskp_chunks")
            items = json.loads(gzip.decompress(seed_bytes).decode("utf-8"))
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
            if seed_digest:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO seed_meta (key, value) VALUES ('dskp_seed_digest', ?)",
                        (seed_digest,),
                    )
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
            if seed_digest:
                conn.execute(
                    "INSERT OR REPLACE INTO seed_meta (key, value) VALUES ('dskp_seed_digest', ?)",
                    (seed_digest,),
                )
        return self.count()

    def ensure_textbook_seeded(self) -> int:
        if not _BUNDLED_TEXTBOOK_SEED.exists():
            return self.textbook_count()

        tb_bytes = _BUNDLED_TEXTBOOK_SEED.read_bytes()
        tb_digest = hashlib.blake2b(tb_bytes, digest_size=16).hexdigest()
        current = self.textbook_count()
        with self._connect() as conn:
            meta = conn.execute(
                "SELECT value FROM seed_meta WHERE key = 'textbook_seed_digest'"
            ).fetchone()
            if current > 0 and meta and meta["value"] == tb_digest:
                return current
            if current > 0 and (not meta or meta["value"] != tb_digest):
                conn.execute("DELETE FROM textbook_chunks")

        tb_items = json.loads(gzip.decompress(tb_bytes).decode("utf-8"))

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
                conn.execute(
                    "INSERT OR REPLACE INTO seed_meta (key, value) VALUES ('textbook_seed_digest', ?)",
                    (tb_digest,),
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
        is_jawi = primary.subjek.strip().lower() == "pendidikan islam"
        header = "Pupils can:" if is_en else ("موريد بوليه:" if is_jawi else "Murid boleh:")
        combined_teks = header + "\n" + "\n".join(f"{c.sp_kod} {c.sp_teks}" for c in ordered)
        sp_range = f"{ordered[0].sp_kod} - {ordered[-1].sp_kod}"
        best_sk_teks = re.split(r"\b(?:Murid\s+b|موريد\s+بوليه|\d+\.\d+\.\d+)\b", best_sk_teks)[0].strip() or primary.sk_teks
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
        is_moral = subjek.strip().lower() == "pendidikan moral"
        pdf_tag = "muzik" if "muzik" in pdf_path.name.lower() else ("psv" if "seni-visual" in pdf_path.name.lower() else "")
        if pdf_tag == "muzik":
            current_tema = "Modul Pendidikan Muzik"
        elif pdf_tag == "psv":
            current_tema = "Modul Pendidikan Seni Visual"

        seen_table_header = False
        prev_is_cefr = False
        prev_has_right_col = False
        prev_sp_col_start = 20
        prev_sk_col_end = 20
        prev_right_hdr_min = 75

        for page_txt in pages:
            lines = page_txt.splitlines()
            if not lines:
                continue

            hdr_lines = lines[:20]
            hdr_block = "\n".join(hdr_lines)
            has_table_hdr = bool(
                re.search(
                    r"STANDARD\s+KANDUNGAN|STANDARD\s+PEMBELAJARAN|CONTENT\s+STANDARD|LEARNING\s+STANDARD",
                    hdr_block,
                )
            )
            if has_table_hdr:
                seen_table_header = True
            elif not seen_table_header:
                # Skip introductory prose pages before the first DSKP table header
                continue

            sk_col_end = prev_sk_col_end
            sp_col_start = prev_sp_col_start
            is_cefr_page = prev_is_cefr if not has_table_hdr else False
            right_hdr_positions: list[int] = []

            if has_table_hdr:
                for ln in hdr_lines:
                    m_ls_hdr = re.search(r"LEARNING\s+STANDARD", ln)
                    if m_ls_hdr:
                        is_cefr_page = True
                        sp_col_start = max(40, m_ls_hdr.start() - 2)
                        m_focus = re.search(r"\bFOCUS\b", ln)
                        sk_col_end = max(24, m_focus.start() - 2) if m_focus else min(38, sp_col_start - 10)
                        break
                    m_sp_hdr = re.search(r"STANDARD\s+PEMBELAJARAN", ln)
                    if m_sp_hdr:
                        sp_col_start = max(12, m_sp_hdr.start() - 2)
                        sk_col_end = sp_col_start

            # Measure actual SP column start from real codes on the page
            code_pat = r"(?:^|\s{2,})(\d+\.\d+)\s+[A-Z(]" if is_moral else r"(?:^|\s{2,})(\d+\.\d+\.\d+)\b"
            sp_starts = [
                m.start(1)
                for ln in lines
                for m in [re.search(code_pat, ln)]
                if m and (not is_moral or m.start(1) >= 10)
            ]
            if sp_starts:
                actual_sp_col = min(sp_starts)
                if is_cefr_page or (has_table_hdr and actual_sp_col >= 55 and "LEARNING STANDARD" in hdr_block.upper()):
                    is_cefr_page = True
                    sp_col_start = max(0, actual_sp_col - 1)
                    sk_col_end = min(38, sp_col_start // 2)
                elif actual_sp_col >= 10:
                    sp_col_start = max(0, actual_sp_col - 1)
                    sk_col_end = sp_col_start
            elif not has_table_hdr:
                # Continuation page with no SP codes at all (e.g. closing glossary/appendix)
                continue

            if has_table_hdr and not is_cefr_page:
                for ln in hdr_lines:
                    for m in re.finditer(
                        r"STANDARD\s+PRESTASI|TAHAP\s+PENGUASAAN|\bTAHAP\b|TAFSIRAN|\bCATATAN\b|PERFORMANCE|\bREMARKS\b",
                        ln,
                        re.IGNORECASE,
                    ):
                        if m.start() > sp_col_start + 16:
                            right_hdr_positions.append(m.start())
                has_right_col = bool(right_hdr_positions)
                right_hdr_min = min(right_hdr_positions) if right_hdr_positions else 999
            else:
                has_right_col = False if is_cefr_page else prev_has_right_col
                right_hdr_min = prev_right_hdr_min

            if not has_right_col or is_cefr_page:
                # 2-column table (SK + SP) or 3-column CEFR (SK + Focus + LS): never chop the right side!
                tp_col_start = 999
            else:
                # Find the empty vertical cell gutter between SP column and right-hand column (TP / Catatan)
                body_lines = [
                    ln
                    for ln in lines
                    if not re.search(
                        r"STANDARD\s+KANDUNGAN|STANDARD\s+PEMBELAJARAN|CONTENT\s+STANDARD|LEARNING\s+STANDARD|"
                        r"STANDARD\s+PRESTASI|TAHAP|PENGUASAAN|TAFSIRAN|CATATAN|REMARKS|KSSR\s+",
                        ln,
                        re.IGNORECASE,
                    )
                ]
                lo = sp_col_start + 22
                hi = max(lo + 5, right_hdr_min + 4)
                best_c = max(lo, right_hdr_min - 2)
                best_hits = 999999
                found_zero = False
                for c in range(lo, hi + 1):
                    hits = sum(1 for ln in body_lines if len(ln) > c and ln[c] != " ")
                    if hits == 0 and c >= lo + 2:
                        best_c = c
                        best_hits = 0
                        found_zero = True
                    elif not found_zero and hits < best_hits:
                        best_hits = hits
                        best_c = c
                tp_col_start = best_c

            prev_is_cefr = is_cefr_page
            prev_has_right_col = has_right_col
            prev_sp_col_start = sp_col_start
            prev_sk_col_end = sk_col_end
            prev_right_hdr_min = right_hdr_min

            # Detect topic heading like "4.0 TUMBUHAN", "ASPEK 1 : ...", or "TEMA 1 : ..."
            for ln in lines[:12]:
                stripped = ln.strip()
                if (
                    re.match(r"^\d+\.0\s+[A-Z]", stripped)
                    or re.match(r"^(?:TEMA|UNIT|ASPEK|BIDANG|MODUL)\s+\d+", stripped, re.IGNORECASE)
                ):
                    current_tema = re.sub(r"\s+", " ", stripped)
                    break

            active_sk_kod: str | None = None
            active_sk_parts: list[str] = []
            active_sp_kod: str | None = None
            active_sp_parts: list[str] = []

            def flush_sk() -> None:
                nonlocal active_sk_kod, active_sk_parts
                if active_sk_kod and active_sk_parts:
                    txt = re.sub(r"\s+", " ", " ".join(active_sk_parts)).strip()
                    if len(txt) > 2 and txt.count("@") < 2:
                        sk_map[active_sk_kod] = txt
                active_sk_kod = None
                active_sk_parts = []

            def flush_sp() -> None:
                nonlocal active_sp_kod, active_sp_parts
                if active_sp_kod:
                    txt = re.sub(r"\s+", " ", " ".join(active_sp_parts)).strip()
                    txt = txt.replace("\uf0b7", "•").replace("\uf02d", "-")
                    if len(txt) > 6 and txt.count("@") < 2 and not re.fullmatch(r"[\d.\s]+", txt):
                        if is_moral and active_sp_kod.count(".") == 1:
                            sk_kod = f"{active_sp_kod.split('.')[0]}.0"
                        else:
                            sk_kod = ".".join(active_sp_kod.split(".")[:2])
                        sp_entries.append((current_tema, sk_kod, active_sp_kod, txt[:800]))
                active_sp_kod = None
                active_sp_parts = []

            for ln in lines:
                raw_left = ln[:sk_col_end].strip()
                left = re.split(r"\s{3,}", raw_left)[0].strip() if is_cefr_page else raw_left
                raw_mid = ln[sp_col_start:tp_col_start].strip() if len(ln) > sp_col_start else ""
                mid = re.split(r"\s{3,}", raw_mid)[-1].strip() if is_cefr_page else raw_mid
                # If a 2-column or wide row accidentally has 4+ spaces before stray TP/Catatan notes, keep SP side clean
                if has_right_col and not is_cefr_page and re.search(r"\s{5,}(?:Nota:|Cadangan|TP\s*\d|[1-6]\s+[A-Z])", mid):
                    mid = re.split(r"\s{5,}", mid)[0].strip()

                # Left column: SK like "4.1 Tumbuhan", "1.1" (CEFR multi-line), or "1." (Pendidikan Moral)
                if is_moral:
                    m_sk_moral = re.match(r"^(\d+)\.(?:\s+(.*))?$", left)
                    if m_sk_moral:
                        flush_sk()
                        flush_sp()
                        active_sk_kod = f"{m_sk_moral.group(1)}.0"
                        first_txt = (m_sk_moral.group(2) or "").strip()
                        active_sk_parts = [first_txt] if first_txt else []
                    elif active_sk_kod and left and not re.match(r"^(?:STANDARD|KANDUNGAN|KSSR|\d+$)", left, re.IGNORECASE):
                        active_sk_parts.append(left)
                    elif not left and active_sk_kod and len(active_sk_parts) >= 1:
                        flush_sk()
                else:
                    m_sk = re.match(r"^(\d+\.\d+)(?:\s+(.*))?$", raw_left if is_cefr_page else left)
                    if m_sk and not re.match(r"^\d+\.\d+\.\d+", left):
                        flush_sk()
                        if not is_cefr_page:
                            flush_sp()
                        active_sk_kod = m_sk.group(1)
                        rest = (m_sk.group(2) or "").strip()
                        sk_first = re.split(r"\s{3,}", rest)[0].strip() if rest else ""
                        active_sk_parts = [sk_first] if sk_first else []
                    elif active_sk_kod and left and not re.match(r"^(?:STANDARD|KANDUNGAN|CONTENT|KSSR|KSSM|\d+$)", left, re.IGNORECASE):
                        active_sk_parts.append(left)
                    elif not left and active_sk_kod and active_sk_parts:
                        flush_sk()

                # Middle column: SP like "4.1.1 Menyatakan..." (or "1.1 Menyatakan..." for Moral)
                mid_clean = re.sub(r"\s+[1-6]$", "", mid).strip()
                sp_match_pat = r"^(\d+\.\d+)\s+(.+)$" if is_moral else r"^(\d+\.\d+\.\d+)\s*(.*)$"
                m_sp = re.match(sp_match_pat, mid_clean)
                if m_sp:
                    flush_sp()
                    active_sp_kod = m_sp.group(1)
                    active_sp_parts = [m_sp.group(2)] if m_sp.group(2) else []
                elif active_sp_kod and mid_clean and not re.match(
                    r"^(?:STANDARD|PEMBELAJARAN|LEARNING|Murid\s+boleh|Pupils\s+(?:will\s+be\s+)?able|CATATAN|TAHAP|\d+$)",
                    mid_clean,
                    re.IGNORECASE,
                ):
                    active_sp_parts.append(mid_clean)
                elif is_cefr_page and not mid_clean and active_sp_kod:
                    flush_sp()

            flush_sk()
            flush_sp()

        # Deduplicate by (sp_kod), preferring clean text without embedded other SK/SP codes
        best_by_sp: dict[str, tuple[str, str, str, str]] = {}
        for tema, sk_kod, sp_kod, sp_teks in sp_entries:
            cleaned_sp = re.split(r"\s+(?:K?\d+\.\d+\.\d+)\s+[A-Z]", sp_teks)[0].strip()
            if len(cleaned_sp) < 6:
                continue
            prev = best_by_sp.get(sp_kod)
            if not prev or len(cleaned_sp) > len(prev[3]):
                best_by_sp[sp_kod] = (tema, sk_kod, sp_kod, cleaned_sp)

        tag_part = f"-{pdf_tag}" if pdf_tag else ""
        rows_to_insert = []
        for idx, (sp_kod, (tema, sk_kod, _, sp_teks)) in enumerate(list(best_by_sp.items())[:200]):
            sk_teks = sk_map.get(sk_kod) or f"Standard Kandungan {sk_kod}"
            if pdf_tag == "muzik" and not sk_teks.lower().startswith("muzik"):
                sk_teks = f"{sk_teks} (Muzik)"
            elif pdf_tag == "psv" and "seni" not in sk_teks.lower():
                sk_teks = f"{sk_teks} (Seni Visual)"
            tajuk = sk_teks if not sk_teks.startswith("Standard Kandungan ") else tema
            chunk = DSKPChunk(
                id=f"{kurikulum.lower()}-{subjek.lower()}{tag_part}-{tingkatan_tahun.lower().replace(' ', '')}-{sp_kod}-{idx}",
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

        if rows_to_insert:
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
        return len(rows_to_insert)
