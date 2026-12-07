from __future__ import annotations

import asyncio
from datetime import date
import re
import tempfile
from pathlib import Path
import httpx

from app.config import settings
from app.models import BorangRPH, IlmuRefineRequest, IlmuRefineResponse, RPHGenerateRequest
from app.services.dskp_rag import DSKPRAGStore
from app.services.exporter import export_rph_docx, export_rph_pdf
from app.services.ilmu_client import refine_with_ilmu
from app.services.local_llm import generate_rph_local
from app.services.pdpa_sanitizer import PDPASanitizer
from app.services.rph_history import RPHHistoryStore
from app.services.whisper_stt import transcribe_audio_local

HELP_TEXT = (
    "e-RPH Pintar (Hermes Telegram Bridge — Sekolah Rendah KSSR)\n\n"
    "Arahan yang tersedia:\n"
    "/rph\n"
    "  Panduan langkah demi langkah (Subjek -> Tahun -> Kelas -> SK -> Aktiviti -> Kehadiran -> Tarikh & Masa).\n"
    "/rph <subjek> | <tahun> | <kod_sk_sp> | <topik> | <tarikh> | <masa>\n"
    "  Pantas: /rph Sains | Tahun 5 | 5.1 | Elektrik\n"
    "/docx\n"
    "  Muat turun Borang RPH terkini dalam format Word (.docx).\n"
    "/pdf\n"
    "  Muat turun Borang RPH terkini dalam format PDF (.pdf — sama seperti .docx).\n"
    "/history\n"
    "  Papar 10 rekod RPH terkini (guna /load <id> untuk muat semula).\n"
    "/cancel\n"
    "  Batalkan sesi soal jawab /rph."
)


