from __future__ import annotations

from datetime import date, datetime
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


_DAYS_BM = ["Isnin", "Selasa", "Rabu", "Khamis", "Jumaat", "Sabtu", "Ahad"]
_DAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_DAYS_JAWI = ["اثنين", "ثلاث", "رابو", "خميس", "جمعة", "سبتو", "احد"]
_TAHUN_JAWI_MAP = {
    "Tahun 1": "تاهون ١",
    "Tahun 2": "تاهون ٢",
    "Tahun 3": "تاهون ٣",
    "Tahun 4": "تاهون ٤",
    "Tahun 5": "تاهون ٥",
    "Tahun 6": "تاهون ٦",
}


def _is_english_subject(subjek: str) -> bool:
    return subjek.strip().lower() in ("bahasa inggeris", "english")


def _is_jawi_subject(subjek: str) -> bool:
    return subjek.strip().lower() == "pendidikan islam"


def _resolve_day(tarikh: str, explicit_hari: str | None, english: bool, jawi: bool = False) -> str:
    if explicit_hari and explicit_hari.strip():
        return explicit_hari.strip()
    days = _DAYS_JAWI if jawi else (_DAYS_EN if english else _DAYS_BM)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(tarikh.strip(), fmt)
            return days[dt.weekday()]
        except ValueError:
            continue
    idx = date.today().weekday()
    return days[idx]


