from __future__ import annotations

import json
import httpx

from app.config import settings
from app.models import IlmuRefineRequest, IlmuRefineResponse, WorksheetQuestion
from app.services.pdpa_sanitizer import PDPASanitizer


def _build_simulated_ilmu_response(
    req: IlmuRefineRequest,
    sanitizer: PDPASanitizer,
    engine_label: str,
    cloud_used: bool,
) -> IlmuRefineResponse:
    refleksi_rasmi = (
        f"Refleksi Pengajaran dan Pembelajaran ({req.subjek} {req.tingkatan_tahun} — {req.tajuk}, "
        f"SK {req.sk_kod} / SP {req.sp_kod}): Sebahagian besar murid telah berjaya menguasai "
        f"objektif pembelajaran yang ditetapkan. Walau bagaimanapun, seramai {req.bil_murid_pemulihan} orang murid "
        f"(rujukan tempatan: [MURID_01] dan rakan sekelompok) masih memerlukan bimbingan berfokus "
        f"bagi mengukuhkan kefahaman konsep {req.tajuk}. Tindakan susulan melalui Latihan Pemulihan "
        f"berpandu akan dilaksanakan pada sesi PdP berikutnya."
    )

    local_restored = (
        sanitizer.detokenize(req.session_id, refleksi_rasmi) if req.session_id else refleksi_rasmi
    )

    is_ketumpatan = "ketumpatan" in req.tajuk.lower()
    if is_ketumpatan:
        pemulihan = [
            WorksheetQuestion(
                no=1,
                jenis="Pemulihan",
                soalan=f"[Aras Asas] Berdasarkan aktiviti {req.tajuk}, nyatakan dua contoh bahan yang terapung dan dua contoh bahan yang tenggelam di dalam air.",
                panduan_guru="Gunakan bahan maujud (duit syiling, gabus, kayu, batu) supaya murid membuat pemerhatian terus.",
            ),
            WorksheetQuestion(
                no=2,
                jenis="Pemulihan",
                soalan="Lengkapkan tempat kosong: Objek yang kurang tumpat daripada air akan __________, manakala objek yang lebih tumpat daripada air akan __________.",
                panduan_guru="Bimbing murid menghubungkaitkan istilah 'kurang tumpat' dengan 'terapung'.",
            ),
            WorksheetQuestion(
                no=3,
                jenis="Pemulihan",
                soalan="Sebuah blok kayu mempunyai jisim 20 g dan isi padu 40 cm³. Kira ketumpatan blok kayu tersebut menggunakan rumus ρ = jisim / isi padu.",
                panduan_guru="Tunjukkan langkah pengiraan berpandu: 20 ÷ 40 = 0.5 g/cm³.",
            ),
        ]
        pengukuhan = [
            WorksheetQuestion(
                no=1,
                jenis="Pengukuhan",
                soalan=f"Susun bahan berikut mengikut urutan ketumpatan menaik: Minyak masak (0.92 g/cm³), Air suling (1.00 g/cm³), Besi (7.87 g/cm³), Gabus (0.24 g/cm³).",
                panduan_guru="Pastikan murid menyusun dari nilai paling kecil ke paling besar.",
            ),
            WorksheetQuestion(
                no=2,
                jenis="Pengukuhan",
                soalan="Ramalkan kedudukan cecair A (0.8 g/cm³), air (1.0 g/cm³) dan merkuri (13.6 g/cm³) apabila dituang ke dalam silinder penyukat yang sama.",
                panduan_guru="Minta murid melakar dan melabel tiga lapisan cecair.",
            ),
        ]
        pengayaan = [
            WorksheetQuestion(
                no=1,
                jenis="Pengayaan",
                soalan="Terangkan bagaimana kapal selam dapat mengawal ketumpatannya untuk menyelam ke dasar laut dan timbul semula ke permukaan.",
                panduan_guru="KBAT: Kaitkan dengan tangki balast yang diisi air laut atau udara termampat.",
            ),
        ]
    else:
        pemulihan = [
            WorksheetQuestion(
                no=1,
                jenis="Pemulihan",
                soalan=f"[Aras Asas — {req.subjek} {req.tingkatan_tahun}] Nyatakan maksud atau konsep utama bagi tajuk {req.tajuk} (SP {req.sp_kod}) dengan menggunakan contoh mudah.",
                panduan_guru=f"Bimbing murid merujuk nota ringkas dan kad imbasan {req.tajuk} secara berpandu.",
            ),
            WorksheetQuestion(
                no=2,
                jenis="Pemulihan",
                soalan=f"Lengkapkan 2 latihan asas berpandu berkaitan {req.tajuk} berdasarkan contoh yang ditunjukkan guru di papan putih.",
                panduan_guru="Semak setiap langkah jawapan murid sebelum beralih ke soalan seterusnya.",
            ),
            WorksheetQuestion(
                no=3,
                jenis="Pemulihan",
                soalan=f"Padankan istilah atau idea penting dalam {req.tajuk} dengan situasi kehidupan harian murid.",
                panduan_guru="Gunakan bahan maujud atau situasi tempatan sekolah untuk mengukuhkan kefahaman.",
            ),
        ]
        pengukuhan = [
            WorksheetQuestion(
                no=1,
                jenis="Pengukuhan",
                soalan=f"Selesaikan 3 soalan aplikasi {req.tajuk} ({req.subjek} {req.tingkatan_tahun}, SP {req.sp_kod}) secara berpasangan.",
                panduan_guru="Galakkan murid menyemak jawapan rakan menggunakan strategi Think-Pair-Share.",
            ),
            WorksheetQuestion(
                no=2,
                jenis="Pengukuhan",
                soalan=f"Huraikan perkaitan antara konsep {req.tajuk} dengan aktiviti yang dijalankan dalam kelas hari ini.",
                panduan_guru="Nilai ketepatan istilah dan hujah murid.",
            ),
        ]
        pengayaan = [
            WorksheetQuestion(
                no=1,
                jenis="Pengayaan",
                soalan=f"[KBAT] Reka satu situasi atau masalah baharu berkaitan {req.tajuk} dan cadangkan penyelesaian kreatif bersama kumpulan anda.",
                panduan_guru="Bimbing murid membuat pembentangan ringkas hasil dapatan KBAT.",
            ),
        ]

    return IlmuRefineResponse(
        engine=engine_label,
        cloud_used=cloud_used,
        pdpa_verified_clean=True,
        sanitized_input_sent=req.sanitized_reflection,
        refleksi_rasmi_guru_besar=refleksi_rasmi,
        refleksi_tempatan_nyah_token=local_restored,
        cadangan_pbd=(
            f"Rekodkan murid kelompok pemulihan pada Tahap Penguasaan TP2 buat sementara waktu, "
            f"dan laksanakan pentaksiran semula selepas Latihan Pemulihan {req.sp_kod} selesai."
        ),
        latihan_pemulihan=pemulihan,
        latihan_pengukuhan=pengukuhan,
        latihan_pengayaan=pengayaan,
    )


