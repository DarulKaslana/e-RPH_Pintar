from __future__ import annotations

import io
import textwrap
from docx import Document
from docx.shared import Pt, RGBColor

from app.models import BorangRPH, IlmuRefineResponse


def _mark(items: list[str], target: str) -> str:
    return "/" if any(target.lower() in item.lower() for item in items) else ""


def export_rph_docx(rph: BorangRPH, ilmu_result: IlmuRefineResponse | None = None) -> bytes:
    doc = Document()

    def set_bold(cell, text: str, size: int = 9, color: RGBColor | None = None) -> None:
        cell.text = ""
        p = cell.paragraphs[0]
        run = p.add_run(text)
        run.bold = True
        run.font.size = Pt(size)
        if color:
            run.font.color.rgb = color

    def set_text(cell, text: str, size: int = 9) -> None:
        cell.text = ""
        p = cell.paragraphs[0]
        run = p.add_run(text)
        run.font.size = Pt(size)

    # 4-column school Borang RPH layout:
    # Col 0: Label Kiri | Col 1: Kandungan Kiri | Col 2: Label/Item Kanan | Col 3: Tanda / Nilai Kanan
    table = doc.add_table(rows=0, cols=4)
    table.style = "Table Grid"

    # Banner 1: Mata Pelajaran
    r0 = table.add_row().cells
    r0[0].merge(r0[3])
    set_bold(r0[0], rph.subjek.upper(), size=12, color=RGBColor(15, 76, 129))

    # Banner 2: Tema / Tajuk
    r1 = table.add_row().cells
    r1[0].merge(r1[3])
    set_bold(r1[0], f"{rph.tema.upper()} — {rph.tajuk.upper()}", size=10)

    # Row: Darjah/Tingkatan, Masa, Mod Pembelajaran
    r2 = table.add_row().cells
    set_bold(r2[0], "Darjah / Tingkatan")
    set_text(r2[1], f"{rph.tingkatan_tahun} ({rph.kelas}) | Masa: {rph.masa}")
    r2[2].merge(r2[3])
    set_bold(r2[2], "Mod Pembelajaran")

    # Row: Hari & Tarikh | Mod Pembelajaran checklist
    r3 = table.add_row().cells
    set_bold(r3[0], "Hari / Tarikh")
    set_text(r3[1], f"{rph.hari}, {rph.tarikh}")
    set_text(
        r3[2],
        "Perbincangan\nKerja Kumpulan\nLuar Bilik Darjah\nTMK / iThink / KBAT",
    )
    set_text(
        r3[3],
        f"{_mark(rph.mod_pembelajaran, 'Perbincangan')}\n"
        f"{_mark(rph.mod_pembelajaran, 'Kerja Kumpulan')}\n"
        f"{_mark(rph.mod_pembelajaran, 'Luar')}\n"
        f"{_mark(rph.mod_pembelajaran, 'KBAT') or _mark(rph.mod_pembelajaran, 'TMK')}",
    )

    # Row: Standard Kandungan | PAK 21 (6K)
    r4 = table.add_row().cells
    set_bold(r4[0], "Standard Kandungan")
    set_text(r4[1], f"{rph.sk_kod}  {rph.sk_teks}")
    set_text(
        r4[2],
        "PAK 21 (6K):\nKomunikasi / Kreativiti\nKolaborasi / Kritis\nKewarganegaraan / Karakter",
    )
    set_text(
        r4[3],
        f"\n{_mark(rph.pak21_6k, 'Komunikasi')}\n"
        f"{_mark(rph.pak21_6k, 'Kolaborasi')}\n"
        f"{_mark(rph.pak21_6k, 'Karakter')}",
    )

    # Row: Standard Pembelajaran | PAK 21 (1N - Nilai Murni)
    r5 = table.add_row().cells
    set_bold(r5[0], "Standard Pembelajaran")
    set_text(r5[1], f"{rph.sp_kod}  {rph.sp_teks}")
    set_bold(r5[2], "PAK 21 (1N-Nilai Murni)")
    set_text(r5[3], ", ".join(rph.nilai_murni))

    # Row: Objektif Pembelajaran | Strategi PAK 21
    r6 = table.add_row().cells
    set_bold(r6[0], "Objektif Pembelajaran")
    set_text(
        r6[1],
        "Pada akhir PdPc, murid dapat:\n"
        + "\n".join(f"• {x}" for x in rph.objektif_pembelajaran),
    )
    set_bold(r6[2], "Strategi PAK 21")
    set_text(r6[3], "\n".join(rph.strategi_pak21))

    # Row: Kriteria Kejayaan | EMK
    r7 = table.add_row().cells
    set_bold(r7[0], "Kriteria Kejayaan")
    set_text(
        r7[1],
        "Murid berjaya jika dapat:\n" + "\n".join(f"• {x}" for x in rph.kriteria_kejayaan),
    )
    set_bold(r7[2], "EMK (Elemen Merentas Kurikulum)")
    set_text(r7[3], "\n".join(rph.emk))

    # Row: Aktiviti PdPc | Penilaian
    r8 = table.add_row().cells
    set_bold(r8[0], "Aktiviti PdPc")
    set_text(
        r8[1],
        "Set Induksi:\n"
        + "\n".join(f"- {x}" for x in rph.aktiviti_pdp.permulaan)
        + "\n\nPerkembangan:\n"
        + "\n".join(f"- {x}" for x in rph.aktiviti_pdp.perkembangan)
        + "\n\nPenutup:\n"
        + "\n".join(f"- {x}" for x in rph.aktiviti_pdp.penutup),
    )
    set_text(
        r8[2],
        "Penilaian:\nPBD (Pemerhatian)\nLatihan Bertulis\nKerja Rumah / Amali",
    )
    set_text(
        r8[3],
        f"\n{_mark(rph.penilaian_jenis, 'PBD')}\n"
        f"{_mark(rph.penilaian_jenis, 'Latihan')}\n"
        f"{_mark(rph.penilaian_jenis, 'Kerja Rumah')}",
    )

    # Row: Media Bantu Mengajar | PBD TP Summary
    r9 = table.add_row().cells
    set_bold(r9[0], "Media Bantu Mengajar")
    set_text(r9[1], "\n".join(f"• {x}" for x in rph.bbm))
    set_bold(r9[2], "Rekod PBD (TP1–TP6)")
    set_text(
        r9[3],
        f"TP1–2: {rph.pentaksiran_pbd.tp1_tp2}\n"
        f"TP3–4: {rph.pentaksiran_pbd.tp3_tp4}\n"
        f"TP5–6: {rph.pentaksiran_pbd.tp5_tp6}",
    )

    # Row: Refleksi / Catatan | Kehadiran
    r10 = table.add_row().cells
    set_bold(r10[0], "Refleksi / Catatan")
    refleksi_text = (
        ilmu_result.refleksi_tempatan_nyah_token or ilmu_result.refleksi_rasmi_guru_besar
        if ilmu_result
        else rph.refleksi
    )
    set_text(r10[1], refleksi_text)
    set_bold(r10[2], "Kehadiran")
    hadir = rph.kehadiran_hadir if rph.kehadiran_hadir is not None else rph.bil_murid
    set_text(r10[3], f"{hadir} / {rph.bil_murid}")

    if ilmu_result and ilmu_result.latihan_pemulihan:
        doc.add_heading("LAMPIRAN: LATIHAN PEMULIHAN (ILMU SOVEREIGN)", level=2)
        for q in ilmu_result.latihan_pemulihan:
            doc.add_paragraph(f"{q.no}. [{q.jenis}] {q.soalan}")
            p_guide = doc.add_paragraph(f"   Panduan Guru: {q.panduan_guru}")
            if p_guide.runs:
                p_guide.runs[0].italic = True

    footer_note = doc.add_paragraph(
        f"Dijana oleh RPH-Sovereign ({rph.engine}) • Mod: {rph.mode_dijana.upper()}"
    )
    if footer_note.runs:
        footer_note.runs[0].font.size = Pt(8)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _pdf_escape(text: str) -> str:
    ascii_text = text.encode("latin-1", "replace").decode("latin-1")
    return ascii_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def export_rph_pdf(rph: BorangRPH, ilmu_result: IlmuRefineResponse | None = None) -> bytes:
    """Minimal, dependency-free A4 PDF generator for Borang RPH."""
    lines: list[tuple[str, bool]] = [
        ("RANCANGAN PENGAJARAN HARIAN (RPH-SOVEREIGN)", True),
        (f"Mod: {rph.mode_dijana.upper()} | Enjin: {rph.engine}", False),
        ("", False),
        (f"Subjek: {rph.subjek} ({rph.tingkatan_tahun}) | Kelas: {rph.kelas}", True),
        (f"Tarikh: {rph.tarikh} | Masa: {rph.masa} | Bil. Murid: {rph.bil_murid}", False),
        (f"Tema/Tajuk: {rph.tema} - {rph.tajuk}", False),
        ("", False),
        (f"SK {rph.sk_kod}: {rph.sk_teks}", True),
        (f"SP {rph.sp_kod}: {rph.sp_teks}", False),
        ("", False),
        ("Objektif Pembelajaran:", True),
        *[f"  - {x}" for x in rph.objektif_pembelajaran],
        ("Kriteria Kejayaan:", True),
        *[f"  - {x}" for x in rph.kriteria_kejayaan],
        ("Aktiviti PdP:", True),
        *[f"  [Permulaan] {x}" for x in rph.aktiviti_pdp.permulaan],
        *[f"  [Perkembangan] {x}" for x in rph.aktiviti_pdp.perkembangan],
        *[f"  [Penutup] {x}" for x in rph.aktiviti_pdp.penutup],
        ("", False),
        (f"BBM: {', '.join(rph.bbm)}", False),
        (f"EMK: {', '.join(rph.emk)}", False),
        (f"KBAT: {' | '.join(rph.kbat)}", False),
        (
            f"PBD: TP1-2={rph.pentaksiran_pbd.tp1_tp2}, TP3-4={rph.pentaksiran_pbd.tp3_tp4}, TP5-6={rph.pentaksiran_pbd.tp5_tp6}",
            False,
        ),
        ("", False),
        ("Refleksi:", True),
    ]

    refleksi_text = (
        ilmu_result.refleksi_tempatan_nyah_token or ilmu_result.refleksi_rasmi_guru_besar
        if ilmu_result
        else rph.refleksi
    )
    lines.append((refleksi_text, False))

    if ilmu_result and ilmu_result.latihan_pemulihan:
        lines.append(("", False))
        lines.append(("Latihan Pemulihan (ILMU Sovereign):", True))
        for q in ilmu_result.latihan_pemulihan:
            lines.append((f"{q.no}. {q.soalan}", False))

    wrapped: list[tuple[str, bool]] = []
    for item in lines:
        if isinstance(item, tuple):
            txt, bold = item
        else:
            txt, bold = item, False
        if not txt:
            wrapped.append(("", False))
        else:
            for w in textwrap.wrap(txt, width=88):
                wrapped.append((w, bold))

    # Paginate (48 lines per A4 page)
    pages_lines = [wrapped[i : i + 48] for i in range(0, max(1, len(wrapped)), 48)]
    objects: list[bytes] = []

    def add_obj(body: str | bytes) -> int:
        data = body.encode("latin-1") if isinstance(body, str) else body
        objects.append(data)
        return len(objects)

    catalog_id = add_obj("")  # placeholder 1
    pages_id = add_obj("")    # placeholder 2
    font_reg_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    font_bold_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    page_ids: list[int] = []
    for page_chunk in pages_lines:
        stream_cmds = ["BT", "/F1 10 Tf", "50 790 Td", "14 TL"]
        for line_txt, is_bold in page_chunk:
            font_tag = "/F2" if is_bold else "/F1"
            stream_cmds.append(f"{font_tag} 10 Tf")
            stream_cmds.append(f"({_pdf_escape(line_txt)}) Tj T*")
        stream_cmds.append("ET")
        stream_data = "\n".join(stream_cmds).encode("latin-1")
        content_id = add_obj(
            b"<< /Length " + str(len(stream_data)).encode("ascii") + b" >>\nstream\n" + stream_data + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_reg_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("latin-1")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj_bytes in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj_bytes)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)
