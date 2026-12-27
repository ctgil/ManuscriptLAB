"""spaCy processing: sentence boundaries, POS, lemmas, dependencies, with exact offset mapping.

Each eligible paragraph is processed independently (sentences never cross paragraph
boundaries). A paragraph longer than `nlp_max_chars` is split into consecutive non-overlapping
windows at the last whitespace before the limit; window start offsets are recorded and every
token offset is mapped back to the canonical paragraph text. The pipeline must provide a real
dependency parser; there is no silent regex fallback.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .document import Document, Sentence, sentence_id
from .quotes import char_label, quote_spans, sentence_mode

PIPELINE = "en_core_web_md"
REQUIRED_COMPONENTS = {"tok2vec", "tagger", "parser", "attribute_ruler", "lemmatizer"}
_NLP = None


class PipelineError(RuntimeError):
    pass


def load_pipeline():
    global _NLP
    if _NLP is None:
        import spacy
        try:
            nlp = spacy.load(PIPELINE, exclude=["ner"])
        except OSError as exc:
            raise PipelineError(f"spaCy pipeline {PIPELINE} is not installed: {exc}") from None
        missing = REQUIRED_COMPONENTS - set(nlp.pipe_names)
        if missing:
            raise PipelineError(f"spaCy pipeline lacks required components: {sorted(missing)}")
        _NLP = nlp
    return _NLP


def pipeline_info() -> dict:
    import spacy
    nlp = load_pipeline()
    return {"spacy": spacy.__version__, "pipeline": nlp.meta["name"], "pipeline_version": nlp.meta["version"],
            "components": list(nlp.pipe_names)}


@dataclass
class Tok:
    i: int            # index within paragraph token list
    text: str
    start: int        # code-point offset within paragraph text
    end: int
    lemma: str
    pos: str
    tag: str
    dep: str
    head: int         # paragraph-level token index of head
    is_punct: bool
    is_space: bool
    is_stop: bool
    label: str = "narration"   # narration | dialogue | uncertain (from quote spans)

    @property
    def is_word(self) -> bool:
        return (not self.is_space) and any(c.isalnum() for c in self.text)


@dataclass
class ParsedSentence:
    sentence: Sentence
    tokens: list[Tok]  # tokens of this sentence (excluding pure whitespace)


@dataclass
class ParsedParagraph:
    section_id: str
    paragraph_id: str
    text: str
    tokens: list[Tok] = field(default_factory=list)
    sentences: list[ParsedSentence] = field(default_factory=list)
    windows: list[list[int]] = field(default_factory=list)  # [start, end] char windows if split


def _windows(text: str, limit: int) -> list[list[int]]:
    if len(text) <= limit:
        return [[0, len(text)]]
    out, start = [], 0
    while start < len(text):
        end = min(start + limit, len(text))
        if end < len(text):
            cut = text.rfind(" ", start + 1, end)
            end = cut if cut > start else end
        out.append([start, end])
        start = end
    return out


def process(doc: Document, cfg: dict) -> list[ParsedParagraph]:
    nlp = load_pipeline()
    limit = cfg["segmentation"]["nlp_max_chars"]
    if cfg["segmentation"]["quote_style"] != "double":
        raise PipelineError("Only quote_style='double' is implemented in v0.1")
    out: list[ParsedParagraph] = []
    jobs = []
    for s in doc.included_sections():
        prose = [b for b in s.blocks if b.eligible]
        for k, b in enumerate(prose):
            nxt = prose[k + 1].text if k + 1 < len(prose) else None
            b.quote_spans = quote_spans(b.text, nxt)
            pp = ParsedParagraph(s.section_id, b.paragraph_id, b.text, windows=_windows(b.text, limit))
            out.append(pp)
            for w in pp.windows:
                jobs.append((pp, b, w))
    docs = nlp.pipe([b.text[w[0]:w[1]] for _, b, w in jobs], batch_size=64)
    sent_spans: dict[str, list] = {}
    for (pp, b, w), sd in zip(jobs, docs):
        base = len(pp.tokens)
        for t in sd:
            start = w[0] + t.idx
            pp.tokens.append(Tok(base + t.i, t.text, start, start + len(t.text), t.lemma_.lower(), t.pos_, t.tag_,
                                 t.dep_, base + t.head.i, t.is_punct, t.is_space, t.is_stop,
                                 char_label(b.quote_spans, start)))
        for s in sd.sents:
            sent_spans.setdefault(pp.paragraph_id, []).append((base + s.start, base + s.end))
    blocks = doc.block_index()
    for pp in out:
        b = blocks[pp.paragraph_id]
        b.sentences = []
        n = 0
        for ts, te in sent_spans.get(pp.paragraph_id, []):
            toks = [t for t in pp.tokens[ts:te] if not t.is_space]
            if not toks:
                continue
            n += 1
            start, end = toks[0].start, toks[-1].end
            sent = Sentence(sentence_id(pp.paragraph_id, n), start, end, pp.text[start:end],
                            sentence_mode(pp.text, start, end, b.quote_spans))
            b.sentences.append(sent)
            pp.sentences.append(ParsedSentence(sent, toks))
    doc.segmentation = {"engine": "spacy", **pipeline_info(), "unit": "paragraph", "nlp_max_chars": limit,
                        "split_paragraphs": [p.paragraph_id for p in out if len(p.windows) > 1]}
    return out


def verify_offsets(doc: Document) -> list[str]:
    """Return a list of offset errors (empty when every sentence maps exactly to its paragraph)."""
    errors = []
    for _, b in doc.eligible_blocks():
        prev = 0
        for s in b.sentences:
            if not (0 <= s.start < s.end <= len(b.text)) or b.text[s.start:s.end] != s.text or s.start < prev:
                errors.append(f"{s.sentence_id}: offsets do not match canonical text")
            prev = s.end
    return errors
