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

    is_en = rph.subjek.strip().lower() in ("bahasa inggeris", "english")
    is_jawi = rph.subjek.strip().lower() == "pendidikan islam"

    def tr(bm: str, en: str, jawi: str) -> str:
        return jawi if is_jawi else (en if is_en else bm)

    def put(cell, text: str, bold: bool = False, size: int = 8, shade: str | None = None) -> None:
        cell.text = ""
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(1)
        if is_jawi:
            pPr = p._p.get_or_add_pPr()
            bidi = OxmlElement("w:bidi")
            pPr.append(bidi)
        run = p.add_run(text)
        run.bold = bold
        pt_size = size
        run.font.size = Pt(pt_size)
        if is_jawi:
            run.font.name = "DejaVu Sans"
            rPr = run._r.get_or_add_rPr()
            rFonts = OxmlElement("w:rFonts")
            rFonts.set(qn("w:ascii"), "DejaVu Sans")
            rFonts.set(qn("w:hAnsi"), "DejaVu Sans")
            rFonts.set(qn("w:cs"), "DejaVu Sans")
            rPr.append(rFonts)
            szCs = OxmlElement("w:szCs")
            szCs.set(qn("w:val"), str(pt_size * 2))
            rPr.append(szCs)
            rtl_el = OxmlElement("w:rtl")
            rPr.append(rtl_el)
        if shade:
            _shade_cell(cell, shade)

    # 8-column grid matching the Malaysian school Borang RPH template 1:1
    table = doc.add_table(rows=21, cols=8)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    if is_jawi:
        tblPr = table._tbl.tblPr
        if tblPr is not None:
            tblPr.append(OxmlElement("w:bidiVisual"))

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

    # Row 0 & 1: Subject & Unit/Tajuk banners
    hmerge(0, 0, 7)
    subj_banner = "ڤنديديقن إسلام" if is_jawi else rph.subjek.upper()
    put(cell(0, 0), subj_banner, bold=True, size=11, shade="D9E2F3")
    hmerge(1, 0, 7)
    unit_banner = f"{rph.tema} : {rph.tajuk}" if is_jawi else f"{rph.tema.upper()} : {rph.tajuk.upper()}"
    put(cell(1, 0), unit_banner, bold=True, size=9, shade="EEF3FA")

    # Row 2: Darjah / Tahun | Kelas | Masa | MasaVal | Mod Pembelajaran
    put(cell(2, 0), tr("Darjah / Tahun", "Year / Class", "درجه / تاهون"), bold=True)
    tahun_map_jawi = {"Tahun 1": "تاهون ١", "Tahun 2": "تاهون ٢", "Tahun 3": "تاهون ٣", "Tahun 4": "تاهون ٤", "Tahun 5": "تاهون ٥", "Tahun 6": "تاهون ٦"}
    tahun_disp = tahun_map_jawi.get(rph.tingkatan_tahun, rph.tingkatan_tahun) if is_jawi else rph.tingkatan_tahun
    put(cell(2, 1), f"{tahun_disp} ({rph.kelas})")
    put(cell(2, 2), tr("Masa", "Time", "ماس"), bold=True)
    put(cell(2, 3), rph.masa)
    hmerge(2, 4, 7)
    put(cell(2, 4), tr("Mod Pembelajaran", "Learning Mode", "مود ڤمبلاجرن"), bold=True, shade="EEF3FA")

    # Row 3: Hari | HariVal | Tarikh | TarikhVal | Perbincangan / TMK
    put(cell(3, 0), tr("Hari", "Day", "هاري"), bold=True)
    put(cell(3, 1), rph.hari)
    put(cell(3, 2), tr("Tarikh", "Date", "تاريخ"), bold=True)
    put(cell(3, 3), rph.tarikh)
    put(cell(3, 4), tr("Perbincangan", "Discussion", "ڤربينچڠن"))
    put(cell(3, 5), _mark(rph.mod_pembelajaran, "Perbincangan") or _mark(rph.mod_pembelajaran, "Discussion") or _mark(rph.mod_pembelajaran, "ڤربينچڠن"), bold=True)
    put(cell(3, 6), tr("TMK", "ICT", "TMK"))
    put(cell(3, 7), _mark(rph.mod_pembelajaran, "TMK") or _mark(rph.mod_pembelajaran, "ICT"), bold=True)

    # Rows 4-5: Standard Kandungan | Kerja Kumpulan / iThink / Luar bilik darjah / KBAT
    vmerge(4, 5, 0)
    vmerge(4, 5, 1, 3)
    put(cell(4, 0), tr("Standard Kandungan", "Content Standard", "ستندرد كاندوڠن"), bold=True)
    put(cell(4, 1), f"{rph.sk_kod}  {rph.sk_teks}")
    put(cell(4, 4), tr("Kerja Kumpulan", "Group Work", "كرجا كومڤولن"))
    put(cell(4, 5), _mark(rph.mod_pembelajaran, "Kerja Kumpulan") or _mark(rph.mod_pembelajaran, "Group") or _mark(rph.mod_pembelajaran, "كرجا كومڤولن"), bold=True)
    put(cell(4, 6), "iThink")
    put(cell(4, 7), _mark(rph.mod_pembelajaran, "iThink"), bold=True)
    put(cell(5, 4), tr("Luar bilik darjah", "Outdoor Learning", "لوار بيليق درجه"))
    put(cell(5, 5), _mark(rph.mod_pembelajaran, "Luar") or _mark(rph.mod_pembelajaran, "Outdoor") or _mark(rph.mod_pembelajaran, "لوار"), bold=True)
    put(cell(5, 6), tr("KBAT", "HOTS", "KBAT"))
    put(cell(5, 7), _mark(rph.mod_pembelajaran, "KBAT") or _mark(rph.mod_pembelajaran, "HOTS"), bold=True)

    # Rows 6-7: Standard Pembelajaran | Lain-lain / PAK 21 (6K)
    vmerge(6, 7, 0)
    vmerge(6, 7, 1, 3)
    put(cell(6, 0), tr("Standard Pembelajaran", "Learning Standard", "ستندرد ڤمبلاجرن"), bold=True)
    sp_raw = (
        rph.sp_teks
        if rph.sp_teks.startswith(("Murid boleh:", "Pupils can:", "موريد بوليه:"))
        else f"{rph.sp_kod}  {rph.sp_teks}"
    )
    sp_display = re.sub(r"\s+(\((?:i|ii|iii|iv|v|vi|vii|viii)\))\s*", r"\n\1 ", sp_raw)
    put(cell(6, 1), sp_display)
    hmerge(6, 4, 7)
    put(cell(6, 4), tr("Lain-lain :", "Others :", "لاءين٢ :"))
    hmerge(7, 4, 7)
    put(cell(7, 4), tr("Pembelajaran Abad ke 21 (6K)", "21st Century Skills (6C)", "ڤمبلاجرن ابد ك-21 (6K)"), bold=True, shade="EEF3FA")

    # Rows 8-10: Objektif Pembelajaran | 6K grid
    vmerge(8, 10, 0)
    vmerge(8, 10, 1, 3)
    put(cell(8, 0), tr("Objektif Pembelajaran", "Learning Objectives", "اوبجيكتيف ڤمبلاجرن"), bold=True)
    obj_intro = tr(
        "Pada akhir pengajaran dan pembelajaran, murid dapat:\n",
        "By the end of the lesson, pupils will be able to:\n",
        "ڤد اخير ڤڠاجرن دان ڤمبلاجرن، موريد داڤت:\n",
    )
    put(
        cell(8, 1),
        obj_intro + "\n".join(f"• {x}" for x in rph.objektif_pembelajaran),
    )
    put(cell(8, 4), tr("Komunikasi", "Communication", "كومونيكاسي"))
    put(cell(8, 5), _mark(rph.pak21_6k, "Komunikasi") or _mark(rph.pak21_6k, "Communication") or _mark(rph.pak21_6k, "كومونيكاسي"), bold=True)
    put(cell(8, 6), tr("Kreativiti", "Creativity", "كرياتيۏيتي"))
    put(cell(8, 7), _mark(rph.pak21_6k, "Kreativiti") or _mark(rph.pak21_6k, "Creativity") or _mark(rph.pak21_6k, "كرياتيۏيتي"), bold=True)
    put(cell(9, 4), tr("Kolaborasi", "Collaboration", "كولابوراسي"))
    put(cell(9, 5), _mark(rph.pak21_6k, "Kolaborasi") or _mark(rph.pak21_6k, "Collaboration") or _mark(rph.pak21_6k, "كولابوراسي"), bold=True)
    put(cell(9, 6), tr("Kritis", "Critical Thinking", "كريتيس"))
    put(cell(9, 7), _mark(rph.pak21_6k, "Kritis") or _mark(rph.pak21_6k, "Critical") or _mark(rph.pak21_6k, "كريتيس"), bold=True)
    put(cell(10, 4), tr("Kewarganegaraan", "Citizenship", "كوارڬانڬاراءن"))
    put(cell(10, 5), _mark(rph.pak21_6k, "Kewarganegaraan") or _mark(rph.pak21_6k, "Citizenship") or _mark(rph.pak21_6k, "كوارڬانڬاراءن"), bold=True)
    put(cell(10, 6), tr("Karakter", "Character", "كاركتر"))
    put(cell(10, 7), _mark(rph.pak21_6k, "Karakter") or _mark(rph.pak21_6k, "Character") or _mark(rph.pak21_6k, "كاركتر"), bold=True)

    # Rows 11-14: Kriteria Kejayaan | PAK 21 (1N-Nilai Murni) & Strategi PAK 21
    vmerge(11, 14, 0)
    vmerge(11, 14, 1, 3)
    put(cell(11, 0), tr("Kriteria Kejayaan", "Success Criteria", "كريتيريا كجاياءن"), bold=True)
    kk_intro = tr("Murid berjaya jika dapat:\n", "Pupils will succeed if they can:\n", "موريد برجاي جك داڤت:\n")
    put(
        cell(11, 1),
        kk_intro + "\n".join(f"• {x}" for x in rph.kriteria_kejayaan),
    )
    hmerge(11, 4, 7)
    put(cell(11, 4), tr("PAK 21 (1N-Nilai Murni)", "21st Century (Moral Values)", "PAK 21 (1N - نيلاي مورني)"), bold=True, shade="EEF3FA")
    hmerge(12, 4, 7)
    put(cell(12, 4), "\n".join(rph.nilai_murni))
    hmerge(13, 4, 7)
    put(cell(13, 4), tr("Strategi PAK 21", "21st Century Strategy", "ستراتيڬي PAK 21"), bold=True, shade="EEF3FA")
    hmerge(14, 4, 7)
    put(cell(14, 4), "\n".join(rph.strategi_pak21))

    # Rows 15-17: Aktiviti PdPc | EMK & Penilaian header
    vmerge(15, 17, 0)
    vmerge(15, 17, 1, 3)
    put(cell(15, 0), tr("Aktiviti PdPc", "Teaching & Learning Activities", "اكتيۏيتي PdPc"), bold=True)
    lbl_pre = tr("Set Induksi:", "Set Induction:", "سيت ايندوكسي:")
    lbl_mid = tr("Langkah 1 & 2 (Perkembangan):", "Steps 1 & 2 (Development):", "لڠكه ١ & ٢ (ڤركمبڠن):")
    lbl_end = tr("Penutup:", "Closure:", "ڤنوتوڤ:")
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
    put(cell(15, 4), tr("EMK (Elemen Merentas Kurikulum)", "Cross-Curricular Elements (EMK)", "EMK (ايليمن مرنتس كوريكولوم)"), bold=True, shade="EEF3FA")
    hmerge(16, 4, 7)
    put(cell(16, 4), "\n".join(rph.emk))
    hmerge(17, 4, 7)
    put(cell(17, 4), tr("Penilaian", "Assessment", "ڤنيلاين"), bold=True, shade="EEF3FA")

    # Rows 18-19: Media Bantu Mengajar | Penilaian checklist
    vmerge(18, 19, 0)
    put(cell(18, 0), tr("Media Bantu Mengajar", "Teaching Aids", "باهن بنتو مڠاجر"), bold=True)
    put(cell(18, 1), tr("Buku Teks", "Textbook", "بوكو تيكس"))
    put(cell(18, 2), _mark(rph.bbm, "Buku Teks") or _mark(rph.bbm, "Textbook") or _mark(rph.bbm, "بوكو تيكس") or "/", bold=True)
    put(cell(18, 3), tr("Laman Web", "Website", "لامن ويب"))
    put(cell(19, 1), tr("CD Interaktif", "Interactive CD", "CD اينترأكتيف"))
    put(cell(19, 2), _mark(rph.bbm, "CD"), bold=True)
    other_bbm = [b for b in rph.bbm if "buku teks" not in b.lower() and "textbook" not in b.lower() and "بوكو تيكس" not in b]
    other_lbl = tr("Lain-Lain: ", "Others: ", "لاءين٢: ")
    put(cell(19, 3), other_lbl + (", ".join(other_bbm[:2]) if other_bbm else ""))

    put(cell(18, 4), tr("PBD (Pemerhatian)", "PBD (Observation)", "PBD (ڤمرهاتين)"))
    put(cell(18, 5), _mark(rph.penilaian_jenis, "PBD") or "/", bold=True)
    put(cell(18, 6), tr("Kerja Rumah", "Homework", "كرجا رومه"))
    put(cell(18, 7), _mark(rph.penilaian_jenis, "Kerja Rumah") or _mark(rph.penilaian_jenis, "Homework") or _mark(rph.penilaian_jenis, "كرجا رومه"), bold=True)
    put(cell(19, 4), tr("Latihan Bertulis", "Written Exercise", "لاتيهن برتوليس"))
    put(cell(19, 5), _mark(rph.penilaian_jenis, "Latihan") or _mark(rph.penilaian_jenis, "Written") or _mark(rph.penilaian_jenis, "لاتيهن"), bold=True)
    put(cell(19, 6), tr("Amali", "Practical", "عملي"))
    put(cell(19, 7), _mark(rph.penilaian_jenis, "Amali") or _mark(rph.penilaian_jenis, "Practical") or _mark(rph.penilaian_jenis, "عملي"), bold=True)

    # Row 20: Refleksi / Catatan | Kehadiran
    hmerge(20, 1, 3)
    hmerge(20, 4, 5)
    hmerge(20, 6, 7)
    put(cell(20, 0), tr("Refleksi / Catatan", "Reflection / Notes", "ريفليكسي / چاتتن"), bold=True)
    refleksi_text = (
        ilmu_result.refleksi_tempatan_nyah_token or ilmu_result.refleksi_rasmi_guru_besar
        if ilmu_result
        else "\n\n"
    )
    put(cell(20, 1), refleksi_text)
    put(cell(20, 4), tr("Kehadiran", "Attendance", "كحضيرن"), bold=True, shade="EEF3FA")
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
            env["XDG_CONFIG_HOME"] = tmp
            env["XDG_CACHE_HOME"] = tmp
            profile_uri = (tmp_dir / "lo_profile").as_uri()
            res = subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation={profile_uri}",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp,
                    str(docx_path),
                ],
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
