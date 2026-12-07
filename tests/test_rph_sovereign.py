from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.services.dskp_rag import DSKPRAGStore
from app.services.pdpa_sanitizer import PDPASanitizer


def test_pdpa_sanitizer_masks_rojak_and_restores(tmp_path: Path) -> None:
    db_file = tmp_path / "vault.db"
    sanitizer = PDPASanitizer(db_path=db_file)
    raw = (
        "Kelas 2 Bestari hari ni 25 orang faham, 5 orang lagi macam Ahmad Zulkifli "
        "dan Kavitha a/p Subramaniam (MyKid 120504-12-0455, tel 013-8821920) masih keliru ketumpatan."
    )
    res = sanitizer.sanitize(raw)

    assert "Ahmad Zulkifli" not in res.sanitized_text
    assert "Kavitha a/p Subramaniam" not in res.sanitized_text
    assert "120504-12-0455" not in res.sanitized_text
    assert "013-8821920" not in res.sanitized_text
    assert "2 Bestari" not in res.sanitized_text
    assert "[MURID_01]" in res.sanitized_text
    assert "[KELAS_01]" in res.sanitized_text
    assert "[MYKID_01]" in res.sanitized_text
    assert "[TEL_01]" in res.sanitized_text
    assert sanitizer.verify_clean(res.sanitized_text) is True

    restored = sanitizer.detokenize(res.session_id, res.sanitized_text)
    assert "Ahmad Zulkifli" in restored
    assert "120504-12-0455" in restored


def test_dskp_rag_retrieval(tmp_path: Path) -> None:
    rag = DSKPRAGStore(db_path=tmp_path / "rag.db")
    assert rag.count() >= 8

    all_chunks = rag.list_chunks()
    levels = {c.tingkatan_tahun for c in all_chunks}
    for yr in range(1, 7):
        assert f"Tahun {yr}" in levels
    assert not any("Tingkatan" in lv for lv in levels)

    hits = rag.search(
        query="elektrik litar bersiri selari",
        subjek="Sains",
        tingkatan_tahun="Tahun 5",
        sp_kod="5.1.1",
        top_k=3,
    )
    assert len(hits) >= 1
    assert hits[0].sp_kod == "5.1.1"
    assert hits[0].tajuk == "Elektrik"

    # Strict year isolation: querying a subject+year not in dskp_seed must NEVER leak another year
    no_leak = rag.search(query="Solat", subjek="Pendidikan Islam", tingkatan_tahun="Tahun 1", top_k=1)
    assert len(no_leak) == 1
    assert no_leak[0].tingkatan_tahun == "Tahun 1"
    assert no_leak[0].subjek == "Pendidikan Islam"


def test_api_end_to_end_pipeline() -> None:
    client = TestClient(app)

    # 1. UI & Health
    assert client.get("/").status_code == 200
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["dskp_chunks_indexed"] >= 8

    # 2. Generate RPH offline grounded in DSKP 5.1.1 (Sains Tahun 5)
    rph_resp = client.post(
        "/api/rph/generate",
        json={
            "subjek": "Sains",
            "tingkatan_tahun": "Tahun 5",
            "kelas": "5 Ibnu Sina",
            "bil_murid": 30,
            "sp_kod": "5.1.1",
            "topik_fokus": "Elektrik",
            "mode": "offline",
        },
    )
    assert rph_resp.status_code == 200
    rph_data = rph_resp.json()
    assert rph_data["sk_kod"] == "5.1"
    assert rph_data["sp_kod"] == "5.1.1"
    assert len(rph_data["objektif_pembelajaran"]) >= 1

    # 3. Voice transcribe demo + PDPA sanitization
    voice_resp = client.post(
        "/api/voice/transcribe",
        data={
            "demo_text": "Kelas 2 Bestari hari ni 25 orang faham, 5 orang lagi macam Ahmad Zulkifli masih keliru tajuk ketumpatan."
        },
    )
    assert voice_resp.status_code == 200
    voice_data = voice_resp.json()
    assert "Ahmad Zulkifli" not in voice_data["sanitized_transcript"]
    assert "[MURID_01]" in voice_data["sanitized_transcript"]

    # 4. ILMU refine blocks raw PII and accepts sanitized payload
    blocked = client.post(
        "/api/ilmu/refine",
        json={
            "sanitized_reflection": "Murid Ahmad Zulkifli bin Ali (120504-12-0455) perlukan pemulihan.",
            "allow_cloud": True,
        },
    )
    assert blocked.status_code == 400

    ilmu_resp = client.post(
        "/api/ilmu/refine",
        json={
            "sanitized_reflection": voice_data["sanitized_transcript"],
            "subjek": "Sains",
            "tingkatan_tahun": "Tahun 5",
            "tajuk": "Elektrik",
            "sk_kod": "5.1",
            "sp_kod": "5.1.1",
            "session_id": voice_data["session_id"],
            "allow_cloud": True,
            "bil_murid_pemulihan": 5,
        },
    )
    assert ilmu_resp.status_code == 200
    ilmu_data = ilmu_resp.json()
    assert ilmu_data["pdpa_verified_clean"] is True
    assert "Ahmad Zulkifli" not in ilmu_data["refleksi_rasmi_guru_besar"]
    assert "Ahmad Zulkifli" in ilmu_data["refleksi_tempatan_nyah_token"]
    assert len(ilmu_data["latihan_pemulihan"]) >= 1

    # 5. Export .docx and .pdf
    docx_resp = client.post("/api/export/docx", json={"rph": rph_data, "ilmu_result": ilmu_data})
    assert docx_resp.status_code == 200
    assert docx_resp.content[:2] == b"PK"

    pdf_resp = client.post("/api/export/pdf", json={"rph": rph_data, "ilmu_result": ilmu_data})
    assert pdf_resp.status_code == 200
    assert pdf_resp.content[:5] == b"%PDF-"


