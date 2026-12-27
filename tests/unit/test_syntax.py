"""Structural detectors tested against the ACTUAL installed parser (en_core_web_md 3.8.0).
Each positive has near misses. Known parser limitations are asserted explicitly, not hidden."""
import pytest

from manuscriptlab.analyzers import syntax

pytestmark = pytest.mark.spacy


def matches(make_corpus, sentence, pattern_id):
    doc, corpus, cfg = make_corpus([[sentence]])
    res = syntax.analyze(corpus, cfg)
    text = doc.block_index()["S0001-P0001"].text
    return [text[h.start:h.end] for e in res.evidence if e.pattern_id == pattern_id for h in e.hits]


@pytest.mark.parametrize("sentence,expected", [
    ("Before she reached the gate, Mara stopped.", ["Before she reached the gate"]),
    ("When the bell rang, Tomas stood.", ["When the bell rang"]),
    ("While the dog slept, Tomas read the ledger aloud.", ["While the dog slept"]),
    ("As soon as the bell rang, she left.", ["As soon as the bell rang"]),
    ("Before dawn, the yard was quiet.", []),             # prepositional near miss
    ("After that, nobody spoke.", []),                    # prepositional near miss
    ("When did you arrive at the yard?", []),             # question, not a clause opener
    ("She left before he arrived.", []),                  # not sentence-initial
    ("“Before she reached the gate, I left,” Mara said.", []),  # dialogue excluded
])
def test_syn01_temporal_opener(make_corpus, sentence, expected):
    assert matches(make_corpus, sentence, "SYN01-TEMPORAL-OPENER") == expected


@pytest.mark.parametrize("sentence,expected", [
    ("Turning to the window, Mara sat down.", ["Turning to the window"]),
    ("He paused, brushing the flour from his sleeve.", ["brushing the flour from his sleeve"]),
    ("Exhausted by the climb, she sat.", ["Exhausted by the climb"]),
    ("Running is fun.", []),
    ("She kept running to the gate.", []),
])
def test_syn02_participial(make_corpus, sentence, expected):
    assert matches(make_corpus, sentence, "SYN02-PARTICIPIAL") == expected


@pytest.mark.parametrize("sentence,expected", [
    ("It was not fear but fatigue.", ["not fear but fatigue"]),
    ("It wasn’t fear but fatigue.", ["n’t fear but fatigue"]),
    ("She did not go.", []),
    ("She went, but not far.", []),
])
def test_syn03_negative_contrast(make_corpus, sentence, expected):
    assert matches(make_corpus, sentence, "SYN03-NEG-CONTRAST") == expected


@pytest.mark.parametrize("sentence,expected", [
    ("She checked the lock, the window, and the stove.", ["the lock, the window, and the stove"]),
    ("She checked the lock and the window.", []),
])
def test_syn03_triple(make_corpus, sentence, expected):
    assert matches(make_corpus, sentence, "SYN03-TRIPLE") == expected


@pytest.mark.parametrize("sentence,expected", [
    ("She noticed the bolt was already drawn.", ["noticed the bolt was already drawn"]),
    ("She heard that he had gone.", ["heard that he had gone"]),
    ("Mara watched it until it drifted east.", []),
    # Known parser limitation: 'settle' is tagged as a noun object, so no clausal complement.
    # The lexical cross-check (LEXP-FILTER-LEX) still records 'felt'.
    ("She felt the cold settle in her chest.", []),
])
def test_syn05_filter(make_corpus, sentence, expected):
    assert matches(make_corpus, sentence, "SYN05-FILTER") == expected


def test_syn04_opener_burst(make_corpus):
    doc, corpus, cfg = make_corpus([["She ran. She hid. She waited. The end came. Then rain."]])
    res = syntax.analyze(corpus, cfg)
    e = next(e for e in res.evidence if e.pattern_id == "SYN04-OPENER-BURST:she")
    assert len(e.hits) == 3


def test_syn04_dialogue_openers_ignored(make_corpus):
    doc, corpus, cfg = make_corpus([["“She ran.”", "“She hid.”", "“She waited.”"]])
    res = syntax.analyze(corpus, cfg)
    assert not [e for e in res.evidence if e.rule_id == "SYN04"]


def test_fingerprints_and_prefixes_recorded(make_corpus):
    _, corpus, cfg = make_corpus([["Before she reached the gate, Mara stopped. She ran home."]])
    m = syntax.analyze(corpus, cfg).metrics
    fps = {x["fingerprint"] for x in m["dependency_fingerprint_top"]}
    assert "VERB(advcl,nsubj,ROOT)" in fps
    assert m["pos_prefix_top"]["3"]


@pytest.mark.parametrize("sentence,expected", [
    # complement BEFORE the filter verb (first real-manuscript diagnose failed with an inverted span here)
    ("The door was locked, she realized.", ["The door was locked, she realized"]),
    ("It was over, he knew.", ["It was over, he knew"]),
    ("The house was empty, Mara noticed.", ["The house was empty, Mara noticed"]),
])
def test_syn05_fronted_complement_spans_forward(make_corpus, sentence, expected):
    assert matches(make_corpus, sentence, "SYN05-FILTER") == expected


TRICKY = [
    "The door was locked, she realized.", "Something was wrong, she thought, and the dog barked.",
    "He would not come back, she decided, not tonight and not tomorrow.", "Tired, cold, and hungry, she sat.",
    "She knew, and he knew, and the dog knew.", "Not the gate but the wall, she thought.",
    "“Was it over?” she wondered.", "Over, she thought. Over and done.", "When, she wondered, had it begun?",
    "Turning, she saw it, and knowing it, she ran.", "It was not cold, but wet, and grey, and long.",
    "What she felt, she could not say.", "Whether he came or not, she decided, did not matter.",
]


def test_all_analyzer_hits_are_forward_and_in_range(make_corpus):
    """Every hit from every analyzer: 0 <= start < end <= len(paragraph), inside its sentence."""
    from manuscriptlab.analyzers import lexical, style
    doc, corpus, cfg = make_corpus([TRICKY, [" ".join(TRICKY)]])
    blocks = doc.block_index()
    n = 0
    for mod in (syntax, lexical, style):
        for e in mod.analyze(corpus, cfg).evidence:
            for h in e.hits:
                b = blocks[h.paragraph_id]
                assert 0 <= h.start < h.end <= len(b.text), (e.pattern_id, h)
                if h.sentence_id:
                    s = next(x for x in b.sentences if x.sentence_id == h.sentence_id)
                    assert s.start <= h.start and h.end <= s.end, (e.pattern_id, h)
                n += 1
    assert n > 0
