from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.dskp_rag import DSKPRAGStore  # noqa: E402

BASE_SITE = "https://sites.google.com/moe-dl.edu.my/buku-teks-digital-sklr"
TEXTBOOK_DIR = ROOT / "data" / "textbooks"


def infer_subject(path_or_name: str) -> str:
    lower = path_or_name.lower()
    if "sains" in lower or "science" in lower:
        return "Sains"
    if "matematik" in lower or "math" in lower:
        return "Matematik"
    if "bahasa_melayu" in lower or "bahasa melayu" in lower or "bm" in lower:
        return "Bahasa Melayu"
    if "bahasa_inggeris" in lower or "english" in lower or "inggeris" in lower or "supermind" in lower or "super minds" in lower or "get smart" in lower or "academy stars" in lower:
        return "Bahasa Inggeris"
    if "sejarah" in lower:
        return "Sejarah"
    if "rbt" in lower or "reka bentuk" in lower or "reka_bentuk" in lower:
        return "Reka Bentuk dan Teknologi"
    if "pendidikan islam" in lower or "islam" in lower or "jawi" in lower:
        return "Pendidikan Islam"
    if "moral" in lower:
        return "Pendidikan Moral"
    if "kesihatan" in lower or "jasmani" in lower or "pjpk" in lower:
        return "Pendidikan Jasmani dan Kesihatan"
    if "muzik" in lower or "seni" in lower or "psv" in lower:
        return "Pendidikan Kesenian"
    if "arab" in lower:
        return "Bahasa Arab"
    return "Umum"


def extract_drive_ids(html: str) -> list[str]:
    ids = re.findall(r"https://drive\.google\.com/file/d/([A-Za-z0-9_-]+)", html)
    # Preserve order while deduplicating
    seen: set[str] = set()
    unique: list[str] = []
    for fid in ids:
        if fid not in seen:
            seen.add(fid)
            unique.append(fid)
    return unique


def _parse_filename_from_cd(cd: str | None, fallback: str) -> str:
    if not cd:
        return fallback
    m_utf8 = re.search(r"filename\*=UTF-8''([^;\r\n]+)", cd, re.IGNORECASE)
    if m_utf8:
        return unquote(m_utf8.group(1)).strip().strip('"')
    m_plain = re.search(r'filename="?([^";\r\n]+)"?', cd, re.IGNORECASE)
    if m_plain:
        return m_plain.group(1).strip()
    return fallback


def download_drive_pdf(client: httpx.Client, file_id: str, dest_dir: Path, year_num: int) -> Path | None:
    url = f"https://drive.google.com/uc?export=download&id={file_id}&confirm=t"
    with client.stream("GET", url, follow_redirects=True) as resp:
        ctype = resp.headers.get("content-type", "").lower()
        cd = resp.headers.get("content-disposition")
        # If Google Drive returned an HTML confirm page instead of the PDF, extract confirm link
        if "text/html" in ctype and not cd:
            body = resp.read().decode("utf-8", errors="ignore")
            m = re.search(r'href="(/uc\?export=download[^"]+)"', body)
            if not m:
                m_uuid = re.search(r'name="uuid"\s+value="([^"]+)"', body)
                if m_uuid:
                    confirm_url = (
                        f"https://drive.usercontent.google.com/download?id={file_id}"
                        f"&export=download&confirm=t&uuid={m_uuid.group(1)}"
                    )
                else:
                    return None
            else:
                confirm_url = "https://drive.google.com" + m.group(1).replace("&amp;", "&")
            with client.stream("GET", confirm_url, follow_redirects=True) as resp2:
                return _save_stream(resp2, dest_dir, file_id, year_num)
        return _save_stream(resp, dest_dir, file_id, year_num)


def _save_stream(resp: httpx.Response, dest_dir: Path, file_id: str, year_num: int) -> Path | None:
    cd = resp.headers.get("content-disposition")
    ctype = resp.headers.get("content-type", "").lower()
    if "text/html" in ctype and not cd:
        return None
    filename = _parse_filename_from_cd(cd, f"tahun_{year_num}_{file_id}.pdf")
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    # Skip Matematik Tahun 4 as requested
    if year_num == 4 and ("matematik" in filename.lower() or "math" in filename.lower()):
        print(f"  [SKIP] Matematik Tahun 4 dikecualikan: {filename}")
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / filename
    if out_path.exists() and out_path.stat().st_size > 10_000:
        print(f"  [EXISTS] {out_path.name}")
        return out_path
    with out_path.open("wb") as f:
        for chunk in resp.iter_bytes(chunk_size=65536):
            f.write(chunk)
    # Verify PDF magic header
    with out_path.open("rb") as f:
        header = f.read(5)
    if header != b"%PDF-":
        out_path.unlink(missing_ok=True)
        print(f"  [WARN] Bukan PDF sah (header={header!r}): {filename}")
        return None
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"  [OK] {out_path.name} ({size_mb:.1f} MB)")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Download & index MOE Tahun 1-6 PDF textbooks")
    parser.add_argument("--years", nargs="+", type=int, default=[1, 2, 3, 4, 5, 6])
    parser.add_argument("--index-only", action="store_true", help="Only index already-downloaded PDFs")
    args = parser.parse_args()

    rag = DSKPRAGStore()
    total_pdfs = 0
    total_chunks = 0

    with httpx.Client(timeout=60.0, headers={"User-Agent": "Mozilla/5.0"}) as client:
        for yr in args.years:
            yr_dir = TEXTBOOK_DIR / f"tahun_{yr}"
            tingkatan_tahun = f"Tahun {yr}"
            if not args.index_only:
                page_url = f"{BASE_SITE}/buku-teks-tahun-{yr}"
                print(f"\n=== Memuat halaman {tingkatan_tahun}: {page_url} ===")
                resp = client.get(page_url, follow_redirects=True)
                if resp.status_code != 200:
                    print(f"  [ERR] HTTP {resp.status_code}")
                    continue
                drive_ids = extract_drive_ids(resp.text)
                print(f"  Ditemui {len(drive_ids)} pautan Google Drive.")
                for fid in drive_ids:
                    try:
                        download_drive_pdf(client, fid, yr_dir, yr)
                    except Exception as exc:
                        print(f"  [ERR] Gagal muat turun {fid}: {exc}")

            if yr_dir.exists():
                for pdf_file in sorted(yr_dir.rglob("*.pdf")):
                    subjek = infer_subject(str(pdf_file))
                    try:
                        added = rag.ingest_textbook_pdf(
                            pdf_file,
                            subjek=subjek,
                            tingkatan_tahun=tingkatan_tahun,
                            source_name=pdf_file.name,
                        )
                        total_pdfs += 1
                        total_chunks += added
                        print(f"  [INDEXED] {pdf_file.name} -> {subjek} ({tingkatan_tahun}): {added} bahagian", flush=True)
                    except Exception as exc:
                        print(f"  [ERR] Gagal indeks {pdf_file.name}: {exc}", flush=True)

    print(f"\nSelesai! {total_pdfs} PDF diindeks ({total_chunks} bahagian baharu; jumlah={rag.textbook_count()}).")


if __name__ == "__main__":
    main()