def _build_dskp_fallback_rph(
    req: RPHGenerateRequest,
    chunk: DSKPChunk,
    engine_label: str,
    textbook_chunks: list[dict] | None = None,
) -> BorangRPH:
    is_en = _is_english_subject(req.subjek)
    is_jawi = _is_jawi_subject(req.subjek)
    hari = _resolve_day(req.tarikh, req.hari, is_en, jawi=is_jawi)

    if is_jawi:
        tahun_jawi = _TAHUN_JAWI_MAP.get(req.tingkatan_tahun, req.tingkatan_tahun)
        emk = ["نيلاي مورني", "بهاس", "كرياتيۏيتي دان اينوۏاسي"]
        kbat_item = chunk.kbat_cadangan or (
            f"مڠحياتي دان مڠڤليكاسيكن {chunk.tajuk} دالم كهيدوڤن هارين سچارا برادب دان استقامة."
        )
        tb_refs = [
            f"بوكو تيكس ڤنديديقن إسلام {tahun_jawi} موك سورت {tb['page_num']}"
            for tb in (textbook_chunks or [])
        ]
        fokus_jawi = (
            f" ({req.topik_fokus.strip()})"
            if req.topik_fokus and any("\u0600" <= ch <= "\u06ff" for ch in req.topik_fokus)
            else ""
        )
        perkembangan = [
            f"اكتيۏيتي كومڤولن (٢٥ مينيت): موريد دالم كومڤولن كچيل منروكا دان ملقساناكن لاتيهن {chunk.tajuk}{fokus_jawi} برڤندوكن ستندرد ({chunk.sp_kod}).",
            "ڤمبنتڠن دان لاتيه توبي (١٥ مينيت): ستياڤ كومڤولن ممڤردڠركن اتاو ممبنتڠكن حاصيل كرجا سرتا منجواب سوءالن راكن سباي.",
            "بيمبيڠن برفوكوس: ڬورو ممبيمبيڠ موريد يڠ ممرلوكن سوكوڠن تمبهن سچارا برادب دان برتروسن.",
        ]
        if textbook_chunks:
            top_tb = textbook_chunks[0]
            perkembangan.insert(
                0,
                f"روجوقن بوكو تيكس ڤنديديقن إسلام {tahun_jawi} موك سورت {top_tb['page_num']}",
            )
        bbm = [
            "بوكو تيكس KPM" + (f" ({'، '.join(tb_refs)})" if tb_refs else ""),
            "كد ايمبسن، مصحف دان باهن موجود",
            "لمبرن كرجا DSKP",
            "ڤاڤن ڤوتيه دان ڤين ماركر",
        ]
        sources = [f"KSSR ڤنديديقن إسلام {tahun_jawi} — SP {chunk.sp_kod}"] + tb_refs
        sp_summary_jawi = (
            f"ستندرد كاندوڠن {chunk.sk_kod} ({chunk.tajuk}) مرڠكومي ستندرد ڤمبلاجرن {chunk.sp_kod}"
            if chunk.sp_teks.startswith(("موريد بوليه:", "Murid boleh:", "Pupils can:"))
            else f"ستندرد ڤمبلاجرن {chunk.sp_kod}: {chunk.sp_teks}"
        )
        return BorangRPH(
            id=f"rph-{uuid.uuid4().hex[:8]}",
            mode_dijana=req.mode,
            engine=engine_label,
            subjek=req.subjek,
            tingkatan_tahun=req.tingkatan_tahun,
            kelas=req.kelas,
            hari=hari,
            tarikh=req.tarikh,
            masa=req.masa,
            bil_murid=req.bil_murid,
            kehadiran_hadir=req.kehadiran_hadir,
            tema=chunk.tema,
            tajuk=chunk.tajuk,
            sk_kod=chunk.sk_kod,
            sk_teks=chunk.sk_teks,
            sp_kod=chunk.sp_kod,
            sp_teks=chunk.sp_teks,
            objektif_pembelajaran=[
                f"مڠواساءي {sp_summary_jawi}",
                f"مڽلسايكن سكورڠ-كورڠڽ ٢ اكتيۏيتي لاتيهن بركاءيتن تاجوق ({chunk.sk_kod}) دڠن بتول دان برادب.",
            ],
            kriteria_kejayaan=[
                f"مڽبوت، ممباچ اتاو منجلسكن ايسي ڤلاجرن ({chunk.sk_kod}) دڠن بتول.",
                "منجالنكن اكتيۏيتي بركومڤولن دان ممبنتڠكن حاصيل دڤتن سچارا برادب.",
            ],
            aktiviti_pdp=AktivitiPdP(
                permulaan=[
                    f"سيت ايندوكسي (٥ مينيت): ڬورو منونجوقكن باهن راڠسڠن بركاءيتن {chunk.tajuk} دان برسوآل جواب دڠن موريد.",
                    "ڬورو مڠاءيتكن جواڤن موريد دڠن اوبجيكتيف ڤمبلاجرن هاري اين.",
                ],
                perkembangan=perkembangan,
                penutup=[
                    f"روموسن دان ڤنيلاين (١٥ مينيت): موريد مروموسكن ايسي ڤلاجرن {chunk.tajuk} برساما-سام ڬورو دان ملڠكڤكن ڤنتكسيرن بيليق درجه (PBD).",
                ],
            ),
            bbm=bbm,
            emk=emk,
            kbat=[kbat_item, "منيلاي دان مڠمبيل اعتبار دالم كهيدوڤن هارين."],
            nilai_murni=["طاعة، برادب، بكرجاسام دان استقامة"],
            mod_pembelajaran=["ڤربينچڠن", "KBAT"],
            pak21_6k=["كومونيكاسي", "كاركتر"],
            strategi_pak21=["ڤمبلاجرن برڤوستكن موريد، تلقي مشافهة / Think-Pair-Share"],
            penilaian_jenis=["PBD"],
            pentaksiran_pbd=PBDRecord(
                tp1_tp2=max(1, round(req.bil_murid * 0.15)),
                tp3_tp4=max(1, round(req.bil_murid * 0.60)),
                tp5_tp6=max(1, req.bil_murid - round(req.bil_murid * 0.15) - round(req.bil_murid * 0.60)),
                catatan=f"ڤنتكسيرن بيليق درجه براساسكن ڤمرهاتين دان حاصيل كرجا موريد ({chunk.sp_kod}).",
            ),
            refleksi="",
            dskp_sources=sources,
        )

    if is_en:
        emk = ["Language", "Creativity and Innovation", "Moral Values"]
        kbat_item = chunk.kbat_cadangan or (
            f"Analyse and apply {chunk.tajuk} in real-life communication contexts."
        )
        tb_refs = [
            f"Textbook {req.subjek} {req.tingkatan_tahun} p. {tb['page_num']}"
            for tb in (textbook_chunks or [])
        ]
        perkembangan = [
            f"Group Activity (25 mins): Pupils work in small groups to explore {chunk.tajuk} based on DSKP ({chunk.sp_kod}).",
            "Presentation & Gallery Walk (15 mins): Groups present their work and respond to peer HOTS questions.",
            "Guided Support: Teacher provides targeted scaffolding for pupils needing remedial help.",
        ]
        if textbook_chunks:
            top_tb = textbook_chunks[0]
            perkembangan.insert(
                0,
                f"Textbook Reference: {req.subjek} {req.tingkatan_tahun} p. {top_tb['page_num']}",
            )
        bbm = [
            "KPM Textbook" + (f" ({', '.join(tb_refs)})" if tb_refs else ""),
            f"Flashcards & realia for {chunk.tajuk}",
            "DSKP Worksheets & Task Cards",
            "Whiteboard & Markers",
        ]
        sources = [f"{chunk.kurikulum} {req.subjek} {req.tingkatan_tahun} — SP {chunk.sp_kod}"] + tb_refs
        sp_summary_en = (
            f"Content Standard {chunk.sk_kod} ({chunk.tajuk}) covering Learning Standards {chunk.sp_kod}"
            if chunk.sp_teks.startswith(("Pupils can:", "Murid boleh:"))
            else f"Learning Standard {chunk.sp_kod}: {chunk.sp_teks}"
        )
        return BorangRPH(
            id=f"rph-{uuid.uuid4().hex[:8]}",
            mode_dijana=req.mode,
            engine=engine_label,
            subjek=req.subjek,
            tingkatan_tahun=req.tingkatan_tahun,
            kelas=req.kelas,
            hari=hari,
            tarikh=req.tarikh,
            masa=req.masa,
            bil_murid=req.bil_murid,
            kehadiran_hadir=req.kehadiran_hadir,
            tema=chunk.tema,
            tajuk=chunk.tajuk,
            sk_kod=chunk.sk_kod,
            sk_teks=chunk.sk_teks,
            sp_kod=chunk.sp_kod,
            sp_teks=chunk.sp_teks,
            objektif_pembelajaran=[
                f"By the end of the lesson, pupils will be able to achieve {sp_summary_en}.",
                f"Pupils can complete at least 2 guided tasks related to {chunk.tajuk} accurately.",
            ],
            kriteria_kejayaan=[
                f"Pupils can identify and use key vocabulary/concepts in {chunk.tajuk} orally or in writing.",
                f"Pupils can collaborate in pairs/groups and present their findings on {chunk.tajuk}.",
            ],
            aktiviti_pdp=AktivitiPdP(
                permulaan=[
                    f"Set Induction (5 mins): Teacher introduces a real-world prompt/picture related to {chunk.tajuk} and elicits responses.",
                    "Teacher links pupils' ideas to today's Learning Objectives.",
                ],
                perkembangan=perkembangan,
                penutup=[
                    f"Closure & Assessment (15 mins): Pupils summarise key points of {chunk.tajuk} and complete a quick formative check (PBD).",
                ],
            ),
            bbm=bbm,
            emk=emk,
            kbat=[kbat_item, "Evaluate and justify ideas based on evidence."],
            nilai_murni=["Cooperation", "Confidence", "Respect"],
            mod_pembelajaran=["Discussion", "HOTS"],
            pak21_6k=["Communication", "Character"],
            strategi_pak21=["Pupil-centred learning", "Think-Pair-Share"],
            penilaian_jenis=["PBD (Observation)"],
            pentaksiran_pbd=PBDRecord(
                tp1_tp2=max(1, round(req.bil_murid * 0.15)),
                tp3_tp4=max(1, round(req.bil_murid * 0.60)),
                tp5_tp6=max(1, req.bil_murid - round(req.bil_murid * 0.15) - round(req.bil_murid * 0.60)),
                catatan=f"Classroom assessment (PBD) based on observation and task completion for {chunk.sp_kod}.",
            ),
            refleksi="",
            dskp_sources=sources,
        )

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
        perkembangan.insert(
            0,
            f"Rujukan Buku Teks {req.subjek} {req.tingkatan_tahun} ms {top_tb['page_num']}",
        )

    bbm = [
        "Buku Teks KPM" + (f" ({', '.join(tb_refs)})" if tb_refs else ""),
        f"Bahan maujud / alat radas {chunk.tajuk}",
        "Lembaran Kerja DSKP & Kad Imbasan",
        "Papan Putih & Pen Marker",
    ]
    sources = [f"{chunk.kurikulum} {chunk.subjek} {chunk.tingkatan_tahun} — SP {chunk.sp_kod}"] + tb_refs

    sp_summary_bm = (
        f"Standard Kandungan {chunk.sk_kod} ({chunk.tajuk}) merangkumi Standard Pembelajaran {chunk.sp_kod}"
        if chunk.sp_teks.startswith(("Murid boleh:", "Pupils can:"))
        else f"Standard Pembelajaran {chunk.sp_kod}: {chunk.sp_teks}"
    )

    return BorangRPH(
        id=f"rph-{uuid.uuid4().hex[:8]}",
        mode_dijana=req.mode,
        engine=engine_label,
        subjek=req.subjek,
        tingkatan_tahun=req.tingkatan_tahun,
        kelas=req.kelas,
        hari=hari,
        tarikh=req.tarikh,
        masa=req.masa,
        bil_murid=req.bil_murid,
        kehadiran_hadir=req.kehadiran_hadir,
        tema=chunk.tema,
        tajuk=chunk.tajuk,
        sk_kod=chunk.sk_kod,
        sk_teks=chunk.sk_teks,
        sp_kod=chunk.sp_kod,
        sp_teks=chunk.sp_teks,
        objektif_pembelajaran=[
            f"Pada akhir PdP, murid dapat menguasai {sp_summary_bm}.",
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
    # Use deterministic DBP-verified Jawi generator for Pendidikan Islam so small 3B local models never hallucinate Rumi/broken Jawi
    if _is_jawi_subject(req.subjek):
        return _build_dskp_fallback_rph(
            req, primary, "local-dskp-jawi-engine", textbook_chunks=textbook_chunks
        )
    ollama_info = await check_ollama_status()
    if not ollama_info["online"]:
        return _build_dskp_fallback_rph(
            req, primary, "local-dskp-engine (ollama-offline)", textbook_chunks=textbook_chunks
        )

    if _is_english_subject(req.subjek):
        system_prompt = (
            "You are a Malaysian primary school (KSSR) English teacher assistant. "
            "Generate the Lesson Plan (Borang RPH) in clear, formal English and valid JSON only. "
            "Keep the provided SK and SP codes unchanged."
        )
    else:
        system_prompt = (
            "Anda ialah pembantu guru sekolah rendah Malaysia pakar KPM KSSR. "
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
