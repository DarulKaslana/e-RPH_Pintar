from __future__ import annotations

import asyncio
from app.hermes_bot import HermesBridge


def test_hermes_commands_end_to_end() -> None:
    bridge = HermesBridge()
    chat_id = 123456

    help_text, doc, _ = asyncio.run(bridge.handle_text(chat_id, "/start"))
    assert "RPH-Sovereign" in help_text
    assert doc is None

    rph_text, _, _ = asyncio.run(
        bridge.handle_text(chat_id, "/rph Sains | Tingkatan 2 | 1.2.1 | Ketumpatan")
    )
    assert "SP 1.2.1" in rph_text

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
    assert docx_name == "RPH_Sains_1.2.1.docx"


def test_hermes_interactive_rph_wizard() -> None:
    bridge = HermesBridge()
    chat_id = 999888

    # Step 1: /rph with no args lists available subjects
    s1, _, _ = asyncio.run(bridge.handle_text(chat_id, "/rph"))
    assert "Langkah 1/5" in s1
    assert "Bahasa Melayu" in s1

    # Step 2: Reply with subject -> lists Tahun 1-6 & Tingkatan 1-5
    s2, _, _ = asyncio.run(bridge.handle_text(chat_id, "Bahasa Melayu"))
    assert "Langkah 2/5" in s2
    assert "Tahun 1" in s2

    # Step 3: Reply with Tahun 3 -> asks for class name
    s3, _, _ = asyncio.run(bridge.handle_text(chat_id, "Tahun 3"))
    assert "Langkah 3/5" in s3

    # Step 4: Reply with class name -> lists Standard Kandungan (SK)
    s4, _, _ = asyncio.run(bridge.handle_text(chat_id, "3 Ibnu Khaldun"))
    assert "Langkah 4/5" in s4
    assert "5.1" in s4

    # Step 5: Reply with SP code -> asks for activity
    s5, _, _ = asyncio.run(bridge.handle_text(chat_id, "5.1.4"))
    assert "Langkah 5/5" in s5

    # Final: Reply with activity -> generates RPH and enables /docx
    final, _, _ = asyncio.run(bridge.handle_text(chat_id, "kata seru"))
    assert "SP 5.1.4" in final
    assert "3 Ibnu Khaldun" in final
    assert "kata seru" in final

    _, doc_bytes, doc_name = asyncio.run(bridge.handle_text(chat_id, "/docx"))
    assert doc_bytes is not None
    assert doc_name == "RPH_Bahasa_Melayu_5.1.4.docx"


def test_hermes_sk_prefix_selection_2_4_bahagi() -> None:
    bridge = HermesBridge()
    chat_id = 777666

    asyncio.run(bridge.handle_text(chat_id, "/rph"))
    asyncio.run(bridge.handle_text(chat_id, "Matematik"))
    asyncio.run(bridge.handle_text(chat_id, "Tahun 2"))
    asyncio.run(bridge.handle_text(chat_id, "2 Arif"))
    asyncio.run(bridge.handle_text(chat_id, "2.4 Bahagi dalam lingkungan 1000."))
    final, _, _ = asyncio.run(
        bridge.handle_text(chat_id, "Fakta asas bahagi melibatkan tanpa baki dan berbaki.")
    )
    assert "SK 2.4:" in final
    assert "SP 2.4." in final
    assert "2.1.1" not in final
