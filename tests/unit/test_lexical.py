import pytest

from manuscriptlab.analyzers import lexical
from manuscriptlab.analyzers.lexical import index_ngrams, mattr

pytestmark = pytest.mark.spacy


def test_mattr_known_sequences():
    assert mattr(list("abab"), 2)["value"] == 1.0
    assert mattr(list("abab"), 3)["value"] == pytest.approx(2 / 3, abs=1e-6)
    assert mattr(list("aaaa"), 2)["value"] == 0.5
    r = mattr(list("abc"), 4)
    assert r["status"] == "insufficient_sample" and r["value"] is None and r["windows"] == 0


def test_ngrams_never_cross_paragraph_sentence_punctuation_or_dialogue(make_corpus):
    _, corpus, _ = make_corpus([[
        "The red kite flew",
        "high above. Stone walls stood, grey and cold.",
        "“Grey stone,” said Ann.",
    ]])
    surface, *_ = index_ngrams(corpus, 1, 5)
    bigrams = set(surface[2])
    assert ("kite", "flew") in bigrams
    assert ("flew", "high") not in bigrams          # paragraph boundary
    assert ("above", "stone") not in bigrams        # sentence boundary
    assert ("stood", "grey") not in bigrams         # punctuation boundary
    assert ("stone", "said") not in bigrams         # dialogue/narration boundary
    assert ("grey", "stone") in bigrams


def test_exact_counts_rates_dispersion_and_nested_suppression(make_corpus):
    doc, corpus, cfg = make_corpus([
        ["The smell of wet iron filled the yard.", "Later the smell of wet iron returned."],
        ["Again the smell of wet iron hung there.", "Nothing else happened that day."],
        ["A quiet chapter without the phrase."],
    ])
    res = lexical.analyze(corpus, cfg)
    total = corpus.total_words
    ev = [e for e in res.evidence if e.pattern_id == "LEX01-NGRAM"]
    labels = {e.label: e for e in ev}
    assert "smell of wet iron" in labels or "the smell of wet iron" in labels
    top = labels.get("the smell of wet iron") or labels["smell of wet iron"]
    assert len(top.hits) == 3
    assert {h.paragraph_id[:5] for h in top.hits} == {"S0001", "S0002"}
    # nested sub-phrases fully contained in the longer group are not reported separately
    assert "wet iron" not in labels and "of wet iron" not in labels
    assert res.metrics["nested_ngrams_suppressed"] >= 3
    # rate per 10,000 eligible words is computed in pipeline; check denominator here
    assert total == res.metrics["eligible_words"] == sum(corpus.section_words.values())


def test_pattern_matcher_offsets_are_exact(make_corpus):
    doc, corpus, cfg = make_corpus([["She was very tired, really tired."]])
    res = lexical.analyze(corpus, cfg)
    e = next(e for e in res.evidence if e.pattern_id == "LEXP-INTENSIFIER")
    text = doc.block_index()["S0001-P0001"].text
    assert [text[h.start:h.end] for h in e.hits] == ["very", "really"]
    assert not e.promoted  # 2 hits < promote threshold 3


def test_stopword_only_phrases_not_promoted(make_corpus):
    _, corpus, cfg = make_corpus([["It was all of it.", "It was all of it.", "It was all of it."]])
    res = lexical.analyze(corpus, cfg)
    assert not [e for e in res.evidence if e.pattern_id == "LEX01-NGRAM"]
    assert res.metrics["recurring_ngrams_ge_threshold"]["4"] >= 1  # counts retained in data
