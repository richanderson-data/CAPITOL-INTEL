"""Persistent THREAD investigations, pinned evidence and researcher-assigned connections."""

from datetime import date as calendar_date, datetime, timezone
from pathlib import Path
import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, HttpUrl, StringConstraints, field_validator, model_validator

from .argus_storage import decode_packet, encode_packet, has_room
from .db import connect

router = APIRouter(prefix="/api/thread", tags=["THREAD"])
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)]
FilingId = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,16}$")]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class FilingReference(BaseModel):
    filing_id: FilingId
    row: int = Field(ge=1)
    sha256: Digest | None = None


class Pin(BaseModel):
    id: UUID
    kind: Literal["hypothesis", "note", "filing", "article", "photo"]
    title: Title
    body: str = Field(default="", max_length=6000)
    source: ShortText = ""
    date: calendar_date | None = None
    url: HttpUrl | None = None
    image: str | None = Field(default=None, max_length=450_000)
    filing: FilingReference | None = None
    argus_note: UUID | None = None
    x: float = Field(ge=0, le=10_000)
    y: float = Field(ge=0, le=10_000)

    @field_validator("image")
    @classmethod
    def raster_image(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if re.fullmatch(r"/members/[a-z][0-9]{6}\.jpg", value) or re.fullmatch(
            r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}", value
        ):
            return value
        raise ValueError("Use a local member portrait or a JPEG photo")


class Connection(BaseModel):
    id: UUID
    source: UUID
    target: UUID
    relationship: Literal["relates", "supports", "challenges"]
    confidence: Literal["unrated", "tentative", "moderate", "strong"] = "unrated"
    note: ShortText = ""
    type: Annotated[str, StringConstraints(max_length=60)] = "evidence"
    sources: list[int] = Field(default_factory=list, max_length=100)


class BoardContent(BaseModel):
    title: Title
    pins: list[Pin] = Field(default_factory=list, max_length=120)
    connections: list[Connection] = Field(default_factory=list, max_length=360)

    @model_validator(mode="after")
    def validate_connections(self):
        pins = {pin.id for pin in self.pins}
        ids = {link.id for link in self.connections}
        pairs = {frozenset((link.source, link.target)) for link in self.connections}
        if len(pins) != len(self.pins) or len(ids) != len(self.connections) or len(pairs) != len(ids):
            raise ValueError("Pins and connections must be unique")
        if any(link.source == link.target or not {link.source, link.target} <= pins for link in self.connections):
            raise ValueError("A connection must join two pins on this board")
        return self


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def starter_board(release: dict) -> BoardContent | None:
    records = {entry["filing_id"]: entry for entry in release["entries"] if entry["status"] == "Imported"}
    example_ids = ("20030622", "20030692")
    if not all(id_ in records and len(records[id_]["filing"]["transactions"]) == 1 for id_ in example_ids):
        return None
    pins = [
        Pin(id=uuid4(), kind="hypothesis", title="What did Collins disclose in July?", x=310, y=26,
            body="Start with the filed records. Compare trade dates with filing dates and check archive coverage."),
        Pin(id=uuid4(), kind="photo", title="Mike Collins", source="Congress.gov · GA-10", x=46, y=85,
            image="/members/c001129.jpg", url="https://www.congress.gov/img/member/c001129_200.jpg",
            body="Member portrait attached as an identity reference."),
        Pin(id=uuid4(), kind="note", title="Check coverage before drawing conclusions", x=320, y=350,
            body="These pins are a starting point. Use Filings & Coverage to check which July reports are searchable."),
    ]
    for number, id_ in enumerate(example_ids):
        filing = records[id_]["filing"]
        row = filing["transactions"][0]
        pins.append(Pin(
            id=uuid4(), kind="filing", title=row["asset_name"], source="Clerk of the U.S. House",
            body=f"{row['action']} · disclosed range ${row['amount_min_usd']:,}–${row['amount_max_usd']:,}. "
                 f"Filed {records[id_]['filed']}.", date=row["trade_date"], url=filing["source_url"],
            filing=FilingReference(filing_id=id_, row=row["row_number"], sha256=filing["source_sha256"]),
            x=620 if number == 0 else 82, y=108 if number == 0 else 365,
        ))
    connections = [
        Connection(id=uuid4(), source=pins[a].id, target=pins[b].id, relationship=kind, note=note)
        for a, b, kind, note in (
            (1, 0, "relates", "Reporting member"),
            (3, 0, "supports", "Reported transaction"),
            (4, 0, "supports", "Reported transaction"),
            (2, 3, "relates", "Coverage check"),
        )
    ]
    return BoardContent(title="July disclosures · working example", pins=pins, connections=connections)


def init_thread(path: Path, release: dict):
    with connect(path) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS thread_boards (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, revision INTEGER NOT NULL,
                updated_at TEXT NOT NULL, packet BLOB NOT NULL
            )
        """)
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM thread_boards LIMIT 1").fetchone():
            return
        sample = starter_board(release)
        if sample:
            packet = encode_packet(sample.model_dump(mode="json", exclude={"title"}))
            if has_room(path, len(packet)):
                db.execute("INSERT INTO thread_boards VALUES (?, ?, 1, ?, ?)",
                           (str(uuid4()), sample.title, now(), packet))


def board_response(row) -> dict:
    return {**{key: row[key] for key in ("id", "title", "revision", "updated_at")}, **decode_packet(row["packet"])}


@router.get("")
def list_boards(request: Request):
    with connect(request.app.state.argus_jobs.path) as db:
        return [dict(row) for row in db.execute("""
            SELECT id, title, updated_at FROM thread_boards ORDER BY updated_at DESC, id
        """)]


@router.get("/{board_id}")
def get_board(board_id: UUID, request: Request):
    with connect(request.app.state.argus_jobs.path) as db:
        row = db.execute("SELECT * FROM thread_boards WHERE id = ?", (str(board_id),)).fetchone()
        if row is None:
            raise HTTPException(404, "Investigation unavailable")
        return board_response(row)


