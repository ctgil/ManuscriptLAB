"""Quality iteration 1: chapter densities (item 6), local clusters (item 5), category ranking (item 2)."""
import pytest

from manuscriptlab.analyzers import lexical, style, syntax
from manuscriptlab.pipeline import build_evidence

pytestmark = pytest.mark.spacy

FILL = "The road ran north past the barns and the low fields toward the river."


def _records(make_corpus, chapters):
    doc, corpus, cfg = make_corpus(chapters)
    results = [m.analyze(corpus, cfg) for m in (lexical, syntax, style)]
    return doc, corpus, build_evidence("RUN-T", doc, corpus, results, cfg)


def test_chapter_density_normalizes_by_section_length(make_corpus):
    ch1 = ["The smell of wet iron rose.", "The smell of wet iron hung.", "The smell of wet iron stayed."]  # short chapter
    ch2 = [FILL] * 20 + ["The smell of wet iron came back."]                                                # long chapter
    doc, corpus, recs = _records(make_corpus, [ch1, ch2])
    r = next(r for r in recs if r["label"] == "the smell of wet iron")
    d = r["section_density"]
    s1, s2 = corpus.section_ids
    assert d["per_section"][s1] == round(3 * 1000 / corpus.section_words[s1], 3)
    assert d["per_section"][s2] == round(1 * 1000 / corpus.section_words[s2], 3)
    assert d["max_section"] == s1 and d["peak_sections"] == [s1]
    assert d["overall"] == round(4 * 1000 / corpus.total_words, 3)
    assert r["occurrence_total"] == 4                       # raw count untouched


def test_local_clusters_sentence_and_paragraph_windows(make_corpus):
    ch = ["The smell of wet iron rose. The smell of wet iron hung. The smell of wet iron stayed."] + [FILL] * 15 \
        + ["The smell of wet iron returned."]
    doc, corpus, recs = _records(make_corpus, [ch])
    lc = next(r for r in recs if r["label"] == "the smell of wet iron")["local_clusters"]
    assert lc["sentence_window"]["clusters"] == 1 and lc["sentence_window"]["max_cluster"] == 3
    assert lc["paragraph_window"]["max_cluster"] == 3
    assert lc["sentence_window"]["top"][0]["first_paragraph"] == lc["sentence_window"]["top"][0]["last_paragraph"]


def test_category_weight_lowers_rank_but_not_measurement(make_corpus):
    ch = ["“Go,” Mara said.", "“Stay,” Mara said.", "“Now,” Mara said.", "“Wait,” Mara said.",
          "The smell of wet iron rose.", "The smell of wet iron hung.", "The smell of wet iron stayed."]
    doc, corpus, recs = _records(make_corpus, [ch])
    tag = next(r for r in recs if r["label"] == "mara said")
    motif = next(r for r in recs if r["label"] == "the smell of wet iron")
    assert tag["rank_adjustment"] == {"category": "dialogue_tag", "weight": 0.3}
    assert motif["rank_adjustment"] is None
    assert tag["occurrence_total"] == 4 and tag["promoted"]   # still measured and promoted
    assert motif["rank"] < tag["rank"]                         # but ranked below the distinctive phrase


def test_downweighted_records_not_selected_unless_configured(make_corpus):
    ch = ["She stood. She waited. She left. She turned.", "“Go,” Mara said.", "“Stay,” Mara said.", "“Now,” Mara said."]
    doc, corpus, recs = _records(make_corpus, [ch])
    tag = next(r for r in recs if r["label"] == "mara said")
    burst = next(r for r in recs if r["pattern_id"] == "SYN04-OPENER-BURST:she")
    assert tag["promoted"] and burst["promoted"] and not tag["selected"] and not burst["selected"]
    doc, corpus, cfg = make_corpus([ch])
    cfg["ranking"]["select_downweighted"] = True
    recs2 = build_evidence("RUN-T", doc, corpus, [m.analyze(corpus, cfg) for m in (lexical, syntax, style)], cfg)
    assert next(r for r in recs2 if r["pattern_id"] == "SYN04-OPENER-BURST:she")["selected"]


# --------------------------------------------------------------- D51 sparse, scattered filler/intensifiers
def _lex02(recs, pattern="LEXP-INTENSIFIER"):
    return next(r for r in recs if r["pattern_id"] == pattern)


def test_sparse_scattered_intensifiers_stay_listed_but_take_no_review_slot(make_corpus):
    # three single uses, each in its own chapter of ~2,800 words: far below 0.5 per 1,000 and never bunched
    pad = [FILL] * 200
    chapters = [[*pad[:100], "It was a very cold night.", *pad[100:]],
                [*pad[:100], "The barn was really quiet.", *pad[100:]],
                [*pad[:100], "The water was extremely clear.", *pad[100:]]]
    _, _, recs = _records(make_corpus, chapters)
    r = _lex02(recs)
    assert r["occurrence_total"] == 3 and r["promoted"]
    assert r["section_density"]["overall"] < 0.5
    assert r["rank_adjustment"] == {"category": "sparse_scattered", "weight": 0.3}
    assert not r["selected"]


def test_clustered_intensifiers_are_still_selected(make_corpus):
    ch = ["It was a very cold night.", "The barn was really quiet.", "The water was extremely clear.", *[FILL] * 200]
    _, _, recs = _records(make_corpus, [ch])
    r = _lex02(recs)
    assert r["local_clusters"]["sentence_window"]["clusters"] >= 1
    assert r["rank_adjustment"] is None and r["selected"]


def test_sparse_rule_applies_only_to_configured_rules(make_corpus):
    pad = [FILL] * 200
    chapters = [[*pad[:100], "It was a very cold night.", *pad[100:]],
                [*pad[:100], "The barn was really quiet.", *pad[100:]],
                [*pad[:100], "The water was extremely clear.", *pad[100:]]]
    doc, corpus, cfg = make_corpus(chapters)
    cfg["ranking"]["sparse_rules"] = []
    recs = build_evidence("RUN-T", doc, corpus, [m.analyze(corpus, cfg) for m in (lexical, syntax, style)], cfg)
    assert _lex02(recs)["rank_adjustment"] is None and _lex02(recs)["selected"]
