"""Builds tests/evaluation/m3/suite.json from labels.py (offsets computed from the fixture, never typed).

Run: uv run python tests/evaluation/m3/build_suite.py [--freeze]
Without --freeze the suite is written as a draft. --freeze refuses unless every item has an owner
decision in OWNER_REVIEW; it records frozen_items_sha256 so later edits are detected.
"""
import importlib.util
import json
import sys
from pathlib import Path

from manuscriptlab.config import PROJECT_ROOT, load_config, sha256_file, sha256_obj
from manuscriptlab.ingest import ingest

HERE = Path(__file__).resolve().parent
FIXTURE = "tests/fixtures/m3_suite.epub"
DEV_SECTIONS = 3  # first three chapters = dev, the rest = holdout
SCOPES = {"individual", "local cluster", "chapter-wide", "cross-chapter", "manuscript-wide"}
FUNCTIONS = {"distracting", "neutral", "purposeful", "particularly effective", "uncertain"}


def _labels():
    spec = importlib.util.spec_from_file_location("m3_labels", HERE / "labels.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build(freeze: bool = False) -> dict:
    lab = _labels()
    doc = ingest(PROJECT_ROOT / FIXTURE, load_config())
    paras = [b for b in doc.block_index().values() if b.kind == "paragraph"]
    chapters = sorted({b.paragraph_id.split("-")[0] for b in paras})
    dev = set(chapters[:DEV_SECTIONS])
    items = []
    for gid, kind, rule, spans, action, why in lab.DRAFT:
        review = lab.OWNER_REVIEW.get(gid, {})
        if review.get("decision") == "change":
            kind = review.get("kind", kind)
            rule = review.get("rule_id", rule)
            action = review.get("expected_action", action)
            why = review.get("rationale", why)
        secondary = review.get("secondary_rules", [])
        scope, function = lab.ANNOT[gid]
        ann = review.get("annotations")
        if isinstance(ann, dict):
            scope, function = ann.get("problem_scope", scope), ann.get("literary_function", function)
        out = []
        for sp in spans:
            whole = isinstance(sp, tuple)
            phrase = sp[1] if whole else sp
            hits = [b for b in paras if phrase in b.text]
            assert len(hits) == 1 and hits[0].text.count(phrase) == 1, (gid, phrase, len(hits))
            b = hits[0]
            s, e = (0, len(b.text)) if whole else (b.text.index(phrase), b.text.index(phrase) + len(phrase))
            out.append({"paragraph_id": b.paragraph_id, "start": s, "end": e, "quote": b.text[s:e]})
        splits = {"dev" if x["paragraph_id"].split("-")[0] in dev else "holdout" for x in out}
        assert len(splits) == 1, (gid, "spans cross the dev/holdout split")
        assert scope in SCOPES and function in FUNCTIONS, (gid, scope, function)
        items.append({"gold_id": gid, "split": splits.pop(), "kind": kind, "rule_id": rule, "secondary_rules": secondary,
                      "spans": out, "expected_action": action, "rationale": why,
                      "problem_scope": scope, "literary_function": function,
                      "owner": {"decision": review.get("decision"), "note": review.get("note"),
                                "annotations_confirmed": bool(ann)} if review else None})
    unreviewed = [i["gold_id"] for i in items if not i["owner"] or not i["owner"]["annotations_confirmed"]]
    if freeze and unreviewed:
        raise SystemExit(f"refusing to freeze: {len(unreviewed)} items lack an owner decision or confirmed annotations: {', '.join(unreviewed)}")
    suite = {"schema_version": "1.1", "suite_version": "0.2-m3-synthetic" + ("" if freeze else "-draft"),
             "label_status": ("OWNER-REVIEWED gold labels (owner confirmed or changed every item)" if freeze else
                              f"DRAFT: {len(items) - len(unreviewed)}/{len(items)} items fully owner-reviewed (label and annotations); not gold"),
             "fixture": FIXTURE, "fixture_sha256": sha256_file(PROJECT_ROOT / FIXTURE),
             "split_policy": f"by chapter: {', '.join(sorted(dev))} dev; others holdout", "seed": 20270101,
             "unit": "one gold item = one issue or pattern group; matched once if any prediction of the same rule overlaps any span",
             "unsupported_rules": lab.UNSUPPORTED_RULES, "items": items}
    if freeze:
        suite["frozen_items_sha256"] = sha256_obj(items)
    (HERE / "suite.json").write_text(json.dumps(suite, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return suite


if __name__ == "__main__":
    s = build("--freeze" in sys.argv)
    from collections import Counter
    print(len(s["items"]), "items", dict(Counter((i["split"], i["kind"]) for i in s["items"])), s["label_status"])
