import json
from pathlib import Path

import pytest

from manuscriptlab.cli import main
from manuscriptlab.evaluate import score

SUITE = Path(__file__).resolve().parent
pytestmark = pytest.mark.spacy


def test_score_counts_each_gold_once_and_na_denominators():
    gold = [{"gold_id": "G1", "split": "dev", "kind": "positive", "rule_id": "R", "paragraph_id": "P", "start": 0, "end": 10},
            {"gold_id": "N1", "split": "dev", "kind": "negative", "rule_id": "*", "paragraph_id": "Q", "start": 0, "end": 5}]
    preds = [{"rule_id": "R", "paragraph_id": "P", "start": 0, "end": 4}, {"rule_id": "R", "paragraph_id": "P", "start": 2, "end": 8},
             {"rule_id": "R", "paragraph_id": "P", "start": 2, "end": 8}, {"rule_id": "X", "paragraph_id": "Q", "start": 1, "end": 2}]
    s = score(preds, gold)
    assert s["TP_gold_items"] == 1 and s["FN_gold_items"] == 0 and s["FP_prediction_spans"] == 1
    assert s["negative_control_fp_rate"]["display"] == "1/1 = 1.000"
    empty = score([], [g for g in gold if g["kind"] == "negative"])
    assert empty["precision"]["display"] == "N/A" and empty["recall"]["display"] == "N/A"


def test_evaluate_cli_and_frozen_suite_guard(tmp_path):
    assert main(["evaluate", "--suite", str(SUITE), "--out", str(tmp_path / "e")]) == 0
    rep = json.loads((tmp_path / "e/evaluation.json").read_text())
    b = rep["arms"]["B_deterministic_candidates"]["all"]
    assert b["recall"]["numerator"] == 9 and b["recall"]["denominator"] == 11
    assert "PROVISIONAL" in rep["label_status"]
    suite = json.loads((SUITE / "suite.json").read_text())
    suite["items"][0]["start"] += 1
    (tmp_path / "tampered.json").write_text(json.dumps(suite))
    assert main(["evaluate", "--suite", str(tmp_path / "tampered.json"), "--out", str(tmp_path / "e2")]) == 1


# ---------------------------------------------------------------- M3 suite (schema 1.1)
def _sp(pid, s, e):
    return {"paragraph_id": pid, "start": s, "end": e}


def test_group_item_matched_once_via_any_span_or_secondary_rule():
    gold = [{"gold_id": "G", "split": "dev", "kind": "positive", "rule_id": "R", "secondary_rules": ["S"],
             "spans": [_sp("P1", 0, 5), _sp("P2", 0, 5)]}]
    one = score([{"rule_id": "R", **_sp("P2", 1, 2)}], gold)
    assert one["TP_gold_items"] == 1 and one["FP_prediction_spans"] == 0
    both = score([{"rule_id": "R", **_sp("P1", 1, 2)}, {"rule_id": "S", **_sp("P2", 1, 2)}], gold)
    assert both["TP_gold_items"] == 1 and both["FP_prediction_spans"] == 0  # one group counts once
    other = score([{"rule_id": "X", **_sp("P1", 1, 2)}], gold)
    assert other["TP_gold_items"] == 0 and other["FP_prediction_spans"] == 1


def test_match_on_real_problem_is_not_a_false_alarm_on_overlapping_leave_alone_item():
    gold = [{"gold_id": "C", "split": "dev", "kind": "positive", "rule_id": "CONT", "spans": [_sp("P", 0, 10)]},
            {"gold_id": "N", "split": "dev", "kind": "negative", "rule_id": "*", "spans": [_sp("P", 0, 40)]}]
    ok = score([{"rule_id": "CONT", **_sp("P", 2, 6)}], gold)
    assert ok["negative_control_fp_rate"]["numerator"] == 0 and ok["TP_gold_items"] == 1
    bad = score([{"rule_id": "LEX01", **_sp("P", 20, 30)}], gold)
    assert bad["negative_control_fp_rate"]["numerator"] == 1 and bad["negative_controls_hit"] == ["N"]


def test_recall_reported_separately_for_unimplemented_rules():
    gold = [{"gold_id": "A", "split": "dev", "kind": "positive", "rule_id": "R", "spans": [_sp("P", 0, 5)]},
            {"gold_id": "B", "split": "dev", "kind": "positive", "rule_id": "NEW", "spans": [_sp("Q", 0, 5)]}]
    s = score([{"rule_id": "R", **_sp("P", 0, 2)}], gold, unsupported={"NEW"})
    assert s["recall"]["display"] == "1/2 = 0.500"
    assert s["recall_implemented_rules"]["display"] == "1/1 = 1.000"
    assert s["recall_unimplemented_rules"]["display"] == "0/1 = 0.000"


def test_m3_suite_is_frozen_owner_reviewed_and_reproducible():
    import importlib.util
    from manuscriptlab.config import sha256_obj
    suite = json.loads((SUITE / "m3/suite.json").read_text())
    assert suite["frozen_items_sha256"] == sha256_obj(suite["items"])
    assert all(i["owner"] and i["owner"]["decision"] for i in suite["items"])
    assert len(suite["items"]) == 43
    spec = importlib.util.spec_from_file_location("m3_build", SUITE / "m3/build_suite.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    orig = (SUITE / "m3/suite.json").read_text()
    try:
        rebuilt = mod.build(freeze=True)
        assert rebuilt["frozen_items_sha256"] == suite["frozen_items_sha256"]
    finally:
        (SUITE / "m3/suite.json").write_text(orig)


def test_evaluate_cli_runs_on_m3_suite(tmp_path):
    assert main(["evaluate", "--suite", str(SUITE / "m3"), "--out", str(tmp_path / "m3")]) == 0
    b = json.loads((tmp_path / "m3/evaluation.json").read_text())["arms"]["B_deterministic_candidates"]["all"]
    assert b["gold_positive"] == 22 and b["recall_unimplemented_rules"]["denominator"] == 2


def test_split_scores_only_predictions_in_that_splits_sections():
    gold = [{"gold_id": "D", "split": "dev", "kind": "positive", "rule_id": "R", "spans": [_sp("S0001-P0001", 0, 5)]},
            {"gold_id": "H", "split": "holdout", "kind": "positive", "rule_id": "R", "spans": [_sp("S0002-P0001", 0, 5)]}]
    preds = [{"rule_id": "X", **_sp("S0001-P0003", 0, 5)}]
    assert score(preds, gold, "dev")["FP_prediction_spans"] == 1
    assert score(preds, gold, "holdout")["FP_prediction_spans"] == 0
