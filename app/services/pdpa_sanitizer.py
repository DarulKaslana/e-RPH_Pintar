from __future__ import annotations

import re
import sqlite3
import uuid
from pathlib import Path

from app.config import settings
from app.models import PDPAMatch, SanitizeResponse

# Malaysian class stream names commonly used in SK / SMK
_CLASS_STREAMS = (
    "Bestari|Arif|Cemerlang|Dedikasi|Dinamik|Amanah|Cekal|Jaya|Maju|Wawasan|"
    "Bijak|Pintar|Gemilang|Terbilang|Harmoni|Murni|Sejahtera|Ikhlas|Setia|"
    "Melur|Mawar|Kenanga|Anggerik|Delima|Zamrud|Nilam|Berlian|Mutiara|"
    "Ibnu Sina|Al-Farabi|Al-Khawarizmi|Alpha|Beta|Gamma|Delta|Sigma"
)

_MALAYSIAN_FIRST_NAMES = {
    "ahmad", "muhammad", "mohd", "mohamad", "nur", "nurul", "siti", "aiman",
    "danish", "haziq", "farah", "aisyah", "aishah", "amir", "amirul", "izzat",
    "hakim", "syafiq", "syahir", "zulkifli", "faizal", "hafiz", "khairul",
    "wan", "nik", "tengku", "raja", "syed", "sharifah", "lim", "tan", "lee",
    "wong", "chan", "chong", "ng", "goh", "ong", "raj", "kumar", "muthu",
    "devi", "priya", "kavitha", "suresh", "ramesh", "dayang", "awang", "abang",
    "ivan", "daniel", "jason", "melissa", "michelle", "kevin", "adam", "hana",
}

_STOP_WORDS_TITLE = {
    "Kelas", "Tingkatan", "Tahun", "Sains", "Matematik", "Bahasa", "Melayu",
    "Inggeris", "Sejarah", "Geografi", "Pendidikan", "Islam", "Moral", "RPH",
    "PBD", "DSKP", "KPM", "KSSM", "KSSR", "KBAT", "EMK", "BBM", "Guru", "Besar",
    "Pengetua", "Tajuk", "Bab", "Tema", "Standard", "Kandungan", "Pembelajaran",
    "Objektif", "Kriteria", "Kejayaan", "Aktiviti", "Refleksi", "Pemulihan",
    "Pengukuhan", "Pengayaan", "Malaysia", "Sabah", "Sarawak", "Ketumpatan",
}

_MYKID_RE = re.compile(r"\b(?:\d{6}-\d{2}-\d{4}|\d{12})\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+?60|0)1[0-9](?:[-\s]?\d{3,4}){2}\b")
_CLASS_RE = re.compile(
    rf"\b(?:Kelas\s+\d+\s+[A-Z][A-Za-z0-9-]+|\d+\s+(?:{_CLASS_STREAMS}))\b",
    re.IGNORECASE,
)

# Patronymic / matronymic full names: "Ahmad Zulkifli bin Abdullah", "Kavitha a/p Subramaniam"
_PATRONYMIC_NAME_RE = re.compile(
    r"\b([A-Z][a-zA-Z']+(?:\s+[A-Z][a-zA-Z']+){0,2}\s+"
    r"(?:bin|binti|b\.|bt\.|a/l|a/p|anak)\s+"
    r"[A-Z][a-zA-Z']+(?:\s+[A-Z][a-zA-Z']+){0,2})\b"
)

# Contextual cue before a student name: "macam Ahmad Zulkifli", "murid Lim Wei Ming"
_CONTEXT_NAME_RE = re.compile(
    r"\b(?:macam|seperti|iaitu|murid|pelajar|si|nama)\s+"
    r"([A-Z][a-zA-Z']+(?:\s+[A-Z][a-zA-Z']+){1,2})\b"
)

# Standalone 2-3 word Title Case name starting with a known Malaysian first name
_TITLE_NAME_RE = re.compile(r"\b([A-Z][a-zA-Z']+(?:\s+[A-Z][a-zA-Z']+){1,2})\b")


