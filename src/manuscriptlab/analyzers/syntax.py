"""Syntax analyzer: POS prefixes, dependency fingerprints and targeted dependency patterns.

Requires the real spaCy dependency parser (no regex fallback under this module name).
Targeted detectors consider NARRATION tokens only (the anchor token's quote label must be
"narration"); dialogue and uncertain-quote text are skipped and counted.

Dependency fingerprint (lexical-independent, v1): "<ROOT POS>(<dep labels of the root's
direct children and ROOT, in linear order, punctuation omitted>)". Lexicalized variant
replaces 'mark'/'advmod' children with their lemma, e.g. "VERB(advcl,nsubj,ROOT,dobj)".
"""
from __future__ import annotations

from collections import Counter, defaultdict

from ..config import sha256_obj
from ..nlp import ParsedParagraph, ParsedSentence, Tok
from .common import AnalyzerResult, Corpus, EvidenceDraft, Hit

ID, VERSION = "syntax", "0.2.0"

PLUPERFECT_AUX = {"had", "'d", "\u2019d"}
ANTICIPATION_ADV = {"even", "barely", "hardly", "scarcely", "fully", "quite", "properly", "yet", "finished"}
BARELY = {"barely", "hardly", "scarcely"}
PRONOUN_OPENERS = {"he", "she", "they", "i", "we", "it", "you", "his", "her", "their"}
ARTICLE_OPENERS = {"the", "a", "an"}
MULTIWORD_PREFIX = {("as", "soon"), ("just",), ("right",), ("even",), ("only",), ("long",), ("not", "long")}
SUBJ = {"nsubj", "nsubjpass", "csubj", "expl"}


def _children(p: ParsedParagraph) -> dict[int, list[int]]:
    ch: dict[int, list[int]] = defaultdict(list)
    for t in p.tokens:
        if t.head != t.i:
            ch[t.head].append(t.i)
    return ch


def _subtree(ch, i, skip=frozenset()) -> tuple[int, int]:
    """Min/max token index of i's subtree, not descending into children listed in `skip`."""
    stack, lo, hi = [i], i, i
    while stack:
        j = stack.pop()
        lo, hi = min(lo, j), max(hi, j)
        stack.extend(c for c in ch.get(j, []) if c not in skip)
    return lo, hi


def _is_participial(t: Tok, kid_deps: set) -> bool:
    return t.dep == "advcl" and t.tag in {"VBG", "VBN"} and not (kid_deps & ({"mark", "aux", "auxpass"} | SUBJ))


def norm_apos(text: str) -> str:
    return text.lower().replace("\u2019", "'")


def _supplementary_family(t: Tok, kids: list[Tok], kid_deps: set) -> str | None:
    """Sub-family of a supplementary (subjectless, markerless) advcl phrase, or None."""
    if t.dep != "advcl" or kid_deps & ({"mark"} | SUBJ):
        return None
    aux = [k for k in kids if k.dep == "aux"]
    if t.tag == "VBN" and aux and all(k.text.lower() == "having" for k in aux) and not kid_deps & {"auxpass"}:
        return "PERFECT"
    if kid_deps & {"aux", "auxpass"}:
        return None
    if t.tag in {"VBG", "VBN"}:
        return t.tag
    if t.pos == "ADJ":
        return "ADJ"
    return None


def _triple_type(p: ParsedParagraph, ch, chain: list[int]) -> str:
    heads = [p.tokens[i] for i in chain]
    if all(h.pos in {"VERB", "AUX"} for h in heads):
        return "SYN03-TRIPLE-ACTIONS"
    sizes = []
    for i in chain:
        lo, hi = _subtree(ch, i, frozenset(c for c in ch.get(i, []) if p.tokens[c].dep in {"conj", "cc", "punct"}))
        sizes.append(sum(1 for t in p.tokens[lo:hi + 1] if t.is_word))
    if all(h.pos in {"ADJ", "ADV"} for h in heads) and max(sizes) <= 3:
        return "SYN03-TRIPLE-RHETORICAL"
    return "SYN03-TRIPLE-LIST"


def _content(s: ParsedSentence) -> list[Tok]:
    return [t for t in s.tokens if not t.is_punct and not t.is_space]


