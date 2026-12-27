"""compare: numbers only, coverage retention, editorial measures and labels."""
import json
from pathlib import Path

import pytest

from manuscriptlab.cli import main

pytestmark = pytest.mark.spacy
SYN = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic.epub"


def test_compare_numbers_only_and_coverage(tmp_path):
    for name in ("a", "b"):
        assert main(["diagnose", str(SYN), "--out", str(tmp_path / name)]) == 0
    for name in ("ra", "rb"):
        assert main(["review", str(SYN), "--model", "gpt-oss:20b", "--simulate", "--max-packets", "3",
                     "--out", str(tmp_path / name)]) == 0
    f = json.loads((tmp_path / "rb/findings.json").read_text())
    labels = {"assessor": "test", "assessor_kind": "provisional",
              "labels": {f["delivered"][0]["finding_id"]: {"useful": True, "false_positive": False}}}
    (tmp_path / "lb.json").write_text(json.dumps(labels))
    out = tmp_path / "cmp.json"
    assert main(["compare", "--base", str(tmp_path / "a"), "--new", str(tmp_path / "b"), "--base-review", str(tmp_path / "ra"),
                 "--new-review", str(tmp_path / "rb"), "--new-labels", str(tmp_path / "lb.json"), "--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert res["diagnostics"]["promoted"]["change"] == 0                      # identical runs
    assert all(v["share"] == 1.0 for v in res["detection_coverage_retained"].values())
    assert res["editorial"]["labels"]["revised"]["useful"] == 1
    assert res["editorial"]["prompt_bytes_mean"]["baseline"] > 0
    text = out.read_text()
    evidence = [json.loads(x) for x in (tmp_path / "a/evidence.jsonl").read_text().splitlines()]
    for e in evidence:                     # no pattern labels or quotes leak into the comparison
        if len(e["label"]) > 12 and e["rule_id"] == "LEX01":
            assert e["label"] not in text
        for loc in e["locations"]:
            if len(loc["quote"]) > 12:
                assert loc["quote"] not in text