class HermesBridge:
    """Async Telegram bridge for RPH-Sovereign."""

    def __init__(self) -> None:
        self.rag = DSKPRAGStore()
        self.sanitizer = PDPASanitizer()
        self.history = RPHHistoryStore()
        self.chat_rph: dict[int, BorangRPH] = {}
        self.chat_ilmu: dict[int, IlmuRefineResponse] = {}
        self.wizard_state: dict[int, dict] = {}
        self.allowed_ids: set[int] = {
            int(uid.strip())
            for uid in settings.telegram_allowed_user_ids.split(",")
            if uid.strip().isdigit()
        }

    def is_authorized(self, user_id: int | None) -> bool:
        if not self.allowed_ids:
            return True
        return user_id in self.allowed_ids

    def _available_subjects(self) -> list[str]:
        subjects = {c.subjek for c in self.rag.list_chunks()}
        with self.rag._connect() as conn:
            for row in conn.execute("SELECT DISTINCT subjek FROM textbook_chunks").fetchall():
                if row["subjek"] and row["subjek"] != "Umum":
                    subjects.add(row["subjek"])
        return sorted(subjects)

    def _available_levels(self) -> list[str]:
        return ["Tahun 1", "Tahun 2", "Tahun 3", "Tahun 4", "Tahun 5", "Tahun 6"]

    @staticmethod
    def _pick_from_list(reply: str, options: list[str]) -> str:
        text = reply.strip()
        if text.isdigit():
            idx = int(text) - 1
            if 0 <= idx < len(options):
                return options[idx]
        for opt in options:
            if opt.lower() == text.lower():
                return opt
        return text

    async def _generate_and_reply(
        self,
        chat_id: int,
        subjek: str,
        tingkatan: str,
        sp_kod: str | None,
        topik: str,
        kelas: str = "5 Ibnu Sina",
        tarikh: str | None = None,
        masa: str | None = None,
        bil_murid: int = 30,
        kehadiran_hadir: int | None = None,
    ) -> str:
        req = RPHGenerateRequest(
            subjek=subjek,
            tingkatan_tahun=tingkatan,
            kelas=kelas,
            tarikh=tarikh or date.today().isoformat(),
            masa=masa or "08:00 - 09:00",
            bil_murid=bil_murid,
            kehadiran_hadir=kehadiran_hadir,
            sp_kod=sp_kod or None,
            topik_fokus=topik,
            mode="offline",
        )
        chunks = self.rag.search(
            query=f"{subjek} {tingkatan} {topik} {sp_kod or ''}",
            subjek=subjek,
            tingkatan_tahun=tingkatan,
            sp_kod=sp_kod or None,
            top_k=3,
        )
        if not chunks:
            return "Tiada padanan DSKP ditemui dalam indeks tempatan."
        chunks[0] = self.rag.expand_sk_to_all_sps(chunks[0], sp_kod)
        textbook_chunks = self.rag.search_textbook(
            query=f"{subjek} {tingkatan} {topik} {sp_kod or ''}",
            subjek=subjek,
            tingkatan_tahun=tingkatan,
            top_k=2,
        )
        rph = await generate_rph_local(req, chunks, textbook_chunks=textbook_chunks)
        self.chat_rph[chat_id] = rph
        self.history.save(rph)

        hadir_str = (
            f"{rph.kehadiran_hadir} / {rph.bil_murid}"
            if rph.kehadiran_hadir is not None
            else f"____ / {rph.bil_murid}"
        )
        return (
            f"Borang RPH Dijana (ID: {rph.id})\n"
            f"Subjek: {rph.subjek} ({rph.tingkatan_tahun} — Kelas {rph.kelas})\n"
            f"Hari / Tarikh / Masa: {rph.hari}, {rph.tarikh} | {rph.masa}\n"
            f"Kehadiran: {hadir_str}\n"
            f"SK {rph.sk_kod}: {rph.sk_teks}\n"
            f"SP {rph.sp_kod}: {rph.sp_teks}\n"
            f"Fokus / Aktiviti: {topik}\n\n"
            f"Objektif:\n- " + "\n- ".join(rph.objektif_pembelajaran) + "\n\n"
            f"Taip /docx untuk Word atau /pdf untuk PDF."
        )

    async def handle_text(self, chat_id: int, text: str) -> tuple[str, bytes | None, str | None]:
        """Return (reply_text, optional_file_bytes, optional_filename)."""
        cleaned = text.strip()
        if cleaned.startswith("/cancel"):
            self.wizard_state.pop(chat_id, None)
            return "Sesi /rph dibatalkan.", None, None

        if cleaned.startswith("/start") or cleaned.startswith("/help"):
            self.wizard_state.pop(chat_id, None)
            return HELP_TEXT, None, None

        if cleaned.startswith("/rph"):
            raw_args = cleaned[4:].strip()
            if not raw_args:
                subjects = self._available_subjects()
                self.wizard_state[chat_id] = {"step": "subject", "subjects": subjects}
                listing = "\n".join(f"{i}. {s}" for i, s in enumerate(subjects, start=1))
                return (
                    "Langkah 1/7 — Pilih Subjek (balas nombor atau nama subjek):\n"
                    f"{listing}\n\n(Taip /cancel untuk batal)",
                    None,
                    None,
                )

            parts = [p.strip() for p in raw_args.split("|")]
            subjek = parts[0] if len(parts) > 0 and parts[0] else "Sains"
            tingkatan = parts[1] if len(parts) > 1 and parts[1] else "Tahun 5"
            sp_kod = parts[2] if len(parts) > 2 and parts[2] else "5.1.1"
            topik = parts[3] if len(parts) > 3 and parts[3] else "Elektrik"
            tarikh = parts[4] if len(parts) > 4 and parts[4] else None
            masa = parts[5] if len(parts) > 5 and parts[5] else None
            summary = await self._generate_and_reply(
                chat_id, subjek, tingkatan, sp_kod, topik, tarikh=tarikh, masa=masa
            )
            return summary, None, None

        if cleaned.startswith("/pdpa"):
            body = cleaned[5:].strip()
            if not body:
                return "Sila sertakan teks refleksi selepas /pdpa.", None, None
            res = self.sanitizer.sanitize(body)
            tokens = ", ".join(f"{m.token} ({m.entity_type})" for m in res.matches) or "Tiada PII dikesan"
            return (
                f"Muatan Selamat PDPA:\n{res.sanitized_text}\n\n"
                f"Token ({res.pii_count}): {tokens}",
                None,
                None,
            )

        if cleaned.startswith("/ilmu"):
            body = cleaned[5:].strip()
            if not body:
                return "Sila sertakan teks refleksi selepas /ilmu.", None, None
            sanitized = self.sanitizer.sanitize(body)
            last_rph = self.chat_rph.get(chat_id)
            req = IlmuRefineRequest(
                sanitized_reflection=sanitized.sanitized_text,
                subjek=last_rph.subjek if last_rph else "Sains",
                tingkatan_tahun=last_rph.tingkatan_tahun if last_rph else "Tahun 5",
                tajuk=last_rph.tajuk if last_rph else "Elektrik",
                sk_kod=last_rph.sk_kod if last_rph else "5.1",
                sp_kod=last_rph.sp_kod if last_rph else "5.1.1",
                session_id=sanitized.session_id,
                allow_cloud=True,
            )
            ilmu_res = await refine_with_ilmu(req, self.sanitizer)
            self.chat_ilmu[chat_id] = ilmu_res
            q_lines = "\n".join(f"{q.no}. {q.soalan}" for q in ilmu_res.latihan_pemulihan)
            return (
                f"Output ILMU Sovereign ({ilmu_res.engine})\n"
                f"Muatan Dihantar (PDPA Clean): {ilmu_res.sanitized_input_sent}\n\n"
                f"Refleksi Rasmi Guru Besar:\n{ilmu_res.refleksi_rasmi_guru_besar}\n\n"
                f"Latihan Pemulihan:\n{q_lines}",
                None,
                None,
            )

        if cleaned.startswith("/docx"):
            rph = self.chat_rph.get(chat_id)
            if not rph:
                return "Belum ada RPH dijana. Gunakan /rph atau /history dahulu.", None, None
            docx_bytes = export_rph_docx(rph, self.chat_ilmu.get(chat_id))
            filename = f"RPH_{rph.subjek}_{rph.sp_kod}.docx".replace(" ", "_")
            return "Berikut ialah Borang RPH (.docx) anda:", docx_bytes, filename

        if cleaned.startswith("/pdf"):
            rph = self.chat_rph.get(chat_id)
            if not rph:
                return "Belum ada RPH dijana. Gunakan /rph atau /history dahulu.", None, None
            pdf_bytes = export_rph_pdf(rph, self.chat_ilmu.get(chat_id))
            filename = f"RPH_{rph.subjek}_{rph.sp_kod}.pdf".replace(" ", "_")
            return "Berikut ialah Borang RPH (.pdf) anda:", pdf_bytes, filename

        if cleaned.startswith("/history"):
            items = self.history.list_recent(limit=10)
            if not items:
                return "Tiada sejarah RPH tersimpan lagi.", None, None
            lines = [
                f"- {it['id']} | {it['tarikh']} | {it['subjek']} ({it['tingkatan_tahun']}) — {it['sp_kod']} {it['tajuk']}"
                for it in items
            ]
            return (
                "Sejarah RPH Terkini:\n" + "\n".join(lines) + "\n\nTaip /load <id> untuk muat semula.",
                None,
                None,
            )

        if cleaned.startswith("/load"):
            rph_id = cleaned[5:].strip()
            if not rph_id:
                return "Sila sertakan ID RPH. Contoh: /load rph-12345678", None, None
            rec = self.history.get(rph_id)
            if not rec:
                return f"Rekod RPH '{rph_id}' tidak ditemui.", None, None
            self.chat_rph[chat_id] = rec
            return (
                f"Rekod dimuat semula: {rec.subjek} ({rec.tingkatan_tahun} — {rec.kelas})\n"
                f"SK {rec.sk_kod} | SP {rec.sp_kod} ({rec.tarikh}, {rec.masa})\n"
                "Taip /docx atau /pdf untuk muat turun.",
                None,
                None,
            )

        # Handle active 4-step /rph wizard replies
        if chat_id in self.wizard_state and not cleaned.startswith("/"):
            st = self.wizard_state[chat_id]
            step = st["step"]

            if step == "subject":
                st["subjek"] = self._pick_from_list(cleaned, st["subjects"])
                levels = self._available_levels()
                st["levels"] = levels
                st["step"] = "level"
                listing = "\n".join(f"{i}. {lv}" for i, lv in enumerate(levels, start=1))
                return (
                    f"Subjek dipilih: {st['subjek']}\n\n"
                    f"Langkah 2/7 — Pilih Tahun (contoh: Tahun 1 atau nombor):\n{listing}",
                    None,
                    None,
                )

            if step == "level":
                st["tingkatan"] = self._pick_from_list(cleaned, st["levels"])
                st["step"] = "kelas"
                m_yr = re.search(r"\d+", st["tingkatan"])
                yr_num = m_yr.group(0) if m_yr else "5"
                return (
                    f"Tahun dipilih: {st['tingkatan']}\n\n"
                    f"Langkah 3/7 — Masukkan nama kelas (contoh: {yr_num} Ibnu Sina):",
                    None,
                    None,
                )

            if step == "kelas":
                st["kelas"] = cleaned
                raw_chunks = self.rag.list_chunks(
                    subjek=st["subjek"], tingkatan_tahun=st["tingkatan"]
                )
                # Deduplicate by Standard Kandungan (sk_kod) so teachers pick e.g. 2.4 instead of 2.4.1
                sk_list: list[tuple[str, str]] = []
                seen_sk: set[str] = set()
                for c in raw_chunks:
                    if c.sk_kod in seen_sk:
                        continue
                    seen_sk.add(c.sk_kod)
                    label = c.sk_teks
                    if label.startswith("Standard Kandungan "):
                        label = c.sp_teks[:65] + ("..." if len(c.sp_teks) > 65 else "")
                    sk_list.append((c.sk_kod, label))

                st["sk_options"] = sk_list
                st["step"] = "chapter"
                if sk_list:
                    listing = "\n".join(
                        f"{i}. {kod} — {label}" for i, (kod, label) in enumerate(sk_list, start=1)
                    )
                else:
                    listing = "(Tiada senarai SK — taip Standard Kandungan, contoh: 2.4 Bahagi dalam lingkungan 1000)"
                return (
                    f"Kelas dipilih: {st['kelas']}\n\n"
                    f"Langkah 4/7 — Pilih Standard Kandungan (contoh: 2.4 atau nombor):\n{listing}",
                    None,
                    None,
                )

            if step == "chapter":
                sk_options = st.get("sk_options", [])
                chosen_sk = cleaned
                if cleaned.isdigit():
                    idx = int(cleaned) - 1
                    if 0 <= idx < len(sk_options):
                        chosen_sk = sk_options[idx][0]
                else:
                    m_code = re.search(r"\b(\d+\.\d+(?:\.\d+)?)\b", cleaned)
                    if m_code:
                        chosen_sk = m_code.group(1)
                st["sp_kod"] = chosen_sk
                st["step"] = "activity"
                return (
                    f"Standard Kandungan dipilih: {chosen_sk}\n\n"
                    "Langkah 5/7 — Apakah aktiviti / fokus murid yang diinginkan? "
                    "(contoh: kata seru, litar selari, kuiz kumpulan)",
                    None,
                    None,
                )

            if step == "activity":
                st["topik"] = cleaned
                st["step"] = "attendance"
                return (
                    f"Aktiviti / fokus dipilih: {cleaned}\n\n"
                    "Langkah 6/7 — Masukkan Kehadiran / Bilangan Murid (contoh: 28/30 atau 30), "
                    "atau taip 'skip' untuk ____ / 30:",
                    None,
                    None,
                )

            if step == "attendance":
                bil_murid = 30
                kehadiran_hadir: int | None = None
                if cleaned.lower() != "skip":
                    m_pair = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", cleaned)
                    if m_pair:
                        kehadiran_hadir = max(0, min(60, int(m_pair.group(1))))
                        bil_murid = max(1, min(60, int(m_pair.group(2))))
                    elif cleaned.isdigit():
                        bil_murid = max(1, min(60, int(cleaned)))
                st["bil_murid"] = bil_murid
                st["kehadiran_hadir"] = kehadiran_hadir
                st["step"] = "datetime"
                return (
                    "Langkah 7/7 — Masukkan Tarikh & Masa (contoh: 2026-12-08 | 09:00 - 10:00), "
                    "atau taip 'skip' untuk hari ini (08:00 - 09:00):",
                    None,
                    None,
                )

            if step == "datetime":
                self.wizard_state.pop(chat_id, None)
                tarikh, masa = None, None
                if cleaned.lower() != "skip":
                    dt_parts = [p.strip() for p in cleaned.split("|")]
                    if len(dt_parts) > 0 and dt_parts[0]:
                        tarikh = dt_parts[0]
                    if len(dt_parts) > 1 and dt_parts[1]:
                        masa = dt_parts[1]
                summary = await self._generate_and_reply(
                    chat_id,
                    st["subjek"],
                    st["tingkatan"],
                    st["sp_kod"],
                    st.get("topik", "Umum"),
                    kelas=st.get("kelas", "5 Ibnu Sina"),
                    tarikh=tarikh,
                    masa=masa,
                    bil_murid=st.get("bil_murid", 30),
                    kehadiran_hadir=st.get("kehadiran_hadir"),
                )
                return summary, None, None

        return "Arahan tidak dikenali. Taip /help untuk senarai arahan.", None, None

    async def handle_voice_bytes(self, audio_bytes: bytes, suffix: str = ".ogg") -> str:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = Path(tmp.name)
        try:
            transcript, engine, _ = transcribe_audio_local(tmp_path)
            sanitized = self.sanitizer.sanitize(transcript)
            return (
                f"Transkrip ({engine}):\n{transcript}\n\n"
                f"Muatan Selamat PDPA:\n{sanitized.sanitized_text}"
            )
        finally:
            tmp_path.unlink(missing_ok=True)