def _trim(p: ParsedParagraph, lo: int, hi: int) -> tuple[int, int]:
    if lo > hi:
        raise ValueError(f"inverted token span {lo}>{hi} in {p.paragraph_id}")  # detector bug: fail loudly, never emit
    toks = p.tokens
    while hi > lo and (toks[hi].is_punct or toks[hi].is_space):
        hi -= 1
    while lo < hi and (toks[lo].is_punct and toks[lo].text not in "“\"" or toks[lo].is_space):
        lo += 1
    return toks[lo].start, toks[hi].end


def fingerprint(s: ParsedSentence, ch, lexical: bool) -> str | None:
    root = next((t for t in s.tokens if t.dep == "ROOT"), None)
    if root is None:
        return None
    p_toks = {t.i: t for t in s.tokens}
    parts = []
    for i in sorted(ch.get(root.i, []) + [root.i]):
        t = p_toks.get(i)
        if t is None or t.is_punct or t.is_space:
            continue
        if i == root.i:
            parts.append("ROOT")
        elif lexical and t.dep in {"mark", "advmod", "neg", "cc"}:
            parts.append(f"{t.dep}:{t.lemma}")
        else:
            parts.append(t.dep)
    return f"{root.pos}({','.join(parts)})"


def analyze(corpus: Corpus, cfg: dict) -> AnalyzerResult:
    sc = cfg["syntax"]
    config_sha = sha256_obj({"syntax": sc, "version": VERSION})
    temporal = set(sc["temporal_marks"])
    filters = set(sc["filter_verb_lemmas"])
    hits: dict[str, list[Hit]] = defaultdict(list)
    prefix_counts = {k: Counter() for k in sc["pos_prefix_lengths"]}
    fp_counts, fp_lex_counts = Counter(), Counter()
    skipped_dialogue = 0
    variants: dict[Hit, str] = {}
    unparsed = 0
    openers: list[tuple] = []  # (section, paragraph, sentence, first word, mode)
    for p in corpus.paragraphs:
        ch = _children(p)
        for s in p.sentences:
            content = _content(s)
            if not content:
                continue
            if not any(t.dep == "ROOT" for t in s.tokens):
                unparsed += 1
            for k in sc["pos_prefix_lengths"]:
                if len(content) >= k:
                    prefix_counts[k][" ".join(t.pos for t in content[:k])] += 1
            fp = fingerprint(s, ch, False)
            if fp:
                fp_counts[fp] += 1
                fp_lex_counts[fingerprint(s, ch, True)] += 1
            first = content[0]
            openers.append((p, s, first.text.casefold().replace("’", "'"), s.sentence.mode))
            sent_idx = {t.i for t in s.tokens}
            words = [t for t in s.tokens if not t.is_space]
            for j in range(len(words) - 4):
                if ([w.text.lower() for w in words[j:j + 3]] == ["by", "the", "time"] and words[j].label == "narration"
                        and any(norm_apos(w.text) in PLUPERFECT_AUX for w in words[j + 3:j + 6])):
                    end = next((k for k in range(j + 3, len(words)) if words[k].text in {",", ";", "\u2014", ":"}), len(words))
                    a, b = _trim(p, words[j].i, words[end - 1].i)
                    h = corpus.hit(p, s, a, b)
                    hits["SYN01-ANTICIPATORY"].append(h)
                    variants[h] = "by_the_time"
            for t in s.tokens:
                if t.label != "narration":
                    if t.dep in {"advcl", "conj", "neg", "ROOT"}:
                        skipped_dialogue += 1
                    continue
                kids = [p.tokens[c] for c in ch.get(t.i, []) if c in sent_idx]
                kid_deps = {k.dep for k in kids}
                # SYN01: initial temporal subordinate clause
                if t.dep == "advcl":
                    # 'mark' (before/after/while...) or WH-adverb 'when'/'whenever' (tagged WRB advmod by the parser)
                    marks = [k for k in kids if k.lemma in temporal and (k.dep == "mark" or (k.dep == "advmod" and k.tag == "WRB"))]
                    lo, hi = _subtree(ch, t.i)
                    if marks and lo <= first.i:
                        pass_ok = True
                    elif marks:
                        before = tuple(x.text.lower() for x in content if x.i < marks[0].i)
                        pass_ok = before in MULTIWORD_PREFIX and marks[0].i <= first.i + 2
                    else:
                        pass_ok = False
                    if pass_ok:
                        lo2 = min(lo, first.i)
                        a, b = _trim(p, lo2, hi)
                        hits["SYN01-TEMPORAL-OPENER"].append(corpus.hit(p, s, a, b))
                    mark_toks = [k for k in kids if k.lemma in temporal and (k.dep == "mark" or (k.dep == "advmod" and k.tag == "WRB"))]
                    if mark_toks and not pass_ok and mark_toks[0].i > first.i:
                        a, b = _trim(p, mark_toks[0].i, hi)
                        hits["SYN01-TEMPORAL-TRAILING"].append(corpus.hit(p, s, a, b))
                    # anticipatory pluperfect: before/until + subject + had/'d (+ even/barely...) + VBN
                    if (mark_toks and mark_toks[0].lemma in {"before", "until"} and t.tag in {"VBN", "VBD"}
                            and any(k.dep == "aux" and norm_apos(k.text) in PLUPERFECT_AUX for k in kids)):
                        a, b = _trim(p, mark_toks[0].i, hi)
                        h = corpus.hit(p, s, a, b)
                        hits["SYN01-ANTICIPATORY"].append(h)
                        variant = mark_toks[0].lemma + ("_" + next(k.lemma for k in kids if k.dep == "advmod" and k.lemma in ANTICIPATION_ADV)
                                                        if any(k.dep == "advmod" and k.lemma in ANTICIPATION_ADV for k in kids) else "")
                        variants[h] = variant
                # "She'd barely sat down before/when ..." and "No sooner had she ... than ..."
                if t.pos in {"VERB", "AUX"}:
                    adv = {k.text.lower() for k in kids if k.dep == "advmod"}
                    sub_cl = [k for k in kids if k.dep == "advcl" and any(
                        p.tokens[g].dep == "mark" and p.tokens[g].lemma in {"before", "when", "than"} for g in ch.get(k.i, []))]
                    if sub_cl and (adv & BARELY or ("sooner" in adv)):
                        lo = _subtree(ch, t.i)[0]
                        a, b = _trim(p, max(lo, first.i), _subtree(ch, sub_cl[0].i)[1])
                        h = corpus.hit(p, s, a, b)
                        hits["SYN01-ANTICIPATORY"].append(h)
                        variants[h] = "no_sooner_than" if "sooner" in adv else "barely_before"
                # SYN02: supplementary participial phrase (no mark/subject/aux), comma-separated
                fam = _supplementary_family(t, kids, kid_deps)
                if fam:
                    nested = frozenset(c for c in ch.get(t.i, []) if c > t.i and _is_participial(
                        p.tokens[c], {p.tokens[g].dep for g in ch.get(c, [])}))
                    lo, hi = _subtree(ch, t.i, nested)  # nested participial phrases are reported separately
                    initial = lo == first.i and hi + 1 < len(p.tokens) and p.tokens[hi + 1].text == ","
                    trailing = lo > 0 and p.tokens[lo - 1].text == ","
                    if initial or trailing:
                        a, b = _trim(p, lo, hi)
                        h = corpus.hit(p, s, a, b)
                        if fam in {"VBG", "VBN"}:
                            hits["SYN02-PARTICIPIAL"].append(h)  # umbrella measurement (v0.1 definition)
                        sub_id = {"VBG": "SYN02-VBG-INITIAL" if initial else "SYN02-VBG-TRAILING",
                                  "VBN": "SYN02-VBN", "PERFECT": "SYN02-PERFECT", "ADJ": "SYN02-ADJ-INITIAL"}[fam]
                        if fam != "ADJ" or initial:
                            hits[sub_id].append(h)
                # SYN03: negative contrast "not X but Y" (neg + later coordinating 'but' in same clause tree)
                if t.dep == "neg" or (t.dep == "advmod" and t.text.lower().replace("\u2019", "'") in {"not", "n't"}):
                    head = t.head
                    lo, hi = _subtree(ch, head)
                    but = [x for x in s.tokens if x.i > t.i and x.lemma == "but" and x.dep in {"cc", "prep"} and lo <= x.i <= hi]
                    if but:
                        bt = but[0]
                        end = _subtree(ch, bt.i)[1]
                        for c in ch.get(bt.head, []):
                            if p.tokens[c].dep == "conj" and c > bt.i:
                                end = max(end, _subtree(ch, c)[1])
                        a, b = _trim(p, t.i, end)
                        hits["SYN03-NEG-CONTRAST"].append(corpus.hit(p, s, a, b))
                # SYN03: coordinated triple (chain of >=3 conjuncts with and/or)
                if t.dep != "conj" and "conj" in kid_deps:
                    chain, cur = [t.i], t.i
                    while True:
                        nxt = [c for c in ch.get(cur, []) if p.tokens[c].dep == "conj" and c in sent_idx]
                        if not nxt:
                            break
                        if len(nxt) > 1:
                            chain.extend(nxt)
                            break
                        chain.append(nxt[0])
                        cur = nxt[0]
                    ccs = [c for x in chain for c in ch.get(x, []) if p.tokens[c].dep == "cc" and p.tokens[c].lemma in {"and", "or"}]
                    if len(chain) >= 3 and ccs:
                        lo = _subtree(ch, t.i)[0] if t.pos in {"NOUN", "PROPN", "ADJ", "PRON"} else t.i
                        hi = _subtree(ch, chain[-1])[1]
                        a, b = _trim(p, lo, hi)
                        h = corpus.hit(p, s, a, b)
                        hits["SYN03-TRIPLE"].append(h)  # umbrella measurement
                        hits[_triple_type(p, ch, chain)].append(h)
                # SYN05: filter verb with clausal complement and pronoun/proper-noun subject
                if t.pos == "VERB" and t.lemma in filters and (kid_deps & {"ccomp", "xcomp"}) and any(
                        k.dep == "nsubj" and k.pos in {"PRON", "PROPN"} for k in kids):
                    comp = max((c for c in ch.get(t.i, []) if p.tokens[c].dep in {"ccomp", "xcomp"}))
                    c_lo, c_hi = _subtree(ch, comp)
                    # the complement may precede the verb ("The door was locked, she realized."): span both
                    a, b = _trim(p, min(t.i, c_lo), max(t.i, c_hi))
                    hits["SYN05-FILTER"].append(corpus.hit(p, s, a, b))
    # SYN04: bursts of identical narration sentence openers within a sliding window per section
    w, need = sc["opening_burst_window"], sc["opening_burst_min"]
    by_section: dict[str, list] = defaultdict(list)
    for o in openers:
        if o[3] in {"narration", "mixed"}:
            by_section[o[0].section_id].append(o)
    burst_hits: dict[str, set] = defaultdict(set)
    for sid, seq in by_section.items():
        for i in range(len(seq)):
            win = seq[i:i + w]
            c = Counter(o[2] for o in win)
            for word, n in c.items():
                if n >= need:
                    for o in win:
                        if o[2] == word:
                            burst_hits[word].add((o[0].paragraph_id, o[1].sentence.sentence_id))
    lookup = {(o[0].paragraph_id, o[1].sentence.sentence_id): o for o in openers}
    evidence: list[EvidenceDraft] = []
    for word in sorted(burst_hits):
        hs = []
        for key in burst_hits[word]:
            p, s, _, _ = lookup[key]
            first = _content(s)[0]
            hs.append(corpus.hit(p, s, first.start, first.end))
        firsts = [_content(lookup[k][1])[0] for k in burst_hits[word]]
        cat = ("pronoun_opener" if word in PRONOUN_OPENERS else "article_opener" if word in ARTICLE_OPENERS
               else "name_opener" if sum(f.pos == "PROPN" for f in firsts) * 2 >= len(firsts) else None)
        evidence.append(EvidenceDraft(ID, "SYN04", f"SYN04-OPENER-BURST:{word}", f"Repeated sentence opener '{word}'",
                                      "section", sorted(hs, key=lambda h: h.order), True, 0.5,
                                      notes=[f"Burst = same first word in >= {need} of {w} consecutive narration/mixed sentences in a section."]
                                      + ([f"Ranking reduced: {cat.replace('_', ' ')} (ordinary in narration); measurement unchanged."] if cat else []),
                                      extra={"rank_category": cat} if cat else {}))
    # (rule, label, specificity, promoted?, extra note). Umbrella records (v0.1 definitions) stay as measurements;
    # their sub-families are what gets promoted (quality iteration 1).
    specs = {
        "SYN01-TEMPORAL-OPENER": ("SYN01", "Initial temporal subordinate clause (mark + advcl)", 0.7, True, None),
        "SYN01-TEMPORAL-TRAILING": ("SYN01", "Trailing temporal clause after the main clause (before/after/until/when...)", 0.3, False,
                                    "Ordinary sentence structure; measured for context, not promoted."),
        "SYN01-ANTICIPATORY": ("SYN01", "Anticipatory temporal construction (before/until + had/'d, 'barely ... before', "
                                        "'no sooner ... than', 'by the time ... had')", 0.8, True,
                               "Often deliberate for pace; habitual use can become a tic."),
        "SYN02-PARTICIPIAL": ("SYN02", "Supplementary participial phrase (VBG/VBN advcl, comma-separated) [umbrella]", 0.6, False,
                              "Umbrella measurement; see SYN02 sub-families."),
        "SYN02-VBG-INITIAL": ("SYN02", "Sentence-initial present participle phrase ('Turning to the door, she...')", 0.7, True, None),
        "SYN02-VBG-TRAILING": ("SYN02", "Trailing present participle phrase (', pointing with his cup')", 0.5, True, None),
        "SYN02-VBN": ("SYN02", "Past participle phrase ('Stung by the remark, ...')", 0.6, True, None),
        "SYN02-PERFECT": ("SYN02", "Perfect participle phrase ('Having finished the coffee, ...')", 0.7, True, None),
        "SYN02-ADJ-INITIAL": ("SYN02", "Sentence-initial adjective phrase ('Tired, cold, and hungry, she...')", 0.6, True, None),
        "SYN03-NEG-CONTRAST": ("SYN03", "Negative contrast 'not X but Y' (neg + but)", 0.7, True, None),
        "SYN03-TRIPLE": ("SYN03", "Coordinated triple (>=3 conjuncts with and/or) [umbrella]", 0.4, False,
                         "Umbrella measurement; see SYN03-TRIPLE sub-types."),
        "SYN03-TRIPLE-ACTIONS": ("SYN03", "Coordinated sequence of actions (verbs)", 0.2, True,
                                 "Sequential actions are usually ordinary narration; ranked low."),
        "SYN03-TRIPLE-LIST": ("SYN03", "Descriptive or nominal list of three or more", 0.3, True, None),
        "SYN03-TRIPLE-RHETORICAL": ("SYN03", "Short parallel adjective/adverb triple (potentially formulaic)", 0.8, True,
                                    "Can be deliberate rhythm; formulaic when habitual."),
        "SYN05-FILTER": ("SYN05", "Filter verb with clausal complement", 0.5, True, None),
    }
    for pid, (rule, label, spec, promote, note) in specs.items():
        hs = sorted(set(hits.get(pid, [])), key=lambda h: h.order)
        if hs:
            extra = {}
            if pid == "SYN01-ANTICIPATORY":
                extra["variants"] = dict(sorted(Counter(variants.get(h, "other") for h in hs).items()))
            if pid == "SYN03-TRIPLE-ACTIONS":
                extra["rank_category"] = "sequential_actions"
            evidence.append(EvidenceDraft(ID, rule, pid, label, "manuscript", hs, promote and len(hs) >= sc["promote_min_count"], spec,
                                          notes=["Parser-derived candidate; parser errors possible, especially in dialogue and complex syntax."]
                                          + ([note] if note else []), extra=extra))
    total_sent = corpus.total_sentences
    metrics = {
        "eligible_sentences": total_sent,
        "pos_prefix_top": {str(k): [{"prefix": a, "count": b} for a, b in sorted(v.items(), key=lambda x: (-x[1], x[0]))[:15]]
                           for k, v in prefix_counts.items()},
        "dependency_fingerprint_top": [{"fingerprint": a, "count": b} for a, b in sorted(fp_counts.items(), key=lambda x: (-x[1], x[0]))[:20]],
        "dependency_fingerprint_lexicalized_top": [{"fingerprint": a, "count": b} for a, b in sorted(fp_lex_counts.items(), key=lambda x: (-x[1], x[0]))[:20]],
        "dependency_fingerprint_types": len(fp_counts),
        "targeted_counts": {k: len(set(hits.get(k, []))) for k in specs},
        "anticipatory_variants": dict(sorted(Counter(variants.values()).items())),
        "opener_bursts": {k: len(v) for k, v in sorted(burst_hits.items())},
        "fingerprint_algorithm": "root POS + linear-order dep labels of root children (punct omitted); v1",
    }
    coverage = {"eligible_sentences": total_sent, "processed_sentences": total_sent - unparsed,
                "sentences_without_root": unparsed, "dialogue_or_uncertain_anchor_tokens_skipped": skipped_dialogue,
                "policy": "targeted detectors use narration-labelled anchor tokens only"}
    return AnalyzerResult(ID, VERSION, config_sha, metrics, evidence, [], coverage)
