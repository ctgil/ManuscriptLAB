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
from .common import AnalyzerResult, Corpus, EvidenceDraft, Hit, clusters, rate

ID, VERSION = "lexical", "0.2.0"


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


def display_label(key: tuple) -> str:
    """Readable label from a surface key: re-attach split contractions ("did n't" -> "didn't")."""
    return re.sub(r" (n't|n\u2019t|'\w+|\u2019\w+)\b", r"\1", " ".join(key))


def load_categories() -> dict:
    return json.loads((RULES_DIR / "lexical_categories.json").read_text(encoding="utf-8"))


def categorize(key: tuple, pos: tuple, lemmas: tuple, cats: dict, cfg_lex: dict) -> str | None:
    """Ranking category for a phrase (None = distinctive). Used only to lower ranking, never to delete."""
    speech = set(cats["speech_verbs"])
    light = set(cats["light_verbs"]) | set(cats["relational_nouns"]) | set(cats["light_adverbs"])
    story = {w.casefold() for w in cfg_lex.get("story_terms", [])}
    names = {w.casefold() for w in cfg_lex.get("character_names", [])}
    content = [(w, p_, l) for w, p_, l in zip(key, pos, lemmas) if not _is_stop(w)]
    is_name = [p_ == "PROPN" or w in names for w, p_, _ in content]
    if any(l in speech for _, _, l in content) and (any(p_ in {"PROPN", "PRON"} for p_ in pos) or any(is_name)):
        return "dialogue_tag"
    if any(is_name) and all(n or l in light for (w, p_, l), n in zip(content, is_name)):
        return "character_name"
    if any(w in story or l in story for w, _, l in content):
        return "story_term"
    if content and all(l in light or w in light for w, _, l in content):
        return "grammatical_common"
    # short noun compounds ("gravel lane", "stone wall"): recurring story-world vocabulary; longer
    # descriptive phrases ("the smell of wet iron") stay distinctive
    if 1 <= len(content) <= 2 and all(p_ in {"NOUN", "PROPN"} for _, p_, _ in content):
        return "story_term"
    return None


def index_ngrams(corpus: Corpus, nmin: int, nmax: int, info: dict | None = None):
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
                    if info is not None and key not in info:
                        info[key] = (tuple(t.pos for t in g), tuple(t.lemma for t in g))
                    stop[key] = all(t.is_stop for t in g)
                    lemma[n][tuple(t.lemma for t in g)].append(h)
                    lemma_forms[n][tuple(t.lemma for t in g)].add(key)

    return surface, lemma, lemma_forms, stop, word_stream, section_streams


def analyze(corpus: Corpus, cfg: dict) -> AnalyzerResult:
    lc = cfg["lexical"]
    patterns = load_patterns()
    config_sha = sha256_obj({"lexical": lc, "patterns": patterns})
    nmin, nmax = lc["ngram_min"], lc["ngram_max"]
    info: dict = {}
    surface, lemma, lemma_forms, stop, word_stream, section_streams = index_ngrams(corpus, nmin, nmax, info)
    cats = load_categories()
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
    # ---- Families (quality iteration 1): kept n-grams whose occurrences overlap become one pattern family.
    fam_of = _families(kept, lc["family_overlap_ratio"])
    by_family: dict[int, list[int]] = defaultdict(list)
    for i, f in enumerate(fam_of):
        by_family[f].append(i)
    families_out = []
    for f, members in sorted(by_family.items()):
        cat_of = {i: categorize(kept[i][1], *info[kept[i][1]], cats, lc) for i in members}
        if len(members) == 1:
            n, key, hits = kept[members[0]]
            cat = cat_of[members[0]]
            evidence.append(EvidenceDraft(ID, "LEX01", "LEX01-NGRAM", display_label(key), "manuscript",
                                          sorted(hits, key=lambda h: h.order), True, specificity=min(1.0, 0.3 + 0.15 * n),
                                          notes=_cat_note(cat), extra={"n": n, "key_type": "surface", **({"rank_category": cat} if cat else {})}))
            continue
        rep = max(members, key=lambda i: (len(kept[i][2]), kept[i][0], kept[i][1]))
        flabel = display_label(kept[rep][1])
        union = _union_hits(corpus, [h for i in members for h in kept[i][2]])
        cat = cat_of[rep]
        member_info = sorted(({"label": display_label(kept[i][1]), "n": kept[i][0], "count": len(kept[i][2]),
                               "category": cat_of[i]} for i in members), key=lambda m: (-m["count"], m["label"]))
        for i in members:
            n, key, hits = kept[i]
            evidence.append(EvidenceDraft(ID, "LEX01", "LEX01-NGRAM", display_label(key), "manuscript",
                                          sorted(hits, key=lambda h: h.order), False, specificity=min(1.0, 0.3 + 0.15 * n),
                                          notes=[f"Member of family '{flabel}' (LEX01-FAMILY); counted there for review. Original count kept here."],
                                          extra={"n": n, "key_type": "surface", "family": flabel,
                                                 **({"rank_category": cat_of[i]} if cat_of[i] else {})}))
        evidence.append(EvidenceDraft(ID, "LEX01", "LEX01-FAMILY", flabel, "manuscript", union, True,
                                      specificity=min(1.0, 0.3 + 0.15 * max(kept[i][0] for i in members)),
                                      notes=[f"Family of {len(members)} overlapping n-grams; occurrences are merged spans "
                                             f"(each passage counted once). Member counts listed in 'members'."] + _cat_note(cat),
                                      extra={"members": member_info, "member_occurrences_total": sum(m["count"] for m in member_info),
                                             **({"rank_category": cat} if cat else {})}))
        families_out.append(len(members))
    # ---- Local repetition (quality iteration 1): content lemmas / phrases recurring within rolling windows
    echo_ev, echo_stats = _local_echo(corpus, lc["local_echo"], cats)
    evidence += echo_ev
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
        "ngram_families": {"families": len(families_out), "ngrams_in_families": sum(families_out),
                           "largest_family": max(families_out, default=0)},
        "local_echo": echo_stats,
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


