"""Build the July 2025 archive from the Clerk's annual index and official PDFs."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .db import RAW_DIR, ROOT
from .parser import ParseError, normalize_house_ptr_layout, parse_house_ptr_text

INDEX_URL = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/2025FD.zip"
ARCHIVE = ROOT / "data/snapshots/2025-07.json"


def save(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(data)
    Path(file.name).replace(path)


def cached(path: Path, url: str) -> bytes:
    if not path.exists():
        with urlopen(url, timeout=45) as response:
            data = response.read()
        if path.suffix == ".pdf" and not data.startswith(b"%PDF-"):
            raise ValueError("Source did not return a PDF")
        save(path, data)
    return path.read_bytes()


def inspect_pdf(entry: dict) -> dict:
    fid = entry["filing_id"]
    filename = f"house-{entry.get('index_year', 2025)}-{fid}.pdf"
    try:
        data = cached(RAW_DIR / filename, entry["source_url"])
        digest = hashlib.sha256(data).hexdigest()
        entry["sha256"] = digest
        entry["raw_filename"] = filename
        doc = PdfReader(BytesIO(data))
        text = "\n".join(page.extract_text() or "" for page in doc.pages).replace("\x00", "")
        if not text.strip():
            raise ParseError("Scanned PDF requires transcription")
        if entry.get("index_year", 2025) in {2021, 2022} and not any(
            line == f"Filing ID #{fid}" for line in text.splitlines()
        ):
            layout = "\n".join(page.extract_text(extraction_mode="layout") or "" for page in doc.pages)
            text = normalize_house_ptr_layout(layout)
        filing = parse_house_ptr_text(text, source_url=entry["source_url"],
                                      source_sha256=digest, raw_filename=filename)
        if filing.filing_id != fid or filing.state_district != entry["district"]:
            raise ParseError("PDF and index identifiers differ")
        if any(max(tx.trade_date, tx.notification_date)[:4] > entry["filed"][:4] for tx in filing.transactions):
            raise ParseError("Transaction or notification year follows the filing year")
        entry.update(status="Imported", filing=filing.to_dict())
    except (OSError, ValueError, PdfReadError) as exc:
        entry.update(status="Needs review", reason=str(exc).split(": '")[0][:140])
    return entry


def main():
    index = cached(RAW_DIR / "2025FD.zip", INDEX_URL)
    with ZipFile(BytesIO(index)) as archive:
        records = ElementTree.fromstring(archive.read("2025FD.xml"))
    entries = []
    for record in records:
        if record.findtext("FilingType") != "P":
            continue
        date = datetime.strptime(record.findtext("FilingDate"), "%m/%d/%Y").date()
        if (date.year, date.month) != (2025, 7):
            continue
        fid = record.findtext("DocID")
        if not fid or not fid.isdigit():
            raise ValueError("Invalid document identifier")
        name = " ".join(filter(None, (record.findtext(k) for k in ("First", "Last", "Suffix"))))
        entries.append(dict(filing_id=fid, name=name, district=record.findtext("StateDst"),
                            filed=date.isoformat(),
                            source_url=f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2025/{fid}.pdf"))
    if not entries or len({e["filing_id"] for e in entries}) != len(entries):
        raise ValueError("Index has missing or duplicate records")
    with ThreadPoolExecutor(max_workers=3) as pool:
        entries = list(pool.map(inspect_pdf, sorted(entries, key=lambda e: (e["filed"], e["filing_id"]), reverse=True)))
    snapshot = dict(month="2025-07", index_url=INDEX_URL, index_sha256=hashlib.sha256(index).hexdigest(), entries=entries)
    save(ARCHIVE, (json.dumps(snapshot, indent=2) + "\n").encode())
    print(len(entries), "indexed;", sum(e["status"] == "Imported" for e in entries), "imported")


if __name__ == "__main__":
    main()
