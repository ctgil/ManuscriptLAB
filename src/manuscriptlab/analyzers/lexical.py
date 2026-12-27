"""Lexical analyzer: n-grams (surface and lemma), rule patterns, concordance data, dispersion, MATTR.

Definitions (also in docs/taxonomy.md):
* word = spaCy token (en_core_web_md tokenizer) that is not whitespace and contains >=1
  alphanumeric character. Contractions split per spaCy ("didn't" -> "did", "n't").
* n-gram run = maximal sequence of contiguous word tokens within ONE sentence that is not
  interrupted by a punctuation token and whose tokens share one quote label
  (narration / dialogue / uncertain). N-grams therefore never cross paragraph, sentence,
  punctuation or dialogue/narration boundaries.
* surface key = casefolded token text with curly apostrophes normalized to "'" (analysis
  normalization only; quotes in evidence always come from canonical display text).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from ..config import RULES_DIR, sha256_obj
from ..nlp import Tok
from .common import AnalyzerResult, Corpus, EvidenceDraft, Hit, rate

ID, VERSION = "lexical", "0.1.0"


def norm(t: Tok) -> str:
    return t.text.casefold().replace("’", "'")


def runs(tokens: list[Tok]) -> list[list[Tok]]:
    out, cur = [], []
    for t in tokens:
        if t.is_space:
            continue
        if not t.is_word or (cur and t.label != cur[-1].label):
            if cur:
                out.append(cur)
            cur = [t] if t.is_word else []
            continue
        cur.append(t)
    if cur:
        out.append(cur)
    return out


def _is_stop(w: str) -> bool:
    from spacy.lang.en.stop_words import STOP_WORDS
    return w in STOP_WORDS or not any(c.isalnum() for c in w)


def mattr(tokens: list[str], window: int, stride: int = 1) -> dict:
    if len(tokens) < window:
        return {"value": None, "status": "insufficient_sample", "tokens": len(tokens), "window": window,
                "stride": stride, "windows": 0}
    vals = []
    counts: Counter = Counter(tokens[:window])
    vals.append(len(counts) / window)
    for i in range(1, len(tokens) - window + 1):
        out_t, in_t = tokens[i - 1], tokens[i + window - 1]
        counts[out_t] -= 1
        if counts[out_t] == 0:
            del counts[out_t]
        counts[in_t] += 1
        if i % stride == 0:
            vals.append(len(counts) / window)
    return {"value": round(sum(vals) / len(vals), 6), "status": "ok", "tokens": len(tokens), "window": window,
            "stride": stride, "windows": len(vals)}


def load_patterns() -> dict:
    return json.loads((RULES_DIR / "patterns.json").read_text(encoding="utf-8"))


def index_ngrams(corpus: Corpus, nmin: int, nmax: int):
    """Surface/lemma n-gram hit index plus the eligible word streams (see module docstring)."""
    surface: dict[int, dict[tuple, list[Hit]]] = {n: defaultdict(list) for n in range(nmin, nmax + 1)}
    lemma: dict[int, dict[tuple, list[Hit]]] = {n: defaultdict(list) for n in range(nmin, nmax + 1)}
    lemma_forms: dict[int, dict[tuple, set]] = {n: defaultdict(set) for n in range(nmin, nmax + 1)}
    stop: dict[tuple, bool] = {}
    word_stream: list[str] = []
    section_streams: dict[str, list[str]] = defaultdict(list)
    for p, s in corpus.sentences():
        for t in s.tokens:
            if t.is_word:
                word_stream.append(norm(t))
                section_streams[p.section_id].append(norm(t))
        for r in runs(s.tokens):
            for n in range(nmin, nmax + 1):
                for i in range(len(r) - n + 1):
                    g = r[i:i + n]
                    h = corpus.hit(p, s, g[0].start, g[-1].end)
                    key = tuple(norm(t) for t in g)
                    surface[n][key].append(h)
                    stop[key] = all(t.is_stop for t in g)
                    lemma[n][tuple(t.lemma for t in g)].append(h)
                    lemma_forms[n][tuple(t.lemma for t in g)].add(key)

    return surface, lemma, lemma_forms, stop, word_stream, section_streams


def analyze(corpus: Corpus, cfg: dict) -> AnalyzerResult:
    lc = cfg["lexical"]
    patterns = load_patterns()
    config_sha = sha256_obj({"lexical": lc, "patterns": patterns})
    nmin, nmax = lc["ngram_min"], lc["ngram_max"]
    surface, lemma, lemma_forms, stop, word_stream, section_streams = index_ngrams(corpus, nmin, nmax)
    total = corpus.total_words
    per = lc["rate_per"]
    evidence: list[EvidenceDraft] = []
    # ---- LEX01: recurring distinctive surface n-grams (n >= promote_min_n), nested suppression
    cands = []
    for n in range(max(2, lc["promote_min_n"]), nmax + 1):
        for key, hits in surface[n].items():
            content = sum(1 for w in key if not _is_stop(w))
            # Promote only phrases with >=2 content words, or n>=3 with >=1 content word.
            if len(hits) >= lc["promote_min_count"] and not stop[key] and (content >= 2 or (n >= 3 and content >= 1)):
                cands.append((n, key, hits))
    cands.sort(key=lambda c: (-c[0], -len(c[2]), c[1]))
    kept: list[tuple[int, tuple, list[Hit]]] = []
    kept_spans: dict[str, list[tuple[int, int]]] = defaultdict(list)
    suppressed = 0

    def covered(h: Hit) -> bool:
        return any(a <= h.start and h.end <= b for a, b in kept_spans[h.paragraph_id])

    for n, key, hits in cands:
        if all(covered(h) for h in hits):
            suppressed += 1
            continue
        kept.append((n, key, hits))
        for h in hits:
            kept_spans[h.paragraph_id].append((h.start, h.end))
    for n, key, hits in kept:
        evidence.append(EvidenceDraft(ID, "LEX01", "LEX01-NGRAM", " ".join(key), "manuscript",
                                      sorted(hits, key=lambda h: h.order), True, specificity=min(1.0, 0.3 + 0.15 * n),
                                      extra={"n": n, "key_type": "surface"}))
    # Lemma n-grams whose surface forms vary (structural variants of the same phrase)
    for n in range(max(2, lc["promote_min_n"]), nmax + 1):
        for key, hits in lemma[n].items():
            if len(hits) < lc["promote_min_count"]:
                continue
            if len(lemma_forms[n][key]) < 2:
                continue  # identical surface forms are already covered by surface n-grams
            if all(covered(h) for h in hits):
                continue
            evidence.append(EvidenceDraft(ID, "LEX01", "LEX01-LEMMA", "lemma: " + " ".join(key), "manuscript",
                                          sorted(hits, key=lambda h: h.order), False, specificity=0.3,
                                          notes=["Lemma grouping of surface variants; audit only in v0.1."],
                                          extra={"n": n, "key_type": "lemma"}))
    # ---- Rule patterns
    pattern_hits: dict[str, list[Hit]] = {p["pattern_id"]: [] for p in patterns["patterns"]}
    compiled = [(p, re.compile(p["regex"], re.I)) for p in patterns["patterns"]]
    for para in corpus.paragraphs:
        for pat, rx in compiled:
            if pat["scope"] == "paragraph":
                for m in rx.finditer(para.text):
                    sent = next((s for s in para.sentences if s.sentence.start <= m.start() < s.sentence.end), None)
                    pattern_hits[pat["pattern_id"]].append(corpus.hit(para, sent, m.start(), m.end()))
            else:
                for s in para.sentences:
                    for m in rx.finditer(s.sentence.text):
                        a = s.sentence.start + m.start()
                        pattern_hits[pat["pattern_id"]].append(corpus.hit(para, s, a, a + (m.end() - m.start())))
    for pat in patterns["patterns"]:
        hits = sorted(pattern_hits[pat["pattern_id"]], key=lambda h: h.order)
        if not hits:
            continue
        min_count = pat.get("min_count", lc["promote_min_count"])
        evidence.append(EvidenceDraft(ID, pat["rule_id"], pat["pattern_id"], pat["description"], "manuscript", hits,
                                      bool(pat["promote"]) and len(hits) >= min_count, pat["specificity"],
                                      notes=[pat["false_positive_notes"]]))
    # ---- MATTR (descriptive only, LEX03)
    m_all = mattr(word_stream, lc["mattr_window"], lc["mattr_stride"])
    m_sec = {sid: mattr(section_streams.get(sid, []), lc["mattr_window"], lc["mattr_stride"]) for sid in corpus.section_ids}
    evidence.append(EvidenceDraft(ID, "LEX03", "LEX03-MATTR", "Moving-average type-token ratio", "manuscript", [], False, 0.1,
                                  notes=["Descriptive cue only; diversity is not a quality ranking."],
                                  metric={"name": "MATTR", "value": m_all["value"], "denominator": m_all["window"],
                                          "denominator_unit": "word tokens per window", "rate": None, "rate_per": None},
                                  extra={"per_section": m_sec}))
    uni = surface.get(1, {})
    top_content = sorted(((k[0], len(v)) for k, v in uni.items() if not stop[k]), key=lambda x: (-x[1], x[0]))[:30]
    metrics = {
        "eligible_words": total,
        "word_definition": "spaCy token with >=1 alphanumeric char, excluding whitespace; contractions split per tokenizer",
        "types_casefolded": len(uni),
        "ngram_types": {str(n): len(surface[n]) for n in surface},
        "ngram_tokens": {str(n): sum(len(v) for v in surface[n].values()) for n in surface},
        "recurring_ngrams_ge_threshold": {str(n): sum(1 for k, v in surface[n].items() if len(v) >= lc["promote_min_count"]) for n in surface},
        "promoted_ngram_groups": len(kept),
        "nested_ngrams_suppressed": suppressed,
        "top_content_unigrams": [{"word": w, "count": c, "rate_per_10000": rate(c, total, per)} for w, c in top_content],
        "mattr": m_all,
        "mattr_per_section": m_sec,
        "mattr_policy": lc["mattr_dialogue_policy"],
        "pattern_counts": {k: len(v) for k, v in sorted(pattern_hits.items())},
    }
    coverage = {"eligible_words": total, "processed_words": len(word_stream), "eligible_sentences": corpus.total_sentences,
                "processed_sentences": corpus.total_sentences, "skipped": "headings, scene breaks, excluded sections"}
    return AnalyzerResult(ID, VERSION, config_sha, metrics, evidence, [], coverage)