class PDPASanitizer:
    """Local edge PDPA filter with reversible SQLite token vault."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.sqlite_db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pdpa_vault (
                    session_id TEXT NOT NULL,
                    token TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    original_value TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (session_id, token)
                )
                """
            )

    def _store_token(self, session_id: str, token: str, entity_type: str, original: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO pdpa_vault (session_id, token, entity_type, original_value)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, token, entity_type, original),
            )

    def sanitize(self, text: str, session_id: str | None = None) -> SanitizeResponse:
        sid = session_id or uuid.uuid4().hex[:12]
        candidates: list[tuple[int, int, str, str]] = []

        def add_candidate(start: int, end: int, entity_type: str, original: str) -> None:
            # Skip if overlapping with an already higher-priority candidate
            for cs, ce, _, _ in candidates:
                if not (end <= cs or start >= ce):
                    return
            candidates.append((start, end, entity_type, original))

        for m in _MYKID_RE.finditer(text):
            add_candidate(m.start(), m.end(), "MYKID", m.group(0))

        for m in _EMAIL_RE.finditer(text):
            add_candidate(m.start(), m.end(), "EMEL", m.group(0))

        for m in _PHONE_RE.finditer(text):
            add_candidate(m.start(), m.end(), "TEL", m.group(0))

        for m in _PATRONYMIC_NAME_RE.finditer(text):
            add_candidate(m.start(1), m.end(1), "MURID", m.group(1))

        for m in _CONTEXT_NAME_RE.finditer(text):
            name = m.group(1)
            first_word = name.split()[0]
            if first_word not in _STOP_WORDS_TITLE:
                add_candidate(m.start(1), m.end(1), "MURID", name)

        for m in _CLASS_RE.finditer(text):
            add_candidate(m.start(), m.end(), "KELAS", m.group(0))

        for m in _TITLE_NAME_RE.finditer(text):
            name = m.group(1)
            words = name.split()
            if words[0].lower() in _MALAYSIAN_FIRST_NAMES and not any(
                w in _STOP_WORDS_TITLE for w in words
            ):
                add_candidate(m.start(1), m.end(1), "MURID", name)

        # Sort left-to-right for deterministic replacement and token numbering
        candidates.sort(key=lambda item: item[0])

        counters: dict[str, int] = {}
        value_to_token: dict[tuple[str, str], str] = {}
        matches: list[PDPAMatch] = []
        pieces: list[str] = []
        cursor = 0

        for start, end, entity_type, original in candidates:
            key = (entity_type, original)
            if key not in value_to_token:
                counters[entity_type] = counters.get(entity_type, 0) + 1
                token = f"[{entity_type}_{counters[entity_type]:02d}]"
                value_to_token[key] = token
                self._store_token(sid, token, entity_type, original)
            else:
                token = value_to_token[key]

            pieces.append(text[cursor:start])
            pieces.append(token)
            cursor = end
            matches.append(
                PDPAMatch(
                    token=token,
                    entity_type=entity_type,
                    original=original,
                    start=start,
                    end=end,
                )
            )

        pieces.append(text[cursor:])
        sanitized_text = "".join(pieces)

        return SanitizeResponse(
            session_id=sid,
            original_text=text,
            sanitized_text=sanitized_text,
            matches=matches,
            pii_count=len(matches),
            pdpa_compliant=True,
        )

    def detokenize(self, session_id: str, text: str) -> str:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT token, original_value FROM pdpa_vault WHERE session_id = ?",
                (session_id,),
            ).fetchall()

        restored = text
        for row in rows:
            restored = restored.replace(row["token"], row["original_value"])
        return restored

    def verify_clean(self, text: str) -> bool:
        """Return True if no obvious unsanitized PII remains in outbound cloud text."""
        if _MYKID_RE.search(text) or _EMAIL_RE.search(text) or _PHONE_RE.search(text):
            return False
        if _PATRONYMIC_NAME_RE.search(text):
            return False
        return True
