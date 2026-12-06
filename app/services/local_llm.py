from __future__ import annotations

import json
import uuid
import httpx

from app.config import settings
from app.models import (
    AktivitiPdP,
    BorangRPH,
    DSKPChunk,
    PBDRecord,
    RPHGenerateRequest,
)


async def check_ollama_status() -> dict:
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(f"{settings.ollama_base_url}/api/tags")
            if resp.status_code == 200:
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                return {"online": True, "models": models, "target_model": settings.ollama_model}
    except Exception:
        pass
    return {"online": False, "models": [], "target_model": settings.ollama_model}


def _build_dskp_fallback_rph(
    req: RPHGenerateRequest,
    chunk: DSKPChunk,
    engine_label: str,
    textbook_chunks: list[dict] | None = None,
) -> BorangRPH:
    emk = chunk.emk_cadangan or ["Sains dan Teknologi", "Nilai Murni"]
    kbat_item = chunk.kbat_cadangan or (
        f"Menganalisis aplikasi konsep {chunk.tajuk} dalam kehidupan harian murid."
    )
    tb_refs = [
        f"Buku Teks {req.subjek} {req.tingkatan_tahun} ms {tb['page_num']}"
        for tb in (textbook_chunks or [])
    ]
    perkembangan = [
        f"Aktiviti Kumpulan (25 minit): Murid dibahagikan kepada kumpulan kecil untuk meneroka {chunk.tajuk} berpandukan lembaran kerja DSKP ({chunk.sp_kod}).",
        "Pembentangan & Gallery Walk (15 minit): Setiap kumpulan membentangkan hasil dapatan serta menjawab soalan KBAT rakan sebaya.",
        "Bimbingan Berfokus: Guru membimbing murid yang memerlukan sokongan tambahan (Pemulihan) secara terus.",
    ]
    if textbook_chunks:
        top_tb = textbook_chunks[0]
        excerpt = top_tb["content"][:180].rstrip()
        perkembangan.insert(
            0,
            f"Rujukan Buku Teks {req.subjek} {req.tingkatan_tahun} ms {top_tb['page_num']}: \"{excerpt}...\"",
        )

    bbm = [
        "Buku Teks KPM" + (f" ({', '.join(tb_refs)})" if tb_refs else ""),
        f"Bahan maujud / alat radas {chunk.tajuk}",
        "Lembaran Kerja DSKP & Kad Imbasan",
        "Papan Putih & Pen Marker",
    ]
    sources = [f"{chunk.kurikulum} {chunk.subjek} {chunk.tingkatan_tahun} — SP {chunk.sp_kod}"] + tb_refs

    return BorangRPH(
        id=f"rph-{uuid.uuid4().hex[:8]}",
        mode_dijana=req.mode,
        engine=engine_label,
        subjek=req.subjek,
        tingkatan_tahun=req.tingkatan_tahun,
        kelas=req.kelas,
        tarikh=req.tarikh,
        masa=req.masa,
        bil_murid=req.bil_murid,
        tema=chunk.tema,
        tajuk=chunk.tajuk,
        sk_kod=chunk.sk_kod,
        sk_teks=chunk.sk_teks,
        sp_kod=chunk.sp_kod,
        sp_teks=chunk.sp_teks,
        objektif_pembelajaran=[
            f"Pada akhir PdP, murid dapat menguasai Standard Pembelajaran {chunk.sp_kod}: {chunk.sp_teks}",
            f"Murid dapat menyelesaikan sekurang-kurangnya 2 situasi aplikasi berkaitan {chunk.tajuk} dengan tepat.",
        ],
        kriteria_kejayaan=[
            f"Murid dapat menyatakan konsep asas {chunk.tajuk} secara lisan atau bertulis.",
            f"Murid dapat menjalankan aktiviti inkuiri/latihan berkaitan {chunk.tajuk} dan membentangkan dapatan kumpulan.",
        ],
        aktiviti_pdp=AktivitiPdP(
            permulaan=[
                f"Set Induksi (5 minit): Guru menunjukkan fenomena/bahan maujud harian berkaitan {chunk.tajuk} dan bersoal jawab dengan murid.",
                "Guru mengaitkan jawapan murid dengan objektif pembelajaran hari ini.",
            ],
            perkembangan=perkembangan,
            penutup=[
                f"Rumusan & Penilaian (15 minit): Murid merumuskan isi pelajaran {chunk.tajuk} bersama guru dan melengkapkan kuiz pentaksiran ringkas (PBD).",
            ],
        ),
        bbm=bbm,
        emk=emk,
        kbat=[kbat_item, "Menilai dan membuat inferens berdasarkan pemerhatian."],
        nilai_murni=["Bekerjasama", "Berani mencuba", "Sistematik dan jujur dalam merekod data"],
        pentaksiran_pbd=PBDRecord(
            tp1_tp2=max(1, round(req.bil_murid * 0.15)),
            tp3_tp4=max(1, round(req.bil_murid * 0.60)),
            tp5_tp6=max(1, req.bil_murid - round(req.bil_murid * 0.15) - round(req.bil_murid * 0.60)),
            catatan=f"Pentaksiran bilik darjah berasaskan pemerhatian dan hasil kerja {chunk.sp_kod}.",
        ),
        refleksi=(
            f"PdP {req.subjek} ({req.kelas}) berjalan lancar. Majoriti murid mencapai objektif {chunk.sp_kod}; "
            "murid yang belum menguasai akan diberi bimbingan pemulihan pada sesi seterusnya."
        ),
        dskp_sources=sources,
    )


