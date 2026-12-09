from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from app.models import BorangRPH, IlmuRefineResponse


def _mark(items: list[str], target: str) -> str:
    return "/" if any(target.lower() in item.lower() for item in items) else ""


def _shade_cell(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def export_rph_docx(rph: BorangRPH, ilmu_result: IlmuRefineResponse | None = None) -> bytes:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.45)
        section.bottom_margin = Inches(0.45)
        section.left_margin = Inches(0.5)
        section.right_margin = Inches(0.5)

    def put(cell, text: str, bold: bool = False, size: int = 8, shade: str | None = None) -> None:
        cell.text = ""
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(1)
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        if shade:
            _shade_cell(cell, shade)

    # 8-column grid matching the Malaysian school Borang RPH template 1:1
    table = doc.add_table(rows=21, cols=8)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    # Set clean column widths totaling ~7.25 inches
    col_widths = [Inches(1.15), Inches(1.45), Inches(0.65), Inches(1.05), Inches(1.10), Inches(0.35), Inches(1.10), Inches(0.40)]
    for row in table.rows:
        for idx, w in enumerate(col_widths):
            row.cells[idx].width = w

    def cell(r: int, c: int):
        return table.rows[r].cells[c]

    def hmerge(r: int, c1: int, c2: int):
        return cell(r, c1).merge(cell(r, c2))

    def vmerge(r1: int, r2: int, c1: int, c2: int | None = None):
        end_c = c1 if c2 is None else c2
        return cell(r1, c1).merge(cell(r2, end_c))

    is_en = rph.subjek.strip().lower() in ("bahasa inggeris", "english")

    # Row 0 & 1: Subject & Unit/Tajuk banners
    hmerge(0, 0, 7)
    put(cell(0, 0), rph.subjek.upper(), bold=True, size=11, shade="D9E2F3")
    hmerge(1, 0, 7)
    put(cell(1, 0), f"{rph.tema.upper()} : {rph.tajuk.upper()}", bold=True, size=9, shade="EEF3FA")

    # Row 2: Darjah / Tahun | Kelas | Masa | MasaVal | Mod Pembelajaran
    put(cell(2, 0), "Year / Class" if is_en else "Darjah / Tahun", bold=True)
    put(cell(2, 1), f"{rph.tingkatan_tahun} ({rph.kelas})")
    put(cell(2, 2), "Time" if is_en else "Masa", bold=True)
    put(cell(2, 3), rph.masa)
    hmerge(2, 4, 7)
    put(cell(2, 4), "Learning Mode" if is_en else "Mod Pembelajaran", bold=True, shade="EEF3FA")

    # Row 3: Hari | HariVal | Tarikh | TarikhVal | Perbincangan / TMK
    put(cell(3, 0), "Day" if is_en else "Hari", bold=True)
    put(cell(3, 1), rph.hari)
    put(cell(3, 2), "Date" if is_en else "Tarikh", bold=True)
    put(cell(3, 3), rph.tarikh)
    put(cell(3, 4), "Discussion" if is_en else "Perbincangan")
    put(cell(3, 5), _mark(rph.mod_pembelajaran, "Perbincangan") or _mark(rph.mod_pembelajaran, "Discussion"), bold=True)
    put(cell(3, 6), "ICT" if is_en else "TMK")
    put(cell(3, 7), _mark(rph.mod_pembelajaran, "TMK") or _mark(rph.mod_pembelajaran, "ICT"), bold=True)

    # Rows 4-5: Standard Kandungan | Kerja Kumpulan / iThink / Luar bilik darjah / KBAT
    vmerge(4, 5, 0)
    vmerge(4, 5, 1, 3)
    put(cell(4, 0), "Content Standard" if is_en else "Standard Kandungan", bold=True)
    put(cell(4, 1), f"{rph.sk_kod}  {rph.sk_teks}")
    put(cell(4, 4), "Group Work" if is_en else "Kerja Kumpulan")
    put(cell(4, 5), _mark(rph.mod_pembelajaran, "Kerja Kumpulan") or _mark(rph.mod_pembelajaran, "Group"), bold=True)
    put(cell(4, 6), "iThink")
    put(cell(4, 7), _mark(rph.mod_pembelajaran, "iThink"), bold=True)
    put(cell(5, 4), "Outdoor Learning" if is_en else "Luar bilik darjah")
    put(cell(5, 5), _mark(rph.mod_pembelajaran, "Luar") or _mark(rph.mod_pembelajaran, "Outdoor"), bold=True)
    put(cell(5, 6), "HOTS" if is_en else "KBAT")
    put(cell(5, 7), _mark(rph.mod_pembelajaran, "KBAT") or _mark(rph.mod_pembelajaran, "HOTS"), bold=True)

    # Rows 6-7: Standard Pembelajaran | Lain-lain / PAK 21 (6K)
    vmerge(6, 7, 0)
    vmerge(6, 7, 1, 3)
    put(cell(6, 0), "Learning Standard" if is_en else "Standard Pembelajaran", bold=True)
    sp_raw = (
        rph.sp_teks
        if rph.sp_teks.startswith(("Murid boleh:", "Pupils can:"))
        else f"{rph.sp_kod}  {rph.sp_teks}"
    )
    sp_display = re.sub(r"\s+(\((?:i|ii|iii|iv|v|vi|vii|viii)\))\s*", r"\n\1 ", sp_raw)
    put(cell(6, 1), sp_display)
    hmerge(6, 4, 7)
    put(cell(6, 4), "Others :" if is_en else "Lain-lain :")
    hmerge(7, 4, 7)
    put(cell(7, 4), "21st Century Skills (6C)" if is_en else "Pembelajaran Abad ke 21 (6K)", bold=True, shade="EEF3FA")

    # Rows 8-10: Objektif Pembelajaran | 6K grid
    vmerge(8, 10, 0)
    vmerge(8, 10, 1, 3)
    put(cell(8, 0), "Learning Objectives" if is_en else "Objektif Pembelajaran", bold=True)
    obj_intro = "By the end of the lesson, pupils will be able to:\n" if is_en else "Pada akhir pengajaran dan pembelajaran, murid dapat:\n"
    put(
        cell(8, 1),
        obj_intro + "\n".join(f"• {x}" for x in rph.objektif_pembelajaran),
    )
    put(cell(8, 4), "Communication" if is_en else "Komunikasi")
    put(cell(8, 5), _mark(rph.pak21_6k, "Komunikasi") or _mark(rph.pak21_6k, "Communication"), bold=True)
    put(cell(8, 6), "Creativity" if is_en else "Kreativiti")
    put(cell(8, 7), _mark(rph.pak21_6k, "Kreativiti") or _mark(rph.pak21_6k, "Creativity"), bold=True)
    put(cell(9, 4), "Collaboration" if is_en else "Kolaborasi")
    put(cell(9, 5), _mark(rph.pak21_6k, "Kolaborasi") or _mark(rph.pak21_6k, "Collaboration"), bold=True)
    put(cell(9, 6), "Critical Thinking" if is_en else "Kritis")
    put(cell(9, 7), _mark(rph.pak21_6k, "Kritis") or _mark(rph.pak21_6k, "Critical"), bold=True)
    put(cell(10, 4), "Citizenship" if is_en else "Kewarganegaraan")
    put(cell(10, 5), _mark(rph.pak21_6k, "Kewarganegaraan") or _mark(rph.pak21_6k, "Citizenship"), bold=True)
    put(cell(10, 6), "Character" if is_en else "Karakter")
    put(cell(10, 7), _mark(rph.pak21_6k, "Karakter") or _mark(rph.pak21_6k, "Character"), bold=True)

    # Rows 11-14: Kriteria Kejayaan | PAK 21 (1N-Nilai Murni) & Strategi PAK 21
    vmerge(11, 14, 0)
    vmerge(11, 14, 1, 3)
    put(cell(11, 0), "Success Criteria" if is_en else "Kriteria Kejayaan", bold=True)
    kk_intro = "Pupils will succeed if they can:\n" if is_en else "Murid berjaya jika dapat:\n"
    put(
        cell(11, 1),
        kk_intro + "\n".join(f"• {x}" for x in rph.kriteria_kejayaan),
    )
    hmerge(11, 4, 7)
    put(cell(11, 4), "21st Century (Moral Values)" if is_en else "PAK 21 (1N-Nilai Murni)", bold=True, shade="EEF3FA")
    hmerge(12, 4, 7)
    put(cell(12, 4), "\n".join(rph.nilai_murni))
    hmerge(13, 4, 7)
    put(cell(13, 4), "21st Century Strategy" if is_en else "Strategi PAK 21", bold=True, shade="EEF3FA")
    hmerge(14, 4, 7)
    put(cell(14, 4), "\n".join(rph.strategi_pak21))

    # Rows 15-17: Aktiviti PdPc | EMK & Penilaian header
    vmerge(15, 17, 0)
    vmerge(15, 17, 1, 3)
    put(cell(15, 0), "Teaching & Learning Activities" if is_en else "Aktiviti PdPc", bold=True)
    lbl_pre = "Set Induction:" if is_en else "Set Induksi:"
    lbl_mid = "Steps 1 & 2 (Development):" if is_en else "Langkah 1 & 2 (Perkembangan):"
    lbl_end = "Closure:" if is_en else "Penutup:"
    put(
        cell(15, 1),
        f"{lbl_pre}\n"
        + "\n".join(f"  {x}" for x in rph.aktiviti_pdp.permulaan)
        + f"\n\n{lbl_mid}\n"
        + "\n".join(f"  {x}" for x in rph.aktiviti_pdp.perkembangan)
        + f"\n\n{lbl_end}\n"
        + "\n".join(f"  {x}" for x in rph.aktiviti_pdp.penutup),
    )
    hmerge(15, 4, 7)
    put(cell(15, 4), "Cross-Curricular Elements (EMK)" if is_en else "EMK (Elemen Merentas Kurikulum)", bold=True, shade="EEF3FA")
    hmerge(16, 4, 7)
    put(cell(16, 4), "\n".join(rph.emk))
    hmerge(17, 4, 7)
    put(cell(17, 4), "Assessment" if is_en else "Penilaian", bold=True, shade="EEF3FA")

    # Rows 18-19: Media Bantu Mengajar | Penilaian checklist
    vmerge(18, 19, 0)
    put(cell(18, 0), "Teaching Aids" if is_en else "Media Bantu Mengajar", bold=True)
    put(cell(18, 1), "Textbook" if is_en else "Buku Teks")
    put(cell(18, 2), _mark(rph.bbm, "Buku Teks") or _mark(rph.bbm, "Textbook") or "/", bold=True)
    put(cell(18, 3), "Website" if is_en else "Laman Web")
    put(cell(19, 1), "Interactive CD" if is_en else "CD Interaktif")
    put(cell(19, 2), _mark(rph.bbm, "CD"), bold=True)
    other_bbm = [b for b in rph.bbm if "buku teks" not in b.lower() and "textbook" not in b.lower()]
    other_lbl = "Others: " if is_en else "Lain-Lain: "
    put(cell(19, 3), other_lbl + (", ".join(other_bbm[:2]) if other_bbm else ""))

    put(cell(18, 4), "PBD (Observation)" if is_en else "PBD (Pemerhatian)")
    put(cell(18, 5), _mark(rph.penilaian_jenis, "PBD") or "/", bold=True)
    put(cell(18, 6), "Homework" if is_en else "Kerja Rumah")
    put(cell(18, 7), _mark(rph.penilaian_jenis, "Kerja Rumah") or _mark(rph.penilaian_jenis, "Homework"), bold=True)
    put(cell(19, 4), "Written Exercise" if is_en else "Latihan Bertulis")
    put(cell(19, 5), _mark(rph.penilaian_jenis, "Latihan") or _mark(rph.penilaian_jenis, "Written"), bold=True)
    put(cell(19, 6), "Practical" if is_en else "Amali")
    put(cell(19, 7), _mark(rph.penilaian_jenis, "Amali") or _mark(rph.penilaian_jenis, "Practical"), bold=True)

    # Row 20: Refleksi / Catatan | Kehadiran
    hmerge(20, 1, 3)
    hmerge(20, 4, 5)
    hmerge(20, 6, 7)
    put(cell(20, 0), "Reflection / Notes" if is_en else "Refleksi / Catatan", bold=True)
    refleksi_text = (
        ilmu_result.refleksi_tempatan_nyah_token or ilmu_result.refleksi_rasmi_guru_besar
        if ilmu_result
        else "\n\n"
    )
    put(cell(20, 1), refleksi_text)
    put(cell(20, 4), "Attendance" if is_en else "Kehadiran", bold=True, shade="EEF3FA")
    kehadiran_text = (
        f"{rph.kehadiran_hadir} / {rph.bil_murid}"
        if rph.kehadiran_hadir is not None
        else f"____ / {rph.bil_murid}"
    )
    put(cell(20, 6), kehadiran_text, bold=True)

    if ilmu_result and ilmu_result.latihan_pemulihan:
        doc.add_heading("LAMPIRAN: LATIHAN PEMULIHAN (ILMU SOVEREIGN)", level=2)
        for q in ilmu_result.latihan_pemulihan:
            doc.add_paragraph(f"{q.no}. [{q.jenis}] {q.soalan}")
            p_guide = doc.add_paragraph(f"   Panduan Guru: {q.panduan_guru}")
            if p_guide.runs:
                p_guide.runs[0].italic = True

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _pdf_escape(text: str) -> str:
    ascii_text = text.encode("latin-1", "replace").decode("latin-1")
    return ascii_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def export_rph_pdf(rph: BorangRPH, ilmu_result: IlmuRefineResponse | None = None) -> bytes:
    """Convert the exact 8-column .docx Borang RPH to an identical .pdf using LibreOffice, with fallback."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        docx_bytes = export_rph_docx(rph, ilmu_result)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            docx_path = tmp_dir / "borang_rph.docx"
            pdf_path = tmp_dir / "borang_rph.pdf"
            docx_path.write_bytes(docx_bytes)
            env = os.environ.copy()
            env["HOME"] = tmp
            res = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(docx_path)],
                capture_output=True,
                env=env,
                timeout=30,
            )
            if res.returncode == 0 and pdf_path.exists():
                return pdf_path.read_bytes()

    """Minimal, dependency-free A4 PDF fallback for Borang RPH."""
    lines: list[tuple[str, bool]] = [
        ("RANCANGAN PENGAJARAN HARIAN (e-RPH PINTAR)", True),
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
        else ""
    )
    lines.append((refleksi_text, False))
    kehadiran_text = (
        f"{rph.kehadiran_hadir} / {rph.bil_murid}"
        if rph.kehadiran_hadir is not None
        else f"____ / {rph.bil_murid}"
    )
    lines.append((f"Kehadiran: {kehadiran_text}", True))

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
