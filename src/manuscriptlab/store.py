"""Local SQLite evidence store (one database per run) and run-directory helpers."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from .document import Document

SCHEMA_VERSION = "1.0"

DDL = """
PRAGMA foreign_keys = ON;
CREATE TABLE runs (run_id TEXT PRIMARY KEY, mode TEXT NOT NULL, document_sha256 TEXT NOT NULL,
  source_name TEXT NOT NULL, started_utc TEXT NOT NULL, finished_utc TEXT, status TEXT,
  config_sha256 TEXT NOT NULL, manifest_json TEXT);
CREATE TABLE sections (run_id TEXT NOT NULL REFERENCES runs(run_id), section_id TEXT NOT NULL,
  spine_ordinal INTEGER NOT NULL, member_path TEXT NOT NULL, heading TEXT, role TEXT NOT NULL,
  included INTEGER NOT NULL, exclusion_reason TEXT, PRIMARY KEY (run_id, section_id));
CREATE TABLE paragraphs (run_id TEXT NOT NULL, paragraph_id TEXT NOT NULL, section_id TEXT NOT NULL,
  block_ordinal INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, quote_spans TEXT NOT NULL,
  PRIMARY KEY (run_id, paragraph_id), FOREIGN KEY (run_id, section_id) REFERENCES sections(run_id, section_id));
CREATE TABLE sentences (run_id TEXT NOT NULL, sentence_id TEXT NOT NULL, paragraph_id TEXT NOT NULL,
  start INTEGER NOT NULL, end INTEGER NOT NULL, mode TEXT NOT NULL, PRIMARY KEY (run_id, sentence_id),
  FOREIGN KEY (run_id, paragraph_id) REFERENCES paragraphs(run_id, paragraph_id));
CREATE TABLE metrics (run_id TEXT NOT NULL REFERENCES runs(run_id), analyzer TEXT NOT NULL,
  name TEXT NOT NULL, value_json TEXT NOT NULL, PRIMARY KEY (run_id, analyzer, name));
CREATE TABLE evidence (run_id TEXT NOT NULL REFERENCES runs(run_id), evidence_id TEXT NOT NULL,
  rule_id TEXT NOT NULL, analyzer TEXT NOT NULL, record_json TEXT NOT NULL, PRIMARY KEY (run_id, evidence_id));
CREATE TABLE hits (run_id TEXT NOT NULL, evidence_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
  paragraph_id TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
  PRIMARY KEY (run_id, evidence_id, ordinal), FOREIGN KEY (run_id, evidence_id) REFERENCES evidence(run_id, evidence_id));
CREATE TABLE packets (run_id TEXT NOT NULL REFERENCES runs(run_id), packet_id TEXT NOT NULL,
  packet_sha256 TEXT NOT NULL, kind TEXT NOT NULL, packet_json TEXT, PRIMARY KEY (run_id, packet_id));
CREATE TABLE inference_attempts (run_id TEXT NOT NULL, packet_id TEXT NOT NULL, attempt INTEGER NOT NULL,
  started_utc TEXT NOT NULL, duration_s REAL, outcome TEXT NOT NULL, detail TEXT, prompt_tokens INTEGER,
  eval_tokens INTEGER, raw_response TEXT, PRIMARY KEY (run_id, packet_id, attempt),
  FOREIGN KEY (run_id, packet_id) REFERENCES packets(run_id, packet_id));
CREATE TABLE findings (run_id TEXT NOT NULL, finding_id TEXT NOT NULL, packet_id TEXT NOT NULL,
  status TEXT NOT NULL, finding_json TEXT NOT NULL, reason TEXT, PRIMARY KEY (run_id, finding_id, status),
  FOREIGN KEY (run_id, packet_id) REFERENCES packets(run_id, packet_id));
CREATE TABLE dispositions (event_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES runs(run_id),
  finding_id TEXT NOT NULL, status TEXT NOT NULL, reason TEXT, revised_recommendation TEXT,
  timestamp TEXT NOT NULL, imported_utc TEXT NOT NULL, source_file_sha256 TEXT NOT NULL);
"""


class OutputExistsError(FileExistsError):
    pass


def create_run_dir(out: Path) -> Path:
    out = Path(out)
    if out.exists():
        raise OutputExistsError(f"Output directory already exists; refusing to overwrite: {out}")
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    return out


def connect(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db(db_path: Path) -> sqlite3.Connection:
    con = connect(db_path)
    con.executescript(DDL)
    return con


def save_document(con: sqlite3.Connection, run_id: str, doc: Document) -> None:
    with con:
        for s in doc.sections:
            con.execute("INSERT INTO sections VALUES (?,?,?,?,?,?,?,?)",
                        (run_id, s.section_id, s.spine_ordinal, s.member_path, s.heading, s.role, int(s.included),
                         s.exclusion_reason))
            for b in s.blocks:
                con.execute("INSERT INTO paragraphs VALUES (?,?,?,?,?,?,?)",
                            (run_id, b.paragraph_id, s.section_id, b.block_ordinal, b.kind, b.text,
                             json.dumps(b.quote_spans)))
                for t in b.sentences:
                    con.execute("INSERT INTO sentences VALUES (?,?,?,?,?,?)",
                                (run_id, t.sentence_id, b.paragraph_id, t.start, t.end, t.mode))


def write_json(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def write_jsonl(path: Path, rows) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, path)
