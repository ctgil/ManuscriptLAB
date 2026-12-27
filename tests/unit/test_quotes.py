from manuscriptlab.quotes import quote_spans, sentence_mode


def test_curly_pairs_and_apostrophes_ignored():
    t = "“You’re late,” Tomas said."
    assert quote_spans(t, None) == [[0, 14, "dialogue"]]
    assert sentence_mode(t, 0, len(t), quote_spans(t, None)) == "mixed"
    assert sentence_mode(t, 0, 14, quote_spans(t, None)) == "dialogue"


def test_nested_single_quotes_inside_double():
    t = "“It says ‘Harrow, paid,’” he said."
    assert quote_spans(t, None) == [[0, 25, "dialogue"]]


def test_multi_paragraph_quotation_continues_only_with_reopening():
    assert quote_spans("“So who paid?", "“And why?”") == [[0, 13, "dialogue-continues"]]
    assert quote_spans("“So who paid?", "Narration follows.") == [[0, 13, "uncertain"]]
    assert quote_spans("“So who paid?", None) == [[0, 13, "uncertain"]]


def test_stray_closer_is_uncertain():
    t = "He waited.” Then nothing."
    spans = quote_spans(t, None)
    assert spans == [[0, 11, "uncertain"]]
    assert sentence_mode(t, 0, 11, spans) == "unknown"
    assert sentence_mode(t, 12, len(t), spans) == "narration"


def test_straight_quotes_paired_by_context():
    t = 'He said "maybe the son" and shrugged.'
    assert quote_spans(t, None) == [[8, 23, "dialogue"]]


def test_ambiguous_straight_quote_is_uncertain():
    t = 'A"b"c'
    assert all(s[2] == "uncertain" for s in quote_spans(t, None))


def test_no_quotes_is_narration():
    t = "Plain narration only."
    assert quote_spans(t, None) == []
    assert sentence_mode(t, 0, len(t), []) == "narration"
