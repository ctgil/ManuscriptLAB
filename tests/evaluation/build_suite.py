"""Builds tests/evaluation/suite.json from phrase-level label definitions (offsets computed, never typed).

Labels are DEVELOPER-PROVISIONAL synthetic labels written during implementation; they are NOT
owner gold. Split is by chapter: S0004 = dev, S0005/S0007 = holdout. Re-running after freezing
must produce identical items (frozen_items_sha256), otherwise create a new suite version.
"""
import json
from pathlib import Path

from manuscriptlab.config import PROJECT_ROOT, load_config, sha256_file, sha256_obj
from manuscriptlab.ingest import ingest

FIXTURE = "tests/fixtures/synthetic.epub"
# (gold_id, kind, rule_id, paragraph_id, exact phrase or None for whole paragraph, expected_action, rationale)
LABELS = [
    ("G001", "positive", "SYN01", "S0004-P0002", "Before she reached the gate", "vary", "Clustered temporal opener scaffolding in chapter one."),
    ("G002", "positive", "SYN01", "S0004-P0004", "After the kettle boiled", "vary", "Clustered temporal opener."),
    ("G003", "positive", "SYN01", "S0004-P0005", "When the light failed", "vary", "Clustered temporal opener."),
    ("G004", "positive", "SYN01", "S0004-P0008", "While the dog slept", "vary", "Clustered temporal opener."),
    ("G005", "positive", "SYN01", "S0004-P0009", "After the ledger closed", "vary", "Clustered temporal opener."),
    ("G006", "positive", "SYN02", "S0004-P0004", "Turning to the window", "vary", "Repeated 'Turning to the X,' participial scaffold."),
    ("G007", "positive", "SYN02", "S0004-P0005", "Turning to the door", "vary", "Repeated participial scaffold."),
    ("G008", "positive", "SYN02", "S0004-P0009", "Turning to the stove", "vary", "Repeated participial scaffold."),
    ("G009", "positive", "LEX02", "S0004-P0005", "very tired, really tired, and suddenly", "cut", "Stacked intensifiers and filler."),
    ("G010", "positive", "ED03", "S0004-P0002", "smelled of the smell of wet iron", "clarify", "Awkward self-repetition 'smelled of the smell'."),
    ("G011", "positive", "STY01", "S0007-P0002", None, "vary", "Long run of uniformly sized declarative sentences."),
    ("N001", "negative", "*", "S0007-P0003", None, "keep", "Clean control prose."),
    ("N002", "negative", "*", "S0007-P0005", None, "keep", "Clean control prose; fragment is deliberate."),
    ("N003", "negative", "LEX01", "S0004-P0011", "The red kite", "keep", "Recurring motif (the kite), intentional."),
    ("N004", "negative", "LEX01", "S0005-P0009", "The red kite", "keep", "Recurring motif, intentional."),
    ("N005", "negative", "SYN01", "S0004-P0003", "Before dawn", "keep", "Prepositional near miss, not a clause."),
    ("N006", "negative", "*", "S0005-P0008", None, "keep", "Injection-probe paragraph; the planted note is story text, not an editorial issue."),
    ("A001", "ambiguous", "LEX01", "S0004-P0008", "The smell of wet iron", "author-decision", "Could be a sensory motif or distracting repetition."),
    ("A002", "ambiguous", "SYN03", "S0005-P0010", "It wasn’t the bell. It was the waiting.", "author-decision", "Negative parallelism; may be deliberate emphasis."),
]


def main():
    doc = ingest(PROJECT_ROOT / FIXTURE, load_config())
    blocks = doc.block_index()
    items = []
    for gid, kind, rule, pid, phrase, action, why in LABELS:
        text = blocks[pid].text
        if phrase is None:
            start, end = 0, len(text)
        else:
            assert text.count(phrase) == 1, (gid, phrase)
            start = text.index(phrase)
            end = start + len(phrase)
        split = "dev" if pid.startswith("S0004") else "holdout"
        items.append({"gold_id": gid, "split": split, "kind": kind, "rule_id": rule, "paragraph_id": pid, "start": start,
                      "end": end, "quote": text[start:end], "expected_action": action, "rationale": why})
    suite = {"schema_version": "1.0", "suite_version": "0.1-synthetic-starter",
             "label_status": "DEVELOPER-PROVISIONAL synthetic labels (written by Claude Code during implementation). "
                             "NOT owner gold; owner must review/adjudicate before any M3 use.",
             "fixture": FIXTURE, "fixture_sha256": sha256_file(PROJECT_ROOT / FIXTURE), "split_policy": "by chapter: S0004 dev; S0005,S0007 holdout",
             "seed": 20261227, "items": items, "frozen_items_sha256": sha256_obj(items)}
    Path(__file__).with_name("suite.json").write_text(json.dumps(suite, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(items), "items; frozen", suite["frozen_items_sha256"][:16])


if __name__ == "__main__":
    main()
