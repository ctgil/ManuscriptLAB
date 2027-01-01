"""Evaluation against frozen gold labels (M3 scaffolding).

Arm B (deterministic candidates) is scored automatically by running diagnose on the suite
fixture. Model arms are scored from supplied findings.json files. Matching: same rule_id and
overlapping span in the same paragraph; one gold item counts once (duplicates cannot inflate TP).
Unit for FP: one distinct predicted span (rule, paragraph, start, end). Negative controls count
as false positives when any prediction (any rule if gold rule_id is "*") overlaps them.
'ambiguous' gold items are reported but excluded from precision/recall. Every metric is shown
with numerator/denominator; undefined denominators are "N/A", never 100%.
Usefulness ratings require owner adjudication: an adjudication template is written, never filled.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .config import PROJECT_ROOT, load_config, sha256_file, sha256_obj
from .store import create_run_dir, write_json


def _ratio(n: int, d: int) -> dict:
    return {"numerator": n, "denominator": d, "value": None if d == 0 else round(n / d, 4), "display": "N/A" if d == 0 else f"{n}/{d} = {n / d:.3f}"}


def _overlap(a, b) -> bool:
    return a["paragraph_id"] == b["paragraph_id"] and a["start"] < b["end"] and b["start"] < a["end"]


def _spans(x: dict) -> list[dict]:
    return x.get("spans") or [x]  # suite 1.1 items carry spans; 1.0 items are a single span


def _rules(x: dict) -> set[str]:
    return {x["rule_id"], *x.get("secondary_rules", [])}


def _hits(p: dict, x: dict, any_rule: bool = False) -> bool:
    return (any_rule and x["rule_id"] == "*" or p["rule_id"] in _rules(x)) and any(_overlap(p, s) for s in _spans(x))


def score(preds: list[dict], gold: list[dict], split: str | None = None, unsupported: set[str] = frozenset()) -> dict:
    g = [x for x in gold if split is None or x["split"] == split]
    if split is not None:  # only predictions in this split's sections (splits are by chapter)
        sections = {sp["paragraph_id"].split("-")[0] for x in g for sp in _spans(x)}
        preds = [p for p in preds if p["paragraph_id"].split("-")[0] in sections]
    pos = [x for x in g if x["kind"] == "positive"]
    neg = [x for x in g if x["kind"] == "negative"]
    amb = [x for x in g if x["kind"] == "ambiguous"]
    key = lambda p: (p["rule_id"], p["paragraph_id"], p["start"], p["end"])  # noqa: E731
    preds = list({key(p): p for p in preds}.values())
    matched_gold, tp_preds = set(), set()
    for p in preds:
        for x in pos:
            if _hits(p, x):
                matched_gold.add(x["gold_id"])
                tp_preds.add(key(p))
    amb_preds = {key(p) for p in preds for x in amb if _hits(p, x, any_rule=True)}
    in_scope = [p for p in preds if key(p) not in amb_preds - tp_preds]
    tp = len(matched_gold)
    fp = sum(1 for p in in_scope if key(p) not in tp_preds)
    fn = len(pos) - tp
    # A prediction that matches a real-problem item is not also a false alarm on an overlapping leave-alone item.
    neg_hit = sum(1 for x in neg if any(key(p) not in tp_preds and _hits(p, x, any_rule=True) for p in preds))
    prec, rec = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    f1 = None
    if prec["value"] is not None and rec["value"] is not None and (prec["value"] + rec["value"]) > 0:
        f1 = round(2 * prec["value"] * rec["value"] / (prec["value"] + rec["value"]), 4)
    sup = [x for x in pos if x["rule_id"] not in unsupported]
    uns = [x for x in pos if x["rule_id"] in unsupported]
    return {"split": split or "all", "gold_positive": len(pos), "gold_negative_controls": len(neg), "gold_ambiguous": len(amb),
            "predictions_distinct_spans": len(preds), "TP_gold_items": tp, "FP_prediction_spans": fp, "FN_gold_items": fn,
            "precision": prec, "recall": rec, "f1": f1 if f1 is not None else "N/A",
            "recall_implemented_rules": _ratio(sum(x["gold_id"] in matched_gold for x in sup), len(sup)),
            "recall_unimplemented_rules": _ratio(sum(x["gold_id"] in matched_gold for x in uns), len(uns)),
            "negative_control_fp_rate": _ratio(neg_hit, len(neg)),
            "negative_controls_hit": sorted(x["gold_id"] for x in neg if any(key(p) not in tp_preds and _hits(p, x, any_rule=True) for p in preds)),
            "gold_found": sorted(matched_gold), "gold_missed": sorted(x["gold_id"] for x in pos if x["gold_id"] not in matched_gold),
            "unit": "TP/FN per gold item (issue or pattern group); FP per distinct predicted span"}


def run_evaluation(suite_path: Path, out: Path, findings_files: list[Path]) -> int:
    from .pipeline import diagnose
    suite_file = suite_path / "suite.json" if suite_path.is_dir() else suite_path
    suite = json.loads(suite_file.read_text(encoding="utf-8"))
    fixture = (PROJECT_ROOT / suite["fixture"]).resolve()
    if sha256_file(fixture) != suite["fixture_sha256"]:
        print("evaluate FAILED: suite fixture digest mismatch (suite not frozen against this fixture)", file=sys.stderr)
        return 1
    if suite.get("frozen_items_sha256") and sha256_obj(suite["items"]) != suite["frozen_items_sha256"]:
        print("evaluate FAILED: gold items changed after freezing; create a new suite version", file=sys.stderr)
        return 1
    out = create_run_dir(out)
    cfg = load_config()
    dx = diagnose(fixture, cfg, "EVAL")
    gold = suite["items"]
    uns = set(suite.get("unsupported_rules", {}))
    arm_b = [{"rule_id": e["rule_id"], **h} for e in dx.evidence if e["promoted"] for h in e["_hits"]]
    report = {"schema_version": "1.0", "suite_version": suite["suite_version"], "label_status": suite["label_status"],
              "suite_sha256": sha256_file(suite_file), "fixture_sha256": suite["fixture_sha256"],
              "arms": {"B_deterministic_candidates": {(s or "all"): score(arm_b, gold, s, uns) for s in (None, "dev", "holdout")}},
              "notes": ["Arm B evaluates candidate detection only (no editorial recommendations).",
                        "Small synthetic suite: not statistical proof. Holdout must not be used for tuning."]}
    adjudication = []
    for f in findings_files:
        data = json.loads(f.read_text(encoding="utf-8"))
        preds = [{"rule_id": x["rule_id"], **a} for x in data.get("delivered", []) for a in x["anchors"]]
        name = f"model:{data.get('model')}:{f.parent.name}"
        report["arms"][name] = {(s or "all"): score(preds, gold, s, uns) for s in (None, "dev", "holdout")}
        report["arms"][name]["meta"] = {"inference": data.get("inference"), "packets_evaluated": data.get("packets_evaluated"),
                                        "rejected_count": data.get("rejected_count"), "delivered": len(data.get("delivered", [])),
                                        "raw_reference_validity": _ratio(len(data.get("delivered", [])),
                                                                         len(data.get("delivered", [])) + data.get("rejected_count", 0)),
                                        "delivered_reference_validity": "100% by construction (validator); verify independently"}
        for x in data.get("delivered", []):
            adjudication.append({"source": name, "finding_id": x["finding_id"], "rule_id": x["rule_id"], "anchors": x["anchors"],
                                 "recommendation": x["recommendation"], "owner_rating": None,
                                 "owner_rating_options": ["useful", "partly", "not useful"], "invented_facts": None,
                                 "severity_error": None, "notes": None})
    write_json(out / "evaluation.json", report)
    write_json(out / "adjudication_template.json", {"instructions": "Owner fills owner_rating/invented_facts/severity_error. "
                                                                    "Do not substitute model-generated labels.", "items": adjudication})
    print(json.dumps({k: {m: v["all"][m] for m in ("precision", "recall", "f1", "negative_control_fp_rate")} for k, v in report["arms"].items()}, indent=1))
    return 0
