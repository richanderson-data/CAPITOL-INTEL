"""Download verified House PTRs, normalize their rows, and refresh the demo snapshot."""

from __future__ import annotations

import hashlib
from pathlib import Path
import urllib.request

from pypdf import PdfReader

from .db import DEFAULT_DB_PATH, RAW_DIR, SNAPSHOT_PATH, connect, export_snapshot, init_schema, replace_filing
from .parser import ParseError, parse_house_ptr_text


SOURCES = (
    {
        "filing_id": "20030630",
        "url": "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2025/20030630.pdf",
        "sha256": "d5e5acfb93b1e3fc8720212a4159927526039b57155f3e5a1a23ea297a4b79b6",
    },
    {
        "filing_id": "20030711",
        "url": "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2025/20030711.pdf",
        "sha256": "1410096be0e3c444643f0dd4f3d0a0d62142435ae5772f49e7754bcb5d929d71",
    },
)


def import_source(source: dict, *, raw_dir: Path = RAW_DIR):
    filename = f"house-2025-{source['filing_id']}.pdf"
    path = raw_dir / filename
    if not path.exists():
        raw_dir.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(source["url"], headers={"User-Agent": "CAPITOL-INTEL research prototype"})
        with urllib.request.urlopen(request, timeout=30) as response:
            content = response.read()
        path.write_bytes(content)
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if digest != source["sha256"]:
        raise ParseError(f"Source checksum changed for filing {source['filing_id']}; manual review required")
    reader = PdfReader(path)
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    return parse_house_ptr_text(
        text, source_url=source["url"], source_sha256=digest, raw_filename=filename
    )


def main() -> None:
    filings = [import_source(source) for source in SOURCES]
    with connect(DEFAULT_DB_PATH) as db:
        init_schema(db)
        for filing in filings:
            replace_filing(db, filing)
        export_snapshot(db, SNAPSHOT_PATH)
    for filing in filings:
        print(f"Imported filing {filing.filing_id}: {len(filing.transactions)} rows from verified PDF")


if __name__ == "__main__":
    main()
