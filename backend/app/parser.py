"""Strict parser for the House Clerk's text-based PTR template.

This parser deliberately rejects unsupported layouts. A missing or ambiguous row
must be reviewed instead of silently becoming a plausible-looking transaction.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import re


class ParseError(ValueError):
    """The source text cannot be safely normalized by this adapter."""


@dataclass
class Transaction:
    row_number: int
    owner_code: str | None
    asset_name: str
    asset_type_code: str
    ticker: str | None
    action: str
    trade_date: str
    notification_date: str
    amount_min_usd: int
    amount_max_usd: int | None
    description: str | None = None
    comments: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Filing:
    filing_id: str
    member_name: str
    state_district: str
    signed_date: str | None
    source_url: str
    source_sha256: str
    raw_filename: str
    transactions: list[Transaction]

    def to_dict(self) -> dict:
        return {**asdict(self), "transaction_count": len(self.transactions)}


ACTION_RE = re.compile(
    r"\b(?P<action>[PSE])(?:\s+\((?P<sale_type>partial|full)\))?\s+"
    r"(?P<trade>\d{2}/\d{2}/\d{4})\s+"
    r"(?P<notified>\d{2}/\d{2}/\d{4})\s+"
    r"\$(?P<lower>[\d,]+)\s*-\s*(?:\$(?P<upper>[\d,]+))?"
)
ASSET_TYPE_RE = re.compile(r"\[(?P<code>[A-Z]{2})\]$")
ASSET_CONTINUATION_RE = re.compile(r"^(?P<asset>[^$]*\[[A-Z]{2}\])(?:\s*(?P<amount>\$[\d,]+))?\s*(?:X)?$")
TABLE_HEADER = ("ID Owner Asset Transaction", "Type", "Date Notification", "Date", "Amount Cap.", "Gains >", "$200?")
LAYOUT_HEADER = ("id owner asset transaction date notification amount cap.", "type date gains >", "$200?")
LAYOUT_STATUS = re.compile(r"filing status:\s*(New|Amended)$", re.IGNORECASE)
LAYOUT_NOTE = re.compile(r"(subholding of|description|comments?|location):\s*(.*)", re.IGNORECASE)
FILING_STATUS_RE = re.compile(r"^F S:\s*(New|Amended)$")
TICKER_RE = re.compile(r"\((?P<ticker>[A-Z][A-Z.\-]{0,8})\)$", re.IGNORECASE)
OWNER_CODES = {"SP", "JT", "DC"}


def normalize_house_ptr_layout(text: str) -> str:
    """Convert the spatially extracted older template into the strict row format."""
    filing_ids = set(re.findall(r"^\s*Filing ID #(\d+)\s*$", text, re.MULTILINE))
    if len(filing_ids) != 1:
        raise ParseError("Missing or ambiguous filing ID in PDF text")
    member = _required(r"(?im)^Name:\s*([^\n]+)$", text, "member name")
    district = _required(r"(?im)^State/District:\s*([a-z]{2}\d{2})\s*$", text, "state/district").upper()
    layout = [line.rstrip() for line in text.splitlines() if line.strip()]
    lines = [" ".join(line.split()) for line in layout]
    headers = [i for i in range(len(lines)) if tuple(line.lower() for line in lines[i:i + 3]) == LAYOUT_HEADER]
    if not headers:
        raise ParseError("Unsupported House PTR table layout")
    result = [f"Filing ID #{next(iter(filing_ids))}", f"Name: {member}", f"State/District: {district}"]
    if signed := re.search(r"(?im)^\s*(Digitally Signed:[^\n]+)$", text):
        result.append(signed[1])
    result.append("$200?")
    row = None
    status = False
    note_prefixes = {"subholding of": "S O", "description": "D", "comment": "C", "comments": "C", "location": "L"}
    skipped = {position for header in headers for position in range(header, header + len(LAYOUT_HEADER))}
    end_found = False
    for i in range(headers[0] + len(LAYOUT_HEADER), len(lines)):
        line = lines[i]
        if i in skipped or re.fullmatch(r"Filing ID #\d+|Page \d+(?: of \d+)?", line, re.IGNORECASE):
            continue
        if line.lower().startswith(("* for the complete list", "asset class details", "initial public offerings", "certification and signature", "gfedcb i certify", "i certify")):
            end_found = True
            break
        match = ACTION_RE.search(line)
        if match and re.fullmatch(r"\s*(?:gfedcb?|[xX])?", line[match.end():]):
            if row is not None:
                raise ParseError("Previous transaction is missing a filing status")
            asset = re.sub(r"^\d{7,}\s+", "", line[:match.start()].strip())
            row = [asset, match[0].strip()]
            status = False
            continue
        if marker := LAYOUT_STATUS.fullmatch(line):
            if row is None:
                raise ParseError("Unexpected filing status")
            asset = re.sub(r"\[([a-z]{2})\]$", lambda m: m[0].upper(), row[0], flags=re.IGNORECASE)
            result.extend((f"{asset} {row[1]}", f"F S: {marker[1].title()}"))
            row = None
            status = True
            continue
        if row is not None:
            amount = re.search(r"\s{2,}(\$[\d,]+)$", layout[i])
            if amount and row[1].endswith("-"):
                row[1] += " " + amount[1]
                line = layout[i][:amount.start()].strip()
            if line:
                row[0] += " " + line
            continue
        if status and (note := LAYOUT_NOTE.fullmatch(line)):
            result.append(f"{note_prefixes[note[1].lower()]}: {note[2]}")
            continue
        if status and re.match(r"^(D|C|L|S O):", result[-1]):
            result[-1] += " " + line
            continue
        raise ParseError("Unrecognized text in historical transaction table")
    if row is not None or not end_found:
        raise ParseError("Incomplete historical transaction table")
    return "\n".join(result)


def _iso_date(value: str) -> str:
    return datetime.strptime(value, "%m/%d/%Y").date().isoformat()


def _required(pattern: str, text: str, field: str) -> str:
    match = re.search(pattern, text, re.MULTILINE)
    if not match:
        raise ParseError(f"Missing {field} in PDF text")
    return match.group(1).strip()


def _asset(value: str) -> tuple[str | None, str, str, str | None]:
    value = " ".join(value.split())
    parts = value.split(" ", 1)
    owner_code = parts[0] if parts[0] in OWNER_CODES else None
    if owner_code:
        value = parts[1] if len(parts) == 2 else ""
    code_match = ASSET_TYPE_RE.search(value)
    if not code_match:
        raise ParseError(f"Missing asset type code: {value!r}")
    code = code_match.group("code")
    value = value[: code_match.start()].strip()
    ticker_match = TICKER_RE.search(value)
    ticker = ticker_match.group("ticker").upper() if ticker_match else None
    if ticker_match:
        value = value[: ticker_match.start()].strip()
    if not value:
        raise ParseError("Empty asset name")
    return owner_code, value, code, ticker


def parse_house_ptr_text(
    text: str, *, source_url: str, source_sha256: str, raw_filename: str
) -> Filing:
    """Parse the digital PTR template, including repeated page headers.

    Other PDFs, especially scanned forms, are rejected pending a dedicated
    adapter and OCR review. Amounts remain disclosed ranges, never estimates.
    """
    text = text.replace("\x00", "").replace("\r", "")
    filing_id = _required(r"^Filing ID #(\d+)$", text, "filing ID")
    member_name = _required(r"^Name:\s*(.+)$", text, "member name")
    state_district = _required(r"^State/District:\s*(.+)$", text, "state/district")
    signed_match = re.search(r"^Digitally Signed:.*?,\s*(\d{2}/\d{2}/\d{4})$", text, re.MULTILINE)
    signed_date = _iso_date(signed_match.group(1)) if signed_match else None

    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    try:
        start = lines.index("$200?") + 1
    except ValueError as exc:
        raise ParseError("Unsupported House PTR table layout") from exc
    body = []
    i = start
    while i < len(lines):
        line = lines[i]
        if tuple(lines[i:i + len(TABLE_HEADER)]) == TABLE_HEADER:
            i += len(TABLE_HEADER)
            continue
        if line.startswith("* For the complete list") or line in {"I P O", "C S"} or line.startswith("I CERTIFY"):
            break
        if line != f"Filing ID #{filing_id}":
            body.append(line)
        i += 1
    if any("$200?" in line for line in body):
        raise ParseError("Unsupported continued table header")
    markers = sum(bool(FILING_STATUS_RE.fullmatch(line)) for line in lines)

    transactions: list[Transaction] = []
    pending_asset: list[str] = []
    note_field: str | None = None
    skip_continuation = False
    for position, line in enumerate(body):
        if skip_continuation:
            skip_continuation = False
            continue
        filing_status = FILING_STATUS_RE.fullmatch(line)
        if filing_status:
            note_field = None
            if filing_status[1] == "Amended" and transactions:
                previous = transactions[-1].comments
                transactions[-1].comments = f"{previous}\nFiling status: Amended" if previous else "Filing status: Amended"
            continue
        if line.startswith("S O: ") and transactions and not pending_asset:
            previous = transactions[-1].comments
            subholding = "Subholding: " + line.removeprefix("S O: ")
            transactions[-1].comments = f"{previous}\n{subholding}" if previous else subholding
            note_field = None
            continue
        note_match = re.match(r"^(D|C|L):\s*(.*)$", line)
        if note_match:
            note_field = {"D": "description", "C": "comments", "L": "location"}[note_match.group(1)]
            if note_field != "location" and transactions:
                previous = getattr(transactions[-1], note_field)
                value = note_match.group(2)
                setattr(transactions[-1], note_field, f"{previous}\n{value}" if previous else value)
            continue
        if note_field and line[0].islower() and transactions:
            if note_field != "location":
                current = getattr(transactions[-1], note_field) or ""
                setattr(transactions[-1], note_field, f"{current} {line}".strip())
            continue
        if transactions[-1:] and transactions[-1].amount_max_usd is None and re.fullmatch(r"\$[\d,]+", line):
            transactions[-1].amount_max_usd = int(line[1:].replace(",", ""))
            continue

        action_match = ACTION_RE.search(line)
        if not action_match:
            pending_asset.append(line)
            note_field = None
            continue
        if transactions[-1:] and transactions[-1].amount_max_usd is None:
            raise ParseError("Previous transaction has an incomplete amount range")
        asset_text = " ".join([*pending_asset, line[: action_match.start()]]).strip()
        continued_amount = None
        if not ASSET_TYPE_RE.search(asset_text) and position + 1 < len(body):
            continuation = ASSET_CONTINUATION_RE.fullmatch(body[position + 1])
            if continuation and not action_match.group("upper"):
                asset_text = f"{asset_text} {continuation['asset']}"
                continued_amount = continuation["amount"]
                skip_continuation = True
        owner_code, asset_name, asset_type_code, ticker = _asset(asset_text)
        lower = int(action_match.group("lower").replace(",", ""))
        upper_raw = action_match.group("upper") or continued_amount
        upper = int(upper_raw.replace("$", "").replace(",", "")) if upper_raw else None
        if upper is not None and upper < lower:
            raise ParseError("Amount range is reversed")
        transactions.append(
            Transaction(
                row_number=len(transactions) + 1,
                owner_code=owner_code,
                asset_name=asset_name,
                asset_type_code=asset_type_code,
                ticker=ticker,
                action={"P": "Purchase", "S": "Sale", "E": "Exchange"}[action_match.group("action")],
                trade_date=_iso_date(action_match.group("trade")),
                notification_date=_iso_date(action_match.group("notified")),
                amount_min_usd=lower,
                amount_max_usd=upper,
                comments=f"Sale type: {action_match['sale_type']}" if action_match["sale_type"] else None,
            )
        )
        pending_asset = []
        note_field = None

    if not transactions:
        raise ParseError("No transaction rows found")
    if markers != len(transactions):
        raise ParseError("Transaction status markers do not match the parsed rows")
    if any(tx.amount_max_usd is None for tx in transactions):
        raise ParseError("Incomplete amount range")
    if pending_asset:
        raise ParseError(f"Unparsed table text remains: {' '.join(pending_asset)!r}")
    return Filing(
        filing_id=filing_id,
        member_name=member_name,
        state_district=state_district,
        signed_date=signed_date,
        source_url=source_url,
        source_sha256=source_sha256,
        raw_filename=raw_filename,
        transactions=transactions,
    )
