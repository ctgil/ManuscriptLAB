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
