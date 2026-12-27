import json
import socket
from pathlib import Path

import pytest

from manuscriptlab.cli import main
from manuscriptlab.config import load_config, sha256_file
from manuscriptlab.pipeline import diagnose, validate_evidence_anchors

FIX = Path(__file__).resolve().parents[1] / "fixtures"
SYN = FIX / "synthetic.epub"
pytestmark = pytest.mark.spacy


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def deny(*a, **k):
        calls.append(a)
        raise AssertionError("network access attempted during diagnose")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    return calls


def strip(obj):
    if isinstance(obj, dict):
        return {k: strip(v) for k, v in obj.items() if k not in {"run_id", "started_utc", "finished_utc"}}
    if isinstance(obj, list):
        return [strip(x) for x in obj]
    return obj


def test_cli_diagnose_complete_offline_and_input_unchanged(tmp_path, no_network):
    before = sha256_file(SYN)
    out = tmp_path / "run"
    assert main(["diagnose", str(SYN), "--out", str(out)]) == 0
    assert no_network == []
    assert sha256_file(SYN) == before
    m = json.loads((out / "manifest.json").read_text())
    assert m["status"] == "COMPLETE" and m["exit_code"] == 0
    assert m["input"]["sha256_before"] == m["input"]["sha256_after"] == before
    for f in ["manifest.json", "source_map.jsonl", "evidence.jsonl", "metrics.json", "findings.json", "review.md",
              "dispositions.json", "manuscriptlab.sqlite"]:
        assert (out / f).exists(), f
    md = (out / "review.md").read_text()
    assert "no editorial model" in md and "Advisory only" in md


def test_duplicate_output_protected(tmp_path):
    out = tmp_path / "run"
    assert main(["diagnose", str(SYN), "--out", str(out)]) == 0
    snapshot = {p.name: p.read_bytes() for p in out.iterdir()}
    assert main(["diagnose", str(SYN), "--out", str(out)]) == 1
    assert {p.name: p.read_bytes() for p in out.iterdir()} == snapshot


@pytest.mark.parametrize("bad", ["bad_not_zip.epub", "bad_no_prose.epub", "bad_entity.epub"])
def test_failed_extraction_is_exit_1_and_recorded(tmp_path, bad):
    out = tmp_path / "run"
    assert main(["diagnose", str(FIX / "bad" / bad), "--out", str(out)]) == 1
    m = json.loads((out / "manifest.json").read_text())
    assert m["status"] == "FAILED" and "error" in m
    assert not (out / "review.md").exists()


def test_two_runs_numerically_identical(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert main(["diagnose", str(SYN), "--out", str(a)]) == 0
    assert main(["diagnose", str(SYN), "--out", str(b)]) == 0
    for name in ["evidence.jsonl", "source_map.jsonl"]:
        ra = [strip(json.loads(x)) for x in (a / name).read_text().splitlines()]
        rb = [strip(json.loads(x)) for x in (b / name).read_text().splitlines()]
        assert ra == rb, name
    assert strip(json.loads((a / "metrics.json").read_text())) == strip(json.loads((b / "metrics.json").read_text()))


def test_every_anchor_valid_and_hits_unique():
    cfg = load_config()
    dx = diagnose(SYN, cfg, "RUN-TEST")
    assert validate_evidence_anchors(dx.evidence, dx.doc) == []
    blocks = dx.doc.block_index()
    for e in dx.evidence:
        keys = [(h["paragraph_id"], h["start"], h["end"]) for h in e["_hits"]]
        assert len(keys) == len(set(keys)), e["evidence_id"]
        assert e["occurrence_total"] == len(keys)
        for loc in e["locations"]:
            assert blocks[loc["paragraph_id"]].text[loc["start"]:loc["end"]] == loc["quote"]


def test_ranking_and_ids_deterministic_and_rates_exact():
    cfg = load_config()
    a, b = diagnose(SYN, cfg, "R1"), diagnose(SYN, cfg, "R2")
    key = lambda d: [(e["evidence_id"], e["pattern_id"], e["rank"], e["selected"], e["rank_score"]) for e in d.evidence]
    assert key(a) == key(b)
    words = a.corpus.total_words
    for e in a.evidence:
        if e["metric"]["name"] == "count":
            assert e["metric"]["denominator"] == words
            assert e["metric"]["rate"] == round(e["occurrence_total"] * 10000 / words, 4)
    # section_counts listed in spine order
    for e in a.evidence:
        assert list(e["section_counts"]) == sorted(e["section_counts"])


def test_fixture_expectations_planted_patterns():
    dx = diagnose(SYN, load_config(), "R")
    by = {e["pattern_id"]: e for e in dx.evidence}
    assert by["SYN01-TEMPORAL-OPENER"]["occurrence_total"] == 7
    assert by["SYN01-TEMPORAL-OPENER"]["promoted"]
    assert by["LEXP-SUB-OPENER"]["occurrence_total"] == 8  # includes the 'Before dawn' near miss
    assert not by["LEXP-SUB-OPENER"]["promoted"]
    lex = [e for e in dx.evidence if e["pattern_id"] == "LEX01-NGRAM"]
    assert any(e["label"] == "the smell of wet iron" and e["occurrence_total"] == 3 for e in lex)
    modes = dx.inventory["sentence_modes"]
    assert modes["dialogue"] >= 2 and modes["mixed"] >= 4
    # the multi-paragraph quotation is detected as continuing dialogue, not narration
    p5 = dx.doc.block_index()["S0005-P0005"]
    assert p5.quote_spans == [[0, len(p5.text), "dialogue-continues"]]


def test_report_has_prose_profile_and_sentence_context(tmp_path):
    """Quality iteration 1 (items 6, 7, 10): profile, densities and full-sentence context in review.md."""
    from manuscriptlab.cli import main
    out = tmp_path / "rp"
    assert main(["diagnose", str(SYN), "--out", str(out)]) == 0
    md = (out / "review.md").read_text()
    assert "### Prose profile" in md and "Sentence length (words): mean" in md and "Distribution: 1-5:" in md
    assert "Dialogue vs narration:" in md and "Lexical diversity (MATTR" in md
    assert "| Section | Words | Mean sentence length | Dialogue share | MATTR |" in md
    assert "Density per 1,000 words:" in md
    assert "_(extracted text; occurrence in bold)_" in md
    m = json.loads((out / "metrics.json").read_text())
    st = m["analyzers"]["style"]["metrics"]
    assert sum(h["count"] for h in st["sentence_length_histogram"]) == st["sentences"]
