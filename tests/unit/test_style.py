import pytest

from manuscriptlab.analyzers import style
from manuscriptlab.analyzers.common import describe
from manuscriptlab.config import load_config

pytestmark = pytest.mark.spacy


def test_describe_known_values():
    d = describe([1, 2, 3, 4])
    assert d["mean"] == 2.5 and d["median"] == 2.5 and d["q25"] == 1.75 and d["q75"] == 3.25
    assert d["stdev"] == pytest.approx(1.2910, abs=1e-4)
    assert describe([])["mean"] is None


def test_windows_incomplete_labelled_and_comparison_skipped(make_corpus):
    cfg = load_config()
    cfg["style"]["window_words"], cfg["style"]["window_stride"] = 10, 5
    _, corpus, cfg = make_corpus([["One two three four five six seven eight nine ten eleven twelve."]], cfg)
    res = style.analyze(corpus, cfg)
    w = res.metrics["rolling_windows"]
    assert corpus.total_words == 12
    assert [x["complete"] for x in w] == [True, False]
    assert w[1]["note"].startswith("incomplete")
    assert any("skipped" in x for x in res.warnings)


def test_punctuation_rates_and_sentence_lengths(make_corpus):
    _, corpus, cfg = make_corpus([["She waited—then left. He stayed; she did not."]])
    m = style.analyze(corpus, cfg).metrics
    assert m["punctuation_counts"]["em_dash"] == 1 and m["punctuation_counts"]["semicolon"] == 1
    assert m["punctuation_per_1000_words"]["em_dash"] == round(1000 / corpus.total_words, 4)
    assert m["sentence_length_words"]["n"] == 2


def test_monotony_runs_group_without_duplicates(make_corpus):
    same = ["The cat sat on the warm mat."] * 7 + ["Then, after a very long and winding afternoon of rain and wind, everyone finally went home."]
    _, corpus, cfg = make_corpus([[" ".join(same)]])
    res = style.analyze(corpus, cfg)
    e = next(e for e in res.evidence if e.rule_id == "STY01")
    keys = [(h.paragraph_id, h.start) for h in e.hits]
    assert len(keys) == len(set(keys)) == 7
    assert {h.group for h in e.hits} == {1}