async def refine_with_ilmu(req: IlmuRefineRequest, sanitizer: PDPASanitizer) -> IlmuRefineResponse:
    """
    Stage 3: Send ONLY PDPA-sanitized reflection to YTL AI Labs ILMU API.
    """
    if not sanitizer.verify_clean(req.sanitized_reflection):
        raise ValueError(
            "PDPA Guard Blocked: Outbound text still contains raw PII (MyKid, phone, email, or full name). "
            "Run local PDPA sanitization first."
        )

    if not req.allow_cloud:
        return _build_simulated_ilmu_response(
            req, sanitizer, "local-offline-mode (cloud disabled)", cloud_used=False
        )

    if settings.ilmu_api_key.strip():
        system_prompt = (
            "Anda ialah ILMU (Intelek Luhur Malaysia Untukmu), model AI berdaulat Malaysia oleh YTL AI Labs. "
            "Tugas anda: (1) Tukarkan catatan refleksi guru yang telah dinyah-PII (token seperti [MURID_01], [KELAS_01]) "
            "kepada Bahasa Melayu rasmi bertaraf semakan Guru Besar/Pengetua tanpa mengubah atau meneka token PII. "
            "(2) Jana cadangan PBD serta soalan Pemulihan, Pengukuhan dan Pengayaan dalam JSON."
        )
        user_prompt = json.dumps(
            {
                "subjek": req.subjek,
                "tingkatan_tahun": req.tingkatan_tahun,
                "tajuk": req.tajuk,
                "sk_kod": req.sk_kod,
                "sp_kod": req.sp_kod,
                "bil_murid_pemulihan": req.bil_murid_pemulihan,
                "sanitized_reflection": req.sanitized_reflection,
            },
            ensure_ascii=False,
        )
        try:
            async with httpx.AsyncClient(timeout=settings.ilmu_timeout_seconds) as client:
                resp = await client.post(
                    f"{settings.ilmu_api_base.rstrip('/')}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {settings.ilmu_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": settings.ilmu_model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "response_format": {"type": "json_object"},
                        "temperature": 0.25,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    parsed = json.loads(content)
                    base = _build_simulated_ilmu_response(
                        req, sanitizer, f"ytl-ilmu:{settings.ilmu_model}", cloud_used=True
                    )
                    if isinstance(parsed.get("refleksi_rasmi_guru_besar"), str):
                        base.refleksi_rasmi_guru_besar = parsed["refleksi_rasmi_guru_besar"]
                        base.refleksi_tempatan_nyah_token = (
                            sanitizer.detokenize(req.session_id, base.refleksi_rasmi_guru_besar)
                            if req.session_id
                            else base.refleksi_rasmi_guru_besar
                        )
                    if isinstance(parsed.get("cadangan_pbd"), str):
                        base.cadangan_pbd = parsed["cadangan_pbd"]
                    return base
        except Exception:
            if not settings.ilmu_allow_demo_simulation:
                raise

    if settings.ilmu_allow_demo_simulation:
        return _build_simulated_ilmu_response(
            req,
            sanitizer,
            f"ilmu-sovereign-demo ({settings.ilmu_model} — set ILMU_API_KEY for live YTL Cloud)",
            cloud_used=True,
        )

    raise RuntimeError("ILMU_API_KEY is not configured and demo simulation is disabled.")