async def run_polling() -> None:
    token = settings.telegram_bot_token.strip()
    if not token:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN belum ditetapkan dalam .env. Dapatkan token daripada @BotFather di Telegram."
        )

    base = f"https://api.telegram.org/bot{token}"
    file_base = f"https://api.telegram.org/file/bot{token}"
    bridge = HermesBridge()
    offset = 0
    print("Hermes Telegram Bridge aktif. Menunggu mesej...")

    async with httpx.AsyncClient(timeout=35.0) as client:
        while True:
            try:
                resp = await client.get(f"{base}/getUpdates", params={"offset": offset, "timeout": 25})
                if resp.status_code != 200:
                    await asyncio.sleep(3)
                    continue
                for update in resp.json().get("result", []):
                    offset = update["update_id"] + 1
                    msg = update.get("message") or {}
                    chat_id = msg.get("chat", {}).get("id")
                    user_id = msg.get("from", {}).get("id")
                    if not chat_id:
                        continue
                    if not bridge.is_authorized(user_id):
                        await client.post(
                            f"{base}/sendMessage",
                            json={"chat_id": chat_id, "text": "Akses ditolak: ID pengguna tidak dibenarkan."},
                        )
                        continue

                    if "voice" in msg or "audio" in msg:
                        file_id = (msg.get("voice") or msg.get("audio"))["file_id"]
                        f_info = await client.get(f"{base}/getFile", params={"file_id": file_id})
                        file_path = f_info.json()["result"]["file_path"]
                        audio_resp = await client.get(f"{file_base}/{file_path}")
                        reply = await bridge.handle_voice_bytes(audio_resp.content, suffix=Path(file_path).suffix or ".ogg")
                        await client.post(f"{base}/sendMessage", json={"chat_id": chat_id, "text": reply})
                    elif "text" in msg:
                        reply, doc_bytes, doc_name = await bridge.handle_text(chat_id, msg["text"])
                        await client.post(f"{base}/sendMessage", json={"chat_id": chat_id, "text": reply})
                        if doc_bytes and doc_name:
                            await client.post(
                                f"{base}/sendDocument",
                                data={"chat_id": chat_id},
                                files={"document": (doc_name, doc_bytes)},
                            )
            except Exception as exc:
                print(f"Ralat polling Telegram: {exc}")
                await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(run_polling())