def test_textbook_pdf_ingestion_and_search(tmp_path: Path) -> None:
    rag = DSKPRAGStore(db_path=tmp_path / "tb_rag.db")
    # Build a minimal valid PDF containing Malaysian textbook content using exporter's PDF helper
    from app.models import AktivitiPdP, BorangRPH, PBDRecord
    from app.services.exporter import export_rph_pdf

    dummy = BorangRPH(
        id="tb-sample",
        mode_dijana="offline",
        engine="test",
        subjek="Sains",
        tingkatan_tahun="Tahun 5",
        kelas="5 Ibnu Sina",
        tarikh="2026-12-07",
        masa="08:00 - 09:00",
        bil_murid=30,
        tema="Sains Fizikal",
        tajuk="Elektrik",
        sk_kod="5.1",
        sk_teks="Sumber tenaga elektrik dan litar elektrik",
        sp_kod="5.1.1",
        sp_teks="Membanding bezakan kecerahan mentol dalam litar bersiri dan litar selari.",
        objektif_pembelajaran=["Murid dapat membina litar bersiri dan litar selari."],
        kriteria_kejayaan=["Murid melukis simbol litar elektrik dengan tepat."],
        aktiviti_pdp=AktivitiPdP(permulaan=["Set induksi"], perkembangan=["Eksperimen litar elektrik"], penutup=["Rumusan"]),
        bbm=["Sel kering dan mentol"],
        emk=["Sains dan Teknologi"],
        kbat=["Cadangkan sambungan litar terbaik untuk rumah luar bandar."],
        nilai_murni=["Sistematik"],
        pentaksiran_pbd=PBDRecord(),
        refleksi="Baik.",
    )
    pdf_path = tmp_path / "BukuTeks_Sains_T5.pdf"
    pdf_path.write_bytes(export_rph_pdf(dummy))

    added = rag.ingest_textbook_pdf(pdf_path, subjek="Sains", tingkatan_tahun="Tahun 5")
    assert added >= 1
    assert rag.textbook_count() >= 1

    results = rag.search_textbook("litar bersiri selari mentol", subjek="Sains", tingkatan_tahun="Tahun 5")
    assert len(results) >= 1
    assert results[0]["source_name"] == "BukuTeks_Sains_T5.pdf"


def test_rph_history_and_topic_aware_pemulihan() -> None:
    client = TestClient(app)

    gen = client.post(
        "/api/rph/generate",
        json={
            "subjek": "Bahasa Melayu",
            "tingkatan_tahun": "Tahun 3",
            "kelas": "3 Ibnu Khaldun",
            "bil_murid": 30,
            "kehadiran_hadir": 28,
            "sp_kod": "5.1.4",
            "topik_fokus": "Kata Seru",
            "mode": "offline",
        },
    )
    assert gen.status_code == 200
    assert gen.json()["kehadiran_hadir"] == 28
    rph_id = gen.json()["id"]

    hist = client.get("/api/rph/history")
    assert hist.status_code == 200
    assert any(item["id"] == rph_id for item in hist.json())

    fetched = client.get(f"/api/rph/{rph_id}")
    assert fetched.status_code == 200
    assert fetched.json()["sp_kod"] == "5.1.4"

    ilmu_bm = client.post(
        "/api/ilmu/refine",
        json={
            "sanitized_reflection": "[KELAS_01] masih keliru ayat seruan ([MURID_01]).",
            "subjek": "Bahasa Melayu",
            "tingkatan_tahun": "Tahun 3",
            "tajuk": "Kata Seru",
            "sk_kod": "5.1",
            "sp_kod": "5.1.4",
            "allow_cloud": True,
        },
    )
    assert ilmu_bm.status_code == 200
    questions_text = " ".join(q["soalan"] for q in ilmu_bm.json()["latihan_pemulihan"])
    assert "Kata Seru" in questions_text
    assert "ketumpatan" not in questions_text.lower()

    deleted = client.delete(f"/api/rph/{rph_id}")
    assert deleted.status_code == 200
