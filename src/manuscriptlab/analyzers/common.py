"""Shared analyzer contract: analyze(corpus, config) -> AnalyzerResult.

Every analyzer returns its id, version, config fingerprint, metrics, evidence drafts (with
complete hit lists), warnings and coverage. Results are ordered deterministically by source
position / stable IDs. Evidence drafts become numbered evidence records in pipeline.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..nlp import ParsedParagraph, ParsedSentence, Tok


@dataclass(frozen=True)
class Hit:
    paragraph_id: str
    sentence_id: str | None
    start: int
    end: int
    order: tuple  # (paragraph position, start) for deterministic ordering
    group: int | None = None


@dataclass
class EvidenceDraft:
    analyzer: str
    rule_id: str
    pattern_id: str
    label: str
    scope: str
    hits: list[Hit]
    promoted: bool
    specificity: float = 0.5
    notes: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    metric: dict | None = None


@dataclass
class AnalyzerResult:
    analyzer_id: str
    version: str
    config_sha256: str
    metrics: dict
    evidence: list[EvidenceDraft]
    warnings: list[str]
    coverage: dict


@dataclass
class Corpus:
    """Parsed eligible prose in reading order plus section bookkeeping."""
    paragraphs: list[ParsedParagraph]
    section_ids: list[str]
    para_pos: dict[str, int]
    section_words: dict[str, int]

    @classmethod
    def build(cls, paragraphs: list[ParsedParagraph], section_ids: list[str]) -> "Corpus":
        words = {s: 0 for s in section_ids}
        for p in paragraphs:
            words[p.section_id] += sum(1 for t in p.tokens if t.is_word)
        return cls(paragraphs, section_ids, {p.paragraph_id: i for i, p in enumerate(paragraphs)}, words)

    @property
    def total_words(self) -> int:
        return sum(self.section_words.values())

    def sentences(self):
        for p in self.paragraphs:
            for s in p.sentences:
                yield p, s

    @property
    def total_sentences(self) -> int:
        return sum(len(p.sentences) for p in self.paragraphs)

    def hit(self, p: ParsedParagraph, s: ParsedSentence | None, start: int, end: int, group=None) -> Hit:
        return Hit(p.paragraph_id, s.sentence.sentence_id if s else None, start, end,
                   (self.para_pos[p.paragraph_id], start, end), group)


def span_of(tokens: list[Tok]) -> tuple[int, int]:
    return tokens[0].start, tokens[-1].end


def rate(count: int, denom: int, per: int) -> float | None:
    return None if denom == 0 else round(count * per / denom, 4)


def describe(values: list[float]) -> dict:
    """Descriptive statistics; quantiles by linear interpolation (numpy 'linear' definition)."""
    if not values:
        return {"n": 0, "mean": None, "median": None, "stdev": None, "q10": None, "q25": None, "q75": None,
                "q90": None, "min": None, "max": None}
    v = sorted(values)
    n = len(v)

    def q(p):
        k = (n - 1) * p
        lo, hi = math.floor(k), math.ceil(k)
        return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 4)

    mean = sum(v) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in v) / (n - 1)) if n > 1 else 0.0
    return {"n": n, "mean": round(mean, 4), "median": q(0.5), "stdev": round(sd, 4), "q10": q(0.1), "q25": q(0.25),
            "q75": q(0.75), "q90": q(0.9), "min": v[0], "max": v[-1]}


def subtree_span(tokens_by_i: dict[int, Tok], children: dict[int, list[int]], root: int) -> tuple[int, int]:
    """Min/max paragraph token index of root's subtree."""
    stack, lo, hi = [root], root, root
    while stack:
        i = stack.pop()
        lo, hi = min(lo, i), max(hi, i)
        stack.extend(children.get(i, []))
    return lo, hi


def clusters(positions: list[int], window: int, min_count: int) -> list[tuple[int, int]]:
    """Index ranges [i, j] (inclusive, into sorted `positions`) where >= min_count items fall within
    `window` consecutive units (positions[j] - positions[i] < window); overlapping windows are merged."""
    out: list[list[int]] = []
    j = 0
    for i in range(len(positions)):
        while positions[i] - positions[j] >= window:
            j += 1
        if i - j + 1 >= min_count:
            if out and j <= out[-1][1]:
                out[-1][1] = i
            else:
                out.append([j, i])
    return [(a, b) for a, b in out]
