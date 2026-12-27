"""Human disposition import. Original findings are immutable; dispositions are appended as events.
Never reads or modifies the EPUB. No automatic rule or prompt adaptation."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .config import sha256_file
from .store import connect, write_json

STATUSES = {"pending", "accept", "modify", "reject", "intentional", "defer"}


class FeedbackError(ValueError):
    pass


def _ts(v) -> str:
    if not isinstance(v, str):
        raise FeedbackError("timestamp must be an ISO-8601 string")
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise FeedbackError(f"invalid timestamp {v!r}") from None
    return v


def validate_dispositions(data: dict, run_id: str, finding_ids: set[str]) -> list[dict]:
    if not isinstance(data, dict) or data.get("run_id") != run_id or not isinstance(data.get("dispositions"), list):
        raise FeedbackError("file run_id does not match the run, or dispositions list missing")
    seen, events = set(), []
    for d in data["dispositions"]:
        if not isinstance(d, dict):
            raise FeedbackError("disposition entry is not an object")
        fid = d.get("finding_id")
        if fid not in finding_ids:
            raise FeedbackError(f"unknown finding_id {fid!r}")
        if fid in seen:
            raise FeedbackError(f"duplicate disposition for {fid}")
        seen.add(fid)
        if d.get("run_id", run_id) != run_id:
            raise FeedbackError(f"{fid}: run_id mismatch")
        status = d.get("status")
        if status not in STATUSES:
            raise FeedbackError(f"{fid}: invalid status {status!r}")
        for k in ("reason", "revised_recommendation"):
            if d.get(k) is not None and not isinstance(d[k], str):
                raise FeedbackError(f"{fid}: {k} must be a string or null")
        if status == "modify" and not (d.get("revised_recommendation") or "").strip():
            raise FeedbackError(f"{fid}: status 'modify' requires revised_recommendation")
        if status == "pending":
            continue
        events.append({"finding_id": fid, "status": status, "reason": d.get("reason"),
                       "revised_recommendation": d.get("revised_recommendation"), "timestamp": _ts(d.get("timestamp"))})
    return events


def import_dispositions(file: Path, run: Path) -> int:
    try:
        findings = json.loads((run / "findings.json").read_text(encoding="utf-8"))
        run_id = findings["run_id"]
        delivered = {f["finding_id"]: f for f in findings.get("delivered", [])}
        data = json.loads(file.read_text(encoding="utf-8"))
        events = validate_dispositions(data, run_id, set(delivered))
        src_sha = sha256_file(file)
        con = connect(run / "manuscriptlab.sqlite")
        if con.execute("SELECT 1 FROM dispositions WHERE run_id=? AND source_file_sha256=?", (run_id, src_sha)).fetchone():
            raise FeedbackError("this exact dispositions file was already imported")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with con:
            for e in events:
                con.execute("INSERT INTO dispositions (run_id, finding_id, status, reason, revised_recommendation, timestamp, "
                            "imported_utc, source_file_sha256) VALUES (?,?,?,?,?,?,?,?)",
                            (run_id, e["finding_id"], e["status"], e["reason"], e["revised_recommendation"], e["timestamp"], now, src_sha))
        rows = con.execute("SELECT finding_id, status, reason, revised_recommendation, timestamp, event_id FROM dispositions "
                           "WHERE run_id=? ORDER BY event_id", (run_id,)).fetchall()
        con.close()
    except (FeedbackError, OSError, json.JSONDecodeError, KeyError) as exc:
        print(f"import-feedback REFUSED: {exc}", file=sys.stderr)
        return 1
    with open(run / "disposition_events.jsonl", "a", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps({**e, "run_id": run_id, "imported_utc": now, "source_file_sha256": src_sha}, ensure_ascii=False) + "\n")
    latest = {}
    for fid, status, reason, rev, ts, _ in rows:
        latest[fid] = {"status": status, "reason": reason, "revised_recommendation": rev, "timestamp": ts}
    approved = []
    for fid, d in latest.items():
        if d["status"] in {"accept", "modify"}:
            f = delivered[fid]
            approved.append({"finding_id": fid, "rule_id": f["rule_id"], "anchors": f["anchors"],
                             "instruction": d["revised_recommendation"] if d["status"] == "modify" else f["recommendation"],
                             "status": d["status"], "owner_reason": d["reason"], "decided": d["timestamp"]})
    write_json(run / "approved_instructions.json", {
        "schema_version": "1.0", "run_id": run_id,
        "note": "Owner-approved revision instructions only. ManuscriptLab does not apply them; a human or a separately "
                "approved tool must execute any change.", "instructions": approved})
    counts = {}
    for d in latest.values():
        counts[d["status"]] = counts.get(d["status"], 0) + 1
    print(f"Imported {len(events)} disposition event(s); current: {counts}; approved instructions: {len(approved)}")
    return 0
