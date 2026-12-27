"""Normalized document model with version-scoped, reproducible IDs.

Offsets are Unicode code-point offsets into the *canonical extracted display text* of the
parent paragraph (block), end exclusive. IDs are reproducible for the same input digest and
ingestion configuration; they are not stable across manuscript revisions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

PARSER_VERSION = "ingest-0.1.0"

# Block kinds
PARAGRAPH = "paragraph"
HEADING = "heading"
SCENE_BREAK = "scene_break"


@dataclass
class Sentence:
    sentence_id: str
    start: int
    end: int
    text: str
    mode: str = "unknown"  # narration | dialogue | mixed | unknown


@dataclass
class Block:
    paragraph_id: str
    section_id: str
    block_ordinal: int
    kind: str
    text: str
    sentences: list[Sentence] = field(default_factory=list)
    # quote spans: list of [start, end, status] where status is "dialogue" or "uncertain"
    quote_spans: list[list] = field(default_factory=list)

    @property
    def eligible(self) -> bool:
        return self.kind == PARAGRAPH


@dataclass
class Section:
    section_id: str
    spine_ordinal: int
    member_path: str
    idref: str
    heading: str | None
    role: str  # bodymatter | unknown | excluded
    included: bool
    exclusion_reason: str | None
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Document:
    source_name: str
    sha256: str
    opf_path: str
    title: str | None
    language: str | None
    sections: list[Section]
    warnings: list[str]
    parser_version: str = PARSER_VERSION
    ingest_config_sha256: str = ""
    segmentation: dict = field(default_factory=dict)

    def included_sections(self) -> list[Section]:
        return [s for s in self.sections if s.included]

    def eligible_blocks(self):
        for s in self.included_sections():
            for b in s.blocks:
                if b.eligible:
                    yield s, b

    def block_index(self) -> dict[str, Block]:
        return {b.paragraph_id: b for s in self.sections for b in s.blocks}

    def to_dict(self) -> dict:
        return asdict(self)


def section_id(spine_ordinal: int) -> str:
    return f"S{spine_ordinal:04d}"


def paragraph_id(sid: str, block_ordinal: int) -> str:
    return f"{sid}-P{block_ordinal:04d}"


def sentence_id(pid: str, n: int) -> str:
    return f"{pid}-SENT{n:04d}"