def _cat_note(cat: str | None) -> list[str]:
    return [f"Ranking reduced: {cat.replace('_', ' ')}; measurement unchanged."] if cat else []


def _families(kept: list, ratio: float) -> list[int]:
    """Union-find over kept n-grams: link two when >= ratio of the smaller one's occurrences overlap the other's."""
    parent = list(range(len(kept)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    by_para: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
    for i, (_, _, hits) in enumerate(kept):
        for h in hits:
            by_para[h.paragraph_id].append((h.start, h.end, i))
    overlap: dict[tuple[int, int], set] = defaultdict(set)  # (i, j) -> occurrences of i overlapping j
    for spans in by_para.values():
        spans.sort()
        for a in range(len(spans)):
            s1, e1, i = spans[a]
            for b in range(a + 1, len(spans)):
                s2, e2, j = spans[b]
                if s2 >= e1:
                    break
                if i != j:
                    overlap[(i, j)].add((s1, e1))
                    overlap[(j, i)].add((s2, e2))
    for (i, j), occ in overlap.items():
        small = min(len(kept[i][2]), len(kept[j][2]))
        if len(occ) >= ratio * small and len(kept[i][2]) <= len(kept[j][2]):
            parent[find(i)] = find(j)
    return [find(i) for i in range(len(kept))]


def _union_hits(corpus: Corpus, hits: list[Hit]) -> list[Hit]:
    by_para: dict[str, list[Hit]] = defaultdict(list)
    for h in hits:
        by_para[h.paragraph_id].append(h)
    out = []
    for pid, hs in by_para.items():
        hs.sort(key=lambda h: (h.start, h.end))
        cur = None
        for h in hs:
            if cur and h.start < cur.end and h.sentence_id == cur.sentence_id:
                if h.end > cur.end:
                    cur = Hit(cur.paragraph_id, cur.sentence_id, cur.start, h.end, cur.order, None)
            else:
                if cur:
                    out.append(cur)
                cur = h
        out.append(cur)
    return sorted(out, key=lambda h: h.order)


def _local_echo(corpus: Corpus, cfg: dict, cats: dict):
    """Content lemma repeated >= min_count times within `sentence_window` consecutive sentences of one
    section (narration/mixed tokens only; names, light words and speech verbs excluded)."""
    light = set(cats["light_verbs"]) | set(cats["relational_nouns"]) | set(cats["light_adverbs"]) | set(cats["speech_verbs"])
    win, need = cfg["sentence_window"], cfg["min_count"]
    occ: dict[tuple[str, str], list[tuple[int, Hit]]] = defaultdict(list)
    sidx = 0
    for p in corpus.paragraphs:
        for s in p.sentences:
            for t in s.tokens:
                if (t.is_word and t.label == "narration" and not t.is_stop and t.pos in {"NOUN", "VERB", "ADJ", "ADV"}
                        and len(t.text) >= 3 and t.lemma.lower() not in light):
                    occ[(p.section_id, t.lemma.lower())].append((sidx, corpus.hit(p, s, t.start, t.end)))
            sidx += 1
    hits, details, group = [], [], 0
    for (sec, lem), lst in sorted(occ.items()):
        pos = [x[0] for x in lst]
        for a, b in clusters(pos, win, need):
            group += 1
            for _, h in lst[a:b + 1]:
                hits.append(Hit(h.paragraph_id, h.sentence_id, h.start, h.end, h.order, group))
            details.append({"group": group, "lemma": lem, "section_id": sec, "count": b - a + 1,
                            "sentence_span": pos[b] - pos[a] + 1})
    hits.sort(key=lambda h: h.order)
    stats = {"clusters": group, "occurrences": len(hits), "sentence_window": win, "min_count": need,
             "top_lemmas": [{"lemma": k, "clusters": v} for k, v in
                            sorted(Counter(d["lemma"] for d in details).items(), key=lambda x: (-x[1], x[0]))[:15]]}
    if not hits:
        return [], stats
    ev = EvidenceDraft(ID, "LEX01", "LEX01-LOCAL-ECHO",
                       f"Content word repeated >= {need} times within {win} sentences", "passage", hits, True, 0.8,
                       notes=["Each 'group' is one local cluster of the same lemma; echoes can be deliberate emphasis or a motif."],
                       extra={"clusters": details})
    return [ev], stats
