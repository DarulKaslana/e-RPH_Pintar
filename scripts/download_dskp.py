from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.dskp_rag import DSKPRAGStore  # noqa: E402

BASE_URL = "https://bpk.moe.gov.my"
DSKP_DIR = ROOT / "data" / "dskp"

YEAR_SLUGS = {
    1: "kssr-tahun-1",
    2: "kssr-tahun-2",
    3: "kssr-tahun-3",
    4: "kssr-tahun-3-1",
    5: "kssr-tahun-5",
    6: "kssr-tahun-6",
}

SKIP_KEYWORDS = (
    "sjk", "sjkc", "sjkt", "skj", "pkhas", "-mp-", "ketidakupayaan", "masalah-pembelajaran",
    "suaian", "bahasa-cina", "bahasa-tamil", "bahasa-iban", "bahasa-kadazandusun",
    "bahasa-semai", "bahasa-perancis", "bahasa-jepun", "bahasa-jerman", "bahasa-korea",
    "kemahiran-hidup-asas", "pengurusan-diri", "asas-3m", "versi-english",
)


def match_dataset_subject(slug: str) -> str | None:
    s = slug.lower()
    if any(bad in s for bad in SKIP_KEYWORDS):
        return None
    if "bahasa-melayu" in s or "-bm-" in s:
        return "Bahasa Melayu"
    if "bahasa-inggeris" in s or "-bi-" in s or "english" in s:
        return "Bahasa Inggeris"
    if "matematik" in s:
        return "Matematik"
    if "sains" in s:
        return "Sains"
    if "sejarah" in s:
        return "Sejarah"
    if "reka-bentuk" in s or "-rbt-" in s:
        return "Reka Bentuk dan Teknologi"
    if "pendidikan-islam" in s:
        return "Pendidikan Islam"
    if "pendidikan-moral" in s:
        return "Pendidikan Moral"
    if "pendidikan-jasmani" in s or "pjpk" in s:
        return "Pendidikan Jasmani dan Kesihatan"
    if "pendidikan-kesenian" in s or "pendidikan-muzik" in s or "pendidikan-seni-visual" in s:
        return "Pendidikan Kesenian"
    if "bahasa-arab" in s:
        return "Bahasa Arab"
    if "teknologi-maklumat" in s or "-tmk-" in s:
        return "Teknologi Maklumat dan Komunikasi"
    return None


def collect_file_urls(client: httpx.Client, slug: str) -> list[str]:
    seen_pages: set[str] = set()
    to_visit = [f"{BASE_URL}/kurikulum/kssr/{slug}"]
    file_urls: list[str] = []
    seen_files: set[str] = set()

    while to_visit:
        url = to_visit.pop(0)
        if url in seen_pages:
            continue
        seen_pages.add(url)
        resp = client.get(url, follow_redirects=True)
        if resp.status_code != 200:
            continue
        hrefs = re.findall(r'href=["\']([^"\']+)["\']', resp.text)
        for h in hrefs:
            abs_u = urljoin(BASE_URL, h)
            if f"/kurikulum/kssr/{slug}/" in abs_u and abs_u.endswith("/file"):
                if abs_u not in seen_files:
                    seen_files.add(abs_u)
                    file_urls.append(abs_u)
            elif f"/kurikulum/kssr/{slug}" in abs_u and "start=" in abs_u and abs_u not in seen_pages:
                to_visit.append(abs_u)
    return file_urls


def download_and_ingest() -> None:
    rag = DSKPRAGStore()
    total_files = 0
    total_chunks = 0

    with httpx.Client(timeout=60.0, headers={"User-Agent": "Mozilla/5.0"}) as client:
        for yr, slug in YEAR_SLUGS.items():
            tingkatan_tahun = f"Tahun {yr}"
            yr_dir = DSKP_DIR / f"tahun_{yr}"
            yr_dir.mkdir(parents=True, exist_ok=True)
            print(f"\n=== {tingkatan_tahun} ({slug}) ===", flush=True)

            urls = collect_file_urls(client, slug)
            for u in urls:
                item_slug = u.rstrip("/").split("/")[-2]
                subjek = match_dataset_subject(item_slug)
                if not subjek:
                    continue
                dest = yr_dir / f"{item_slug}.pdf"
                if not dest.exists() or dest.stat().st_size < 10_000:
                    try:
                        r = client.get(u, follow_redirects=True)
                        if r.status_code == 200 and r.content[:5] == b"%PDF-":
                            dest.write_bytes(r.content)
                            print(f"  [DL] {dest.name} ({len(r.content)/1024:.0f} KB) -> {subjek}", flush=True)
                        else:
                            print(f"  [SKIP] Bukan PDF sah: {item_slug} (HTTP {r.status_code})", flush=True)
                            continue
                    except Exception as exc:
                        print(f"  [ERR] {item_slug}: {exc}", flush=True)
                        continue
                else:
                    print(f"  [EXISTS] {dest.name}", flush=True)

                try:
                    added = rag.ingest_pdf(
                        dest, subjek=subjek, tingkatan_tahun=tingkatan_tahun, kurikulum="KSSR"
                    )
                    total_files += 1
                    total_chunks += added
                    print(f"    -> Indexed {added} DSKP standard(s)", flush=True)
                except Exception as exc:
                    print(f"    [ERR] ingest {dest.name}: {exc}", flush=True)

    print(f"\nSelesai! {total_files} fail DSKP diproses ({total_chunks} standard baharu; jumlah dskp={rag.count()}).", flush=True)


if __name__ == "__main__":
    download_and_ingest()
