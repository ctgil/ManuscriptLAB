"""Style analyzer: descriptive sentence/paragraph/punctuation profiles, rolling windows, candidates.

The profile is descriptive. Deviation from the manuscript's own median is a candidate cue,
not authorship attribution, statistical significance or a quality score.

Rolling windows: the eligible word stream (reading order, all sections) is cut into windows of
`window_words` with `window_stride`. A trailing partial window is labelled incomplete and
excluded from comparisons. Per-window metrics: mean sentence length (sentences whose first
word lies in the window), commas and em dashes per 1,000 words (punctuation tokens attributed
to the preceding word in the same sentence), dialogue word share.
"""
from __future__ import annotations

import statistics
from collections import Counter

from ..config import sha256_obj
from .common import AnalyzerResult, Corpus, EvidenceDraft, describe, rate

ID, VERSION = "style", "0.1.0"
PUNCT = {"comma": [","], "semicolon": [";"], "colon": [":"], "em_dash": ["—", "--"], "en_dash": ["–"],
         "ellipsis": ["…", "..."], "exclamation": ["!"], "question": ["?"], "parenthesis": ["("]}


def _count(text: str, marks: list[str]) -> int:
    n = 0
    for m in marks:
        n += text.count(m)
    if "--" in marks:
        n -= text.count("---")  # avoid double counting
    return n