async def generate_rph_local(
    req: RPHGenerateRequest,
    chunks: list[DSKPChunk],
    textbook_chunks: list[dict] | None = None,
) -> BorangRPH:
    """Generate a structured Borang RPH using local Ollama (qwen2.5:3b / phi4-mini) with DSKP + Textbook RAG."""
    primary = chunks[0]
    ollama_info = await check_ollama_status()
    if not ollama_info["online"]:
        return _build_dskp_fallback_rph(
            req, primary, "local-dskp-engine (ollama-offline)", textbook_chunks=textbook_chunks
        )

    system_prompt = (
        "Anda ialah pembantu guru Malaysia pakar KPM KSSR/KSSM. "
        "Jana Borang RPH dalam Bahasa Melayu rasmi dan format JSON sah sahaja. "
        "Gunakan kod SK dan SP DSKP yang diberikan tanpa mengubah kod tersebut."
    )
    user_prompt = json.dumps(
        {
            "subjek": req.subjek,
            "tingkatan_tahun": req.tingkatan_tahun,
            "kelas": req.kelas,
            "tarikh": req.tarikh,
            "masa": req.masa,
            "bil_murid": req.bil_murid,
            "dskp_grounding": {
                "tema": primary.tema,
                "tajuk": primary.tajuk,
                "sk_kod": primary.sk_kod,
                "sk_teks": primary.sk_teks,
                "sp_kod": primary.sp_kod,
                "sp_teks": primary.sp_teks,
                "kbat_cadangan": primary.kbat_cadangan,
                "emk_cadangan": primary.emk_cadangan,
            },
            "textbook_excerpts": textbook_chunks or [],
            "catatan_tambahan": req.catatan_tambahan,
            "required_json_keys": [
                "objektif_pembelajaran (list[str])",
                "kriteria_kejayaan (list[str])",
                "aktiviti_pdp ({permulaan: list[str], perkembangan: list[str], penutup: list[str]})",
                "bbm (list[str])",
                "emk (list[str])",
                "kbat (list[str])",
                "nilai_murni (list[str])",
                "refleksi (str)",
            ],
        },
        ensure_ascii=False,
    )

    try:
        async with httpx.AsyncClient(timeout=settings.ollama_timeout_seconds) as client:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/chat",
                json={
                    "model": settings.ollama_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "format": "json",
                    "stream": False,
                    "options": {"temperature": 0.2},
                },
            )
            if resp.status_code == 200:
                raw_content = resp.json().get("message", {}).get("content", "{}")
                parsed = json.loads(raw_content)
                base = _build_dskp_fallback_rph(
                    req, primary, f"ollama:{settings.ollama_model}", textbook_chunks=textbook_chunks
                )
                if isinstance(parsed.get("objektif_pembelajaran"), list) and parsed["objektif_pembelajaran"]:
                    base.objektif_pembelajaran = [str(x) for x in parsed["objektif_pembelajaran"]]
                if isinstance(parsed.get("kriteria_kejayaan"), list) and parsed["kriteria_kejayaan"]:
                    base.kriteria_kejayaan = [str(x) for x in parsed["kriteria_kejayaan"]]
                if isinstance(parsed.get("aktiviti_pdp"), dict):
                    akt = parsed["aktiviti_pdp"]
                    base.aktiviti_pdp = AktivitiPdP(
                        permulaan=[str(x) for x in akt.get("permulaan", base.aktiviti_pdp.permulaan)],
                        perkembangan=[str(x) for x in akt.get("perkembangan", base.aktiviti_pdp.perkembangan)],
                        penutup=[str(x) for x in akt.get("penutup", base.aktiviti_pdp.penutup)],
                    )
                for list_field in ("bbm", "emk", "kbat", "nilai_murni"):
                    if isinstance(parsed.get(list_field), list) and parsed[list_field]:
                        setattr(base, list_field, [str(x) for x in parsed[list_field]])
                if isinstance(parsed.get("refleksi"), str) and parsed["refleksi"].strip():
                    base.refleksi = parsed["refleksi"].strip()
                return base
    except Exception:
        pass

    return _build_dskp_fallback_rph(
        req, primary, "local-dskp-engine (ollama-fallback)", textbook_chunks=textbook_chunks
    )
