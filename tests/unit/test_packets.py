"""Quality iteration 1: sentence-level excerpts (item 7) and representative selection (item 8)."""
import json

import pytest

from manuscriptlab.analyzers import lexical, style, syntax
from manuscriptlab.editorial.packets import PacketBuilder
from manuscriptlab.editorial.validate import validate_response
from manuscriptlab.pipeline import build_evidence

pytestmark = pytest.mark.spacy
FILL = ("The road ran north past the barns and the low fields toward the river, where the willows leaned over "
        "the water and the light came late in the morning and left early in the evening, every day the same.")


def _setup(make_corpus, chapters, label):
    doc, corpus, cfg = make_corpus(chapters)
    recs = build_evidence("RUN-T", doc, corpus, [m.analyze(corpus, cfg) for m in (lexical, syntax, style)], cfg)
    for r, d in zip(recs, [d for res in [m.analyze(corpus, cfg) for m in (lexical, syntax, style)] for d in res.evidence]):
        pass
    e = next(r for r in recs if r["label"] == label)
    return doc, cfg, e, PacketBuilder(doc, recs, cfg, "RUN-T")


CH1 = ["Mara crossed the yard. The smell of wet iron rose from the pump. She did not stop.",
       FILL + " " + FILL + " " + FILL,                                      # long paragraph (> 80 words)
       "Tomas waited. The smell of wet iron was everywhere that night. He counted the lamps."]
CH2 = [FILL + " " + FILL, "“The smell of wet iron,” Tomas said, “always means rain.”", FILL,
       "Later the smell of wet iron came back. The smell of wet iron filled the shed. The smell of wet iron stayed.",
       FILL, FILL]


def test_excerpts_are_complete_sentences_with_adjacent_context(make_corpus):
    doc, cfg, e, pb = _setup(make_corpus, [CH1, CH2], "the smell of wet iron")
    p = pb.evidence_packet(e, "PK-001")
    blocks = doc.block_index()
    view = p["model_view"]
    sentence_entries = {(a["paragraph_id"], a["start"], a["end"]) for a in view["anchor_menu"] if a["kind"] == "sentence"}
    for occ in (a for a in view["anchor_menu"] if a["kind"] == "occurrence"):
        sent = next(s for s in blocks[occ["paragraph_id"]].sentences if s.start <= occ["start"] and occ["end"] <= s.end)
        assert (occ["paragraph_id"], sent.start, sent.end) in sentence_entries     # full sentence supplied
    for x in view["excerpts"]:
        for s in x["sentences"]:
            assert blocks[s["paragraph_id"]].text[s["start"]:s["end"]] == s["text"]
        assert any(s["role"] == "match" for s in x["sentences"])
    assert "passages" not in view


def test_short_paragraph_whole_long_paragraph_windowed(make_corpus):
    doc, cfg, e, pb = _setup(make_corpus, [CH1, CH2], "the smell of wet iron")
    p = pb.evidence_packet(e, "PK-001")
    blocks = doc.block_index()
    first = blocks[p["supplied_paragraphs"][0]]
    assert first.text.startswith("Mara crossed the yard")
    assert p["supplied_spans"][first.paragraph_id] == [[0, len(first.text)]]    # short paragraph supplied whole
    long_pid = next(b.paragraph_id for b in doc.included_blocks() if b.text.startswith(FILL[:20]) and len(b.text) > 400) \
        if hasattr(doc, "included_blocks") else None
    for pid, spans in p["supplied_spans"].items():
        if len(blocks[pid].text.split()) > 80:
            covered = sum(b - a for a, b in spans)
            assert covered < len(blocks[pid].text)                               # long paragraph only windowed


def test_representative_selection_labels(make_corpus):
    doc, cfg, e, pb = _setup(make_corpus, [CH1, CH2], "the smell of wet iron")
    cfg["editorial"]["packet_occurrences"] = 5
    p = pb.evidence_packet(e, "PK-001")
    occ = [a for a in p["model_view"]["anchor_menu"] if a["kind"] == "occurrence"]
    sel = {a["selection"] for a in occ}
    assert {"concentrated", "possibly_intentional", "typical"} <= sel
    conc = [a for a in occ if a["selection"] == "concentrated"]
    assert all(doc.block_index()[a["paragraph_id"]].text.startswith("Later") for a in conc)   # the 3-in-a-row cluster
    assert any(a["selection"] == "possibly_intentional" and "Tomas said" in doc.block_index()[a["paragraph_id"]].text
               for a in occ)                                                                   # dialogue use
    assert p["selection_mix"]["concentrated"] == 2 and sum(p["selection_mix"].values()) == 5
    assert "concentrated" in p["notes"][0] and "typical" in p["notes"][0]


def test_anchor_outside_supplied_spans_rejected(make_corpus):
    doc, cfg, e, pb = _setup(make_corpus, [CH1, CH2], "the smell of wet iron")
    p = pb.evidence_packet(e, "PK-001")
    blocks = doc.block_index()
    pid, spans = next((pid, sp) for pid, sp in p["supplied_spans"].items() if sp != [[0, len(blocks[pid].text)]])
    text = blocks[pid].text
    a0 = 0 if spans[0][0] > 0 else spans[-1][1] + 1
    hidden = text[a0:a0 + min(20, spans[0][0] if spans[0][0] > 0 else 20)]
    f = {"rule_id": "LEX01", "evidence_ids": [e["evidence_id"]], "anchors": [{"paragraph_id": pid, "start": a0,
         "end": a0 + len(hidden), "quote": hidden}], "severity": "low", "assessment": "x", "recommendation": "y",
         "example_revision": None, "uncertainty": "z"}
    raw = json.dumps({"schema_version": "1.0", "packet_id": "PK-001", "findings": [f], "abstentions": []})
    r = validate_response(raw, p, blocks, "RUN-T", 8, 65536)
    assert r.rejected[0]["reason"] == "anchor outside supplied spans"


def test_excerpts_do_not_cross_sections(make_corpus):
    doc, cfg, e, pb = _setup(make_corpus, [CH1, CH2], "the smell of wet iron")
    p = pb.evidence_packet(e, "PK-001")
    sec = {b.paragraph_id: b.section_id for b in doc.block_index().values()}
    for x in p["model_view"]["excerpts"]:
        assert len({sec[s["paragraph_id"]] for s in x["sentences"]}) == 1
