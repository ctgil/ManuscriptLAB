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


# ---------------------------------------------------------------- quality iteration 1 (items 1, 2, 5)
def _lex(make_corpus, paras, **over):
    from manuscriptlab.analyzers import lexical
    from manuscriptlab.config import load_config
    cfg = load_config()
    for k, v in over.items():
        cfg["lexical"][k] = v
    doc, corpus, cfg = make_corpus([paras], cfg)
    return doc, lexical.analyze(corpus, cfg)


FAMILY_PARAS = [  # "at the edge of the" (3) and "the edge of the" (4) overlap but neither nests the other entirely
    "She stood at the edge of the field.", "He sat at the edge of the river.",
    "They ran to the edge of the field.", "Rain fell at the edge of the yard.",
]


def test_overlapping_ngrams_become_one_family_with_member_counts_preserved(make_corpus):
    doc, res = _lex(make_corpus, FAMILY_PARAS)
    fams = [e for e in res.evidence if e.pattern_id == "LEX01-FAMILY"]
    assert len(fams) == 1
    fam = fams[0]
    assert fam.promoted and len(fam.hits) == 4                      # one merged span per passage
    blocks = doc.block_index()
    assert all("edge of the" in blocks[h.paragraph_id].text[h.start:h.end] for h in fam.hits)
    members = {m["label"]: m["count"] for m in fam.extra["members"]}
    assert members == {"the edge of the": 4, "at the edge of the": 3}
    assert fam.extra["member_occurrences_total"] == sum(members.values())
    # members stay as measurement records (not promoted), referencing the family
    mem = [e for e in res.evidence if e.pattern_id == "LEX01-NGRAM" and e.extra.get("family") == fam.label]
    assert {e.label for e in mem} == set(members) and not any(e.promoted for e in mem)
    assert res.metrics["ngram_families"]["families"] == 1


def test_non_overlapping_phrases_are_not_merged(make_corpus):
    doc, res = _lex(make_corpus, ["The smell of wet iron rose.", "The smell of wet iron hung.", "The smell of wet iron stayed.",
                                  "A red kite circled low.", "A red kite circled high.", "A red kite circled east."])
    assert not [e for e in res.evidence if e.pattern_id == "LEX01-FAMILY"]


@pytest.mark.parametrize("paras,label,category", [
    (["“Go,” Mara said quietly.", "“Stay,” Mara said again.", "“Now,” Mara said."], "mara said", "dialogue_tag"),
    (["She looked at the clock.", "He looked at the gate.", "They looked at the dog."], "looked at the", "grammatical_common"),
    (["They drove the gravel lane home.", "The gravel lane was empty.", "Snow drifted on the gravel lane."], "the gravel lane", "story_term"),
    (["Mara kept walking.", "Mara kept quiet.", "Mara kept the lamp lit."], "mara kept", "character_name"),
    (["The smell of wet iron rose.", "The smell of wet iron hung.", "The smell of wet iron stayed."], "the smell of wet iron", None),
])
def test_phrase_ranking_categories(make_corpus, paras, label, category):
    doc, res = _lex(make_corpus, paras)
    e = next(e for e in res.evidence if e.pattern_id in {"LEX01-NGRAM", "LEX01-FAMILY"} and e.promoted
             and e.label.casefold() == label)
    assert e.extra.get("rank_category") == category
    assert len(e.hits) == 3          # measurement unchanged regardless of category


def test_configured_story_terms_are_story_terms(make_corpus):
    doc, res = _lex(make_corpus, ["She checked the sluice twice.", "He opened the sluice twice.", "The sluice twice jammed."],
                    story_terms=["sluice"])
    e = next(e for e in res.evidence if e.promoted and e.label.casefold() == "the sluice twice")
    assert e.extra["rank_category"] == "story_term"


def test_display_label_reattaches_contractions():
    from manuscriptlab.analyzers.lexical import display_label
    assert display_label(("did", "n't", "look")) == "didn't look"
    assert display_label(("i", "'ve", "got")) == "i've got"


def test_local_echo_clusters_within_sentence_window(make_corpus):
    paras = ["The lantern swung. She raised the lantern higher. The lantern guttered.",   # 3 within 3 sentences
             "Rain came. The road flooded. Trees bent. Wind rose. Night fell. Dogs barked. The lantern was dark."]
    doc, res = _lex(make_corpus, paras)
    e = next(e for e in res.evidence if e.pattern_id == "LEX01-LOCAL-ECHO")
    assert [c["lemma"] for c in e.extra["clusters"]] == ["lantern"]
    assert e.extra["clusters"][0]["count"] == 3 and len(e.hits) == 3 and {h.group for h in e.hits} == {1}


def test_local_echo_window_is_configurable(make_corpus):
    paras = ["The lantern swung. Rain came. The road flooded. The lantern dimmed. Trees bent. Wind rose. The lantern died."]
    doc, res = _lex(make_corpus, paras, local_echo={"sentence_window": 3, "min_count": 3})
    assert not [e for e in res.evidence if e.pattern_id == "LEX01-LOCAL-ECHO"]
    doc, res = _lex(make_corpus, paras, local_echo={"sentence_window": 7, "min_count": 3})
    assert [e for e in res.evidence if e.pattern_id == "LEX01-LOCAL-ECHO"]


def test_clusters_helper():
    from manuscriptlab.analyzers.lexical import clusters
    assert clusters([0, 1, 2, 10, 11, 30], 3, 3) == [(0, 2)]
    assert clusters([0, 1, 2, 3, 4], 3, 3) == [(0, 4)]           # overlapping windows merge
    assert clusters([0, 5, 10], 3, 2) == []
