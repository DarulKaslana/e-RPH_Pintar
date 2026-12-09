from __future__ import annotations

import asyncio
from app.hermes_bot import HermesBridge


def test_hermes_commands_end_to_end() -> None:
    bridge = HermesBridge()
    chat_id = 123456

    help_text, doc, _ = asyncio.run(bridge.handle_text(chat_id, "/start"))
    assert "e-RPH Pintar" in help_text
    assert doc is None

    rph_text, _, _ = asyncio.run(
        bridge.handle_text(chat_id, "/rph Sains | Tahun 5 | 5.1.1 | Elektrik")
    )
    assert "SP 5.1.1" in rph_text

    pdpa_text, _, _ = asyncio.run(
        bridge.handle_text(
            chat_id,
            "/pdpa Kelas 2 Bestari hari ni 25 orang faham, 5 orang lagi macam Ahmad Zulkifli masih keliru ketumpatan.",
        )
    )
    assert "Ahmad Zulkifli" not in pdpa_text
    assert "[MURID_01]" in pdpa_text

    ilmu_text, _, _ = asyncio.run(
        bridge.handle_text(
            chat_id,
            "/ilmu Kelas 2 Bestari hari ni 25 orang faham, 5 orang lagi macam Ahmad Zulkifli masih keliru ketumpatan.",
        )
    )
    assert "Ahmad Zulkifli" not in ilmu_text
    assert "Latihan Pemulihan" in ilmu_text

    docx_msg, docx_bytes, docx_name = asyncio.run(bridge.handle_text(chat_id, "/docx"))
    assert docx_bytes is not None
    assert docx_bytes[:2] == b"PK"
    assert docx_name == "RPH_Sains_5.1.1.docx"


def test_hermes_interactive_rph_wizard() -> None:
    bridge = HermesBridge()
    chat_id = 999888

    # Step 1: /rph with no args lists available subjects
    s1, _, _ = asyncio.run(bridge.handle_text(chat_id, "/rph"))
    assert "Langkah 1/7" in s1
    assert "Bahasa Melayu" in s1

    # Step 2: Reply with subject -> lists ONLY Tahun 1-6 (no Tingkatan)
    s2, _, _ = asyncio.run(bridge.handle_text(chat_id, "Bahasa Melayu"))
    assert "Langkah 2/7" in s2
    assert "Tahun 1" in s2
    assert "Tingkatan" not in s2

    # Step 3: Reply with Tahun 3 -> asks for class name
    s3, _, _ = asyncio.run(bridge.handle_text(chat_id, "Tahun 3"))
    assert "Langkah 3/7" in s3

    # Step 4: Reply with class name -> lists Standard Kandungan (SK)
    s4, _, _ = asyncio.run(bridge.handle_text(chat_id, "3 Ibnu Khaldun"))
    assert "Langkah 4/7" in s4
    assert "5.1" in s4

    # Step 5: Reply with SP code -> asks for activity
    s5, _, _ = asyncio.run(bridge.handle_text(chat_id, "5.1.4"))
    assert "Langkah 5/7" in s5

    # Step 6: Reply with activity -> asks for Attendance
    s6, _, _ = asyncio.run(bridge.handle_text(chat_id, "kata seru"))
    assert "Langkah 6/7" in s6

    # Step 7: Reply with Attendance -> asks for Date & Time
    s7, _, _ = asyncio.run(bridge.handle_text(chat_id, "28/30"))
    assert "Langkah 7/7" in s7

    # Final: Reply with custom Date & Time -> generates RPH and enables /docx, /pdf, /history
    final, _, _ = asyncio.run(bridge.handle_text(chat_id, "2026-12-08 | 10:30 - 11:30"))
    assert "SP 5.1.4" in final
    assert "3 Ibnu Khaldun" in final
    assert "28 / 30" in final
    assert "2026-12-08" in final
    assert "10:30 - 11:30" in final
    assert "Selasa" in final
    assert "kata seru" in final

    _, doc_bytes, doc_name = asyncio.run(bridge.handle_text(chat_id, "/docx"))
    assert doc_bytes is not None
    assert doc_name == "RPH_Bahasa_Melayu_5.1.4.docx"

    _, pdf_bytes, pdf_name = asyncio.run(bridge.handle_text(chat_id, "/pdf"))
    assert pdf_bytes is not None
    assert pdf_bytes[:5] == b"%PDF-"
    assert pdf_name == "RPH_Bahasa_Melayu_5.1.4.pdf"

    hist_text, _, _ = asyncio.run(bridge.handle_text(chat_id, "/history"))
    assert "Sejarah RPH Terkini" in hist_text


