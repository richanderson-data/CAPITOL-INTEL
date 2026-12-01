"""Collect and normalize the 2021–2025 official House PTR archive."""

from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime
import gzip
import hashlib
from io import BytesIO
import json
from threading import Lock
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zipfile import ZipFile

from .argus_storage import DATA_LIMIT, data_bytes
from .db import DATA_DIR, RAW_DIR
from .vault import cached, inspect_pdf, save

START_YEAR = 2021
END_YEAR = 2025
ARCHIVE = DATA_DIR / "snapshots" / "2021-2025.json.gz"
BASE_URL = "https://disclosures-clerk.house.gov/public_disc"
MAX_PDF_SIZE = 32 * 1024 * 1024
WORKERS = 8


def archive_entries(*, cached_only=False):
    entries, indices = {}, []
    for year in range(START_YEAR, END_YEAR + 1):
        name = f"{year}FD"
        index_path = RAW_DIR / f"{name}.zip"
        index_url = f"{BASE_URL}/financial-pdfs/{name}.zip"
        data = index_path.read_bytes() if cached_only else cached(index_path, index_url)
        with ZipFile(BytesIO(data)) as archive:
            root = ElementTree.fromstring(archive.read(f"{name}.xml"))
        indices.append({"year": year, "url": index_url, "sha256": hashlib.sha256(data).hexdigest()})
        for record in root:
            if record.findtext("FilingType") != "P":
                continue
            fid = record.findtext("DocID", "").strip()
            if not fid.isascii() or not fid.isdigit() or record.findtext("Year") != str(year):
                raise ValueError(f"Invalid filing identifier or index year in {name}: {fid!r}")
            entry = {
                "filing_id": fid,
                "index_year": year,
                "name": " ".join(part.strip() for key in ("First", "Last", "Suffix") if (part := record.findtext(key))),
                "district": record.findtext("StateDst", "").strip(),
                "filed": datetime.strptime(record.findtext("FilingDate", ""), "%m/%d/%Y").date().isoformat(),
                "source_url": f"{BASE_URL}/ptr-pdfs/{year}/{fid}.pdf",
            }
            previous = entries.setdefault(fid, entry)
            if previous != entry:
                raise ValueError(f"Conflicting entries for filing {fid}")
    return sorted(entries.values(), key=lambda entry: (entry["filed"], entry["filing_id"]), reverse=True), indices


def pdf_path(entry):
    return RAW_DIR / f"house-{entry['index_year']}-{entry['filing_id']}.pdf"


def download(entries):
    available = DATA_LIMIT - data_bytes(DATA_DIR)
    lock = Lock()

    def fetch(entry):
        nonlocal available
        path = pdf_path(entry)
        if path.is_file():
            return "cached", None
        for attempt in range(3):
            try:
                request = Request(entry["source_url"], headers={"User-Agent": "CapitolIntel public House records archive"})
                with urlopen(request, timeout=20) as response:
                    data = response.read(MAX_PDF_SIZE + 1)
                if len(data) > MAX_PDF_SIZE:
                    return "unavailable", "PDF exceeds the size accepted by this import"
                if not data.startswith(b"%PDF-"):
                    return "unavailable", "Original URL did not return a PDF"
                with lock:
                    if path.is_file():
                        return "cached", None
                    if available < len(data):
                        return "unavailable", "Local data budget is full"
                    save(path, data)
                    available -= len(data)
                return "downloaded", None
            except HTTPError as error:
                if error.code not in {429, 500, 502, 503, 504} or attempt == 2:
                    return "unavailable", f"House Clerk returned HTTP {error.code}"
                retry_after = error.headers.get("Retry-After", "")
                sleep(min(60, int(retry_after)) if retry_after.isdigit() else 2 ** (attempt + 1))
            except (URLError, OSError) as error:
                if attempt == 2:
                    return "unavailable", f"Could not retrieve the original PDF: {error}"
                sleep(2 ** (attempt + 1))
        raise RuntimeError("Download retry loop did not return")

    counts, failed = Counter(), {}
    print(f"Fetching {len(entries):,} indexed reports with {WORKERS} workers", flush=True)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        tasks = {pool.submit(fetch, entry): entry for entry in entries}
        for number, future in enumerate(as_completed(tasks), 1):
            disposition, reason = future.result()
            counts[disposition] += 1
            if reason:
                failed[tasks[future]["filing_id"]] = reason
            if number % 100 == 0 or number == len(tasks):
                print(f"{number:,}/{len(tasks):,} checked · {dict(counts)}", flush=True)
    if failed:
        print("Unavailable sources:", dict(Counter(failed.values())), flush=True)
    return failed


def normalize(entries, indices, failed):
    cached = [entry for entry in entries if pdf_path(entry).is_file()]
    parsed = {}
    with ProcessPoolExecutor(max_workers=4) as pool:
        for number, entry in enumerate(pool.map(inspect_pdf, cached, chunksize=8), 1):
            parsed[entry["filing_id"]] = entry
            if number % 250 == 0 or number == len(cached):
                print(f"Normalized {number:,}/{len(cached):,} cached filings", flush=True)
    results = [parsed.get(entry["filing_id"]) or {**entry, "status": "Source unavailable",
               "reason": failed.get(entry["filing_id"], "Original PDF is not cached")} for entry in entries]
    return {"label": f"{START_YEAR}–{END_YEAR}", "start_year": START_YEAR, "end_year": END_YEAR,
            "indices": indices, "entries": results}


def main():
    parser = ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--download-only", action="store_true", help="Cache PDFs without replacing the searchable release")
    action.add_argument("--cached-only", action="store_true", help="Rebuild the release without network requests")
    args = parser.parse_args()
    entries, indices = archive_entries(cached_only=args.cached_only)
    failed = {} if args.cached_only else download(entries)
    if args.download_only:
        return
    release = normalize(entries, indices, failed)
    payload = json.dumps(release, ensure_ascii=False, separators=(",", ":")).encode()
    save(ARCHIVE, gzip.compress(payload, mtime=0))
    totals = Counter(entry["status"] for entry in release["entries"])
    trades = sum(len(entry.get("filing", {}).get("transactions", [])) for entry in release["entries"])
    print(f"{dict(totals)} · {trades:,} searchable rows · {ARCHIVE}", flush=True)


if __name__ == "__main__":
    main()