def analyze(corpus: Corpus, cfg: dict) -> AnalyzerResult:
    st = cfg["style"]
    config_sha = sha256_obj({"style": st, "version": VERSION})
    per = st["rate_per_words"]
    sent_lengths, mode_lengths = [], {"narration": [], "dialogue": [], "mixed": [], "unknown": []}
    para_words, para_sents = [], []
    punct = Counter()
    open_words, open_pos = Counter(), Counter()
    label_words = Counter()
    stream = []  # (word index) -> (sentence key, is_sentence_first, label)
    sentence_seq = []  # (section, paragraph, ParsedSentence, length, mode)
    for p in corpus.paragraphs:
        pw = 0
        for s in p.sentences:
            words = [t for t in s.tokens if t.is_word]
            n = len(words)
            if n == 0:
                continue
            sent_lengths.append(n)
            mode_lengths.setdefault(s.sentence.mode, []).append(n)
            sentence_seq.append((p.section_id, p, s, n, s.sentence.mode))
            open_words[words[0].text.casefold()] += 1
            open_pos[words[0].pos] += 1
            k = 0
            for t in s.tokens:
                if t.is_word:
                    label_words[t.label] += 1
                    stream.append([p, s, k == 0, t.label, n, ""])
                    k += 1
                elif not t.is_space and k > 0:
                    stream[-1][5] += t.text  # punctuation attributed to the preceding word
            pw += n
        para_words.append(pw)
        para_sents.append(len(p.sentences))
        for name, marks in PUNCT.items():
            punct[name] += _count(p.text, marks)
    total = corpus.total_words
    # ---- rolling windows
    W, S = st["window_words"], st["window_stride"]
    windows = []
    start = 0
    while start < len(stream):
        seg = stream[start:start + W]
        complete = len(seg) == W
        firsts = [x[4] for x in seg if x[2]]
        p0, p1 = seg[0][0], seg[-1][0]
        trailing = "".join(x[5] for x in seg)
        commas = _count(trailing, [","])
        dashes = _count(trailing, PUNCT["em_dash"])
        wwords = len(seg)
        windows.append({
            "index": len(windows), "word_start": start, "word_end": start + len(seg), "complete": complete,
            "first_paragraph": p0.paragraph_id, "last_paragraph": p1.paragraph_id,
            "sections": sorted({x[0].section_id for x in seg}),
            "mean_sentence_length": round(statistics.fmean(firsts), 3) if firsts else None,
            "commas_per_1000": round(commas * 1000 / wwords, 3),
            "em_dashes_per_1000": round(dashes * 1000 / wwords, 3),
            "dialogue_share": round(sum(1 for x in seg if x[3] == "dialogue") / wwords, 4),
            "note": None if complete else "incomplete window; excluded from comparison",
        })
        if start + W >= len(stream):
            break
        start += S
    complete = [w for w in windows if w["complete"]]
    evidence = []
    warnings = []
    shift_candidates = []
    if len(complete) >= 5:
        for metric in ("mean_sentence_length", "commas_per_1000", "em_dashes_per_1000", "dialogue_share"):
            vals = [w[metric] for w in complete if w[metric] is not None]
            med = statistics.median(vals)
            mad = statistics.median([abs(v - med) for v in vals])
            if mad == 0:
                continue
            for w in complete:
                if w[metric] is None:
                    continue
                z = 0.6745 * (w[metric] - med) / mad
                if abs(z) >= st["shift_robust_z"]:
                    shift_candidates.append({"window": w["index"], "metric": metric, "value": w[metric],
                                             "median": med, "robust_z": round(z, 3)})
    else:
        warnings.append(f"Style shift comparison skipped: {len(complete)} complete windows (< 5 required)")
    for c in shift_candidates:
        w = windows[c["window"]]
        para = next(p for p in corpus.paragraphs if p.paragraph_id == w["first_paragraph"])
        s0 = para.sentences[0] if para.sentences else None
        hit = corpus.hit(para, s0, s0.sentence.start, s0.sentence.end) if s0 else None
        evidence.append(EvidenceDraft(ID, "STY03", f"STY03-WINDOW-{c['window']:04d}-{c['metric']}",
                                      f"Window {c['window']} {c['metric']} deviates from own median", "window",
                                      [hit] if hit else [], False, 0.2,
                                      notes=["Low-confidence descriptive cue; consider POV, scene type and dialogue share. Not promoted in v0.1."],
                                      metric={"name": c["metric"], "value": c["value"], "denominator": None,
                                              "denominator_unit": "robust z vs manuscript median of complete windows",
                                              "rate": c["robust_z"], "rate_per": None},
                                      extra={"window": w, "median": c["median"]}))
    # ---- STY01: monotonous rhythm runs (consecutive narration sentences, same section, low CV)
    run_min, max_cv = st["monotony_min_run"], st["monotony_max_cv"]
    hits, group = [], 0
    i = 0
    seq = sentence_seq
    while i < len(seq):
        j = i
        while j < len(seq) and seq[j][0] == seq[i][0] and seq[j][4] == "narration":
            j += 1
        # examine maximal narration block [i, j)
        k = i
        while k + run_min <= j:
            best = None
            for end in range(k + run_min, j + 1):
                ls = [x[3] for x in seq[k:end]]
                cv = statistics.pstdev(ls) / statistics.fmean(ls)
                if cv <= max_cv:
                    best = end
                else:
                    break
            if best:
                group += 1
                for x in seq[k:best]:
                    hits.append(corpus.hit(x[1], x[2], x[2].sentence.start, x[2].sentence.end, group=group))
                k = best
            else:
                k += 1
        i = max(j, i + 1)
    if hits:
        evidence.append(EvidenceDraft(ID, "STY01", "STY01-MONOTONY", f"Runs of >= {run_min} narration sentences with length CV <= {max_cv}",
                                      "passage", hits, True, 0.4,
                                      notes=["Each location is one sentence; 'group' identifies the run. Action vs reflection and voice matter."],
                                      extra={"runs": group}))
    metrics = {
        "eligible_words": total,
        "sentences": len(sent_lengths),
        "sentence_length_words": describe(sent_lengths),
        "sentence_length_histogram": _histogram(sent_lengths),
        "sentence_length_by_mode": {k: describe(v) for k, v in mode_lengths.items()},
        "paragraph_length_words": describe(para_words),
        "paragraph_length_sentences": describe(para_sents),
        "punctuation_counts": dict(sorted(punct.items())),
        "punctuation_per_1000_words": {k: rate(v, total, per) for k, v in sorted(punct.items())},
        "opening_words_top": [{"word": a, "count": b} for a, b in sorted(open_words.items(), key=lambda x: (-x[1], x[0]))[:15]],
        "opening_pos": [{"pos": a, "count": b} for a, b in sorted(open_pos.items(), key=lambda x: (-x[1], x[0]))],
        "word_share_by_quote_label": {k: rate(v, total, 1) for k, v in sorted(label_words.items())},
        "rolling_windows": windows,
        "rolling_window_policy": {"window_words": W, "stride": S, "complete": len(complete), "incomplete": len(windows) - len(complete)},
        "per_section": {sid: {"words": corpus.section_words[sid],
                              "sentence_length_words": describe([x[3] for x in sentence_seq if x[0] == sid]),
                              "dialogue_word_share": rate(sum(1 for x in stream if x[0].section_id == sid and x[3] == "dialogue"),
                                                          corpus.section_words[sid], 1)}
                        for sid in corpus.section_ids},
        "shift_candidates": shift_candidates,
    }
    coverage = {"eligible_words": total, "processed_words": len(stream), "eligible_sentences": corpus.total_sentences,
                "processed_sentences": len(sent_lengths), "windows_complete": len(complete),
                "windows_incomplete": len(windows) - len(complete)}
    return AnalyzerResult(ID, VERSION, config_sha, metrics, evidence, warnings, coverage)


BUCKETS = [(1, 5), (6, 10), (11, 15), (16, 20), (21, 30), (31, 40), (41, None)]


def _histogram(lengths: list[int]) -> list[dict]:
    n = len(lengths)
    out = []
    for lo, hi in BUCKETS:
        c = sum(1 for x in lengths if x >= lo and (hi is None or x <= hi))
        out.append({"bucket": f"{lo}-{hi}" if hi else f"{lo}+", "count": c, "share": round(c / n, 4) if n else None})
    return out