def test_hermes_sk_prefix_selection_2_4_bahagi() -> None:
    bridge = HermesBridge()
    chat_id = 777666

    asyncio.run(bridge.handle_text(chat_id, "/rph"))
    asyncio.run(bridge.handle_text(chat_id, "Matematik"))
    asyncio.run(bridge.handle_text(chat_id, "Tahun 2"))
    asyncio.run(bridge.handle_text(chat_id, "2 Arif"))
    asyncio.run(bridge.handle_text(chat_id, "2.4 Bahagi dalam lingkungan 1000."))
    asyncio.run(bridge.handle_text(chat_id, "Fakta asas bahagi melibatkan tanpa baki dan berbaki."))
    asyncio.run(bridge.handle_text(chat_id, "skip"))
    final, _, _ = asyncio.run(bridge.handle_text(chat_id, "skip"))
    assert "SK 2.4:" in final
    assert "SP 2.4." in final
    assert "2.1.1" not in final


def test_english_subject_localized_and_docx_english_labels() -> None:
    import io
    from docx import Document

    bridge = HermesBridge()
    chat_id = 555444
    reply, _, _ = asyncio.run(
        bridge.handle_text(
            chat_id,
            "/rph Bahasa Inggeris | Tahun 3 | 3.2.1 | Everyday Routines | 2026-12-08 | 09:30 - 10:30",
        )
    )
    assert "By the end of the lesson, pupils will be able to achieve" in reply
    assert "Tuesday" in reply
    assert "09:30 - 10:30" in reply

    _, doc_bytes, _ = asyncio.run(bridge.handle_text(chat_id, "/docx"))
    assert doc_bytes is not None
    doc = Document(io.BytesIO(doc_bytes))
    all_text = "\n".join(cell.text for row in doc.tables[0].rows for cell in row.cells)
    assert "Learning Objectives" in all_text
    assert "Attendance" in all_text
    assert "____ / 30" in all_text


def test_pendidikan_islam_jawi_localized_and_docx_pdf_export() -> None:
    import io
    from docx import Document

    bridge = HermesBridge()
    chat_id = 777888
    reply, _, _ = asyncio.run(
        bridge.handle_text(
            chat_id,
            "/rph Pendidikan Islam | Tahun 2 | 1.1 | سورة الناس | 2026-12-08 | 08:00 - 09:00",
        )
    )
    assert "موريد بوليه:" in reply
    assert "ثلاث" in reply
    assert "سورة الناس" in reply

    _, doc_bytes, _ = asyncio.run(bridge.handle_text(chat_id, "/docx"))
    assert doc_bytes is not None
    doc = Document(io.BytesIO(doc_bytes))
    all_text = "\n".join(cell.text for row in doc.tables[0].rows for cell in row.cells)
    assert "ڤنديديقن إسلام" in all_text
    assert "ستندرد كاندوڠن" in all_text
    assert "اوبجيكتيف ڤمبلاجرن" in all_text
    assert "كحضيرن" in all_text

    _, pdf_bytes, _ = asyncio.run(bridge.handle_text(chat_id, "/pdf"))
    assert pdf_bytes is not None
    assert pdf_bytes[:5] == b"%PDF-"
