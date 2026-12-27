"""Conservative quote-span detection (no speaker inference).

Supported policy (quote_style="double"): curly “ ” and straight " delimit dialogue. Single quotes
(‘ ’ ') are treated as nested quotes or apostrophes and never open dialogue by themselves.
A paragraph that ends inside an open quotation is treated as a multi-paragraph quotation only
when the next prose paragraph begins with an opening double quote (the standard convention);
otherwise the open span is labelled "uncertain". Stray closing quotes, nested/duplicate
openers and unpairable straight quotes produce "uncertain" spans.
"""
from __future__ import annotations

OPEN_CURLY = "“"
CLOSE_CURLY = "”"
STRAIGHT = '"'
OPEN_CONTEXT = set(" \n\t([{—–- ")
CLOSE_CONTEXT = set(" \n\t)]}.,;:!?—–-… ")


def _straight_role(text: str, i: int) -> str:
    before = text[i - 1] if i > 0 else " "
    after = text[i + 1] if i + 1 < len(text) else " "
    can_open = before in OPEN_CONTEXT and after not in " \n\t"
    can_close = after in CLOSE_CONTEXT and before not in " \n\t"
    if can_open and not can_close:
        return "open"
    if can_close and not can_open:
        return "close"
    return "ambiguous"


def starts_with_open_quote(text: str) -> bool:
    t = text.lstrip()
    return bool(t) and (t[0] == OPEN_CURLY or (t[0] == STRAIGHT and _straight_role(t, 0) == "open"))


def quote_spans(text: str, next_text: str | None) -> list[list]:
    """Return sorted [start, end, status] spans (end exclusive) over `text`.

    status: "dialogue", "dialogue-continues" (open at paragraph end, next paragraph reopens) or
    "uncertain".
    """
    spans: list[list] = []
    open_at: int | None = None
    open_uncertain = False
    for i, ch in enumerate(text):
        ambiguous = False
        if ch == OPEN_CURLY:
            role = "open"
        elif ch == CLOSE_CURLY:
            role = "close"
        elif ch == STRAIGHT:
            role = _straight_role(text, i)
            if role == "ambiguous":
                ambiguous = True
                role = "close" if open_at is not None else "open"
        else:
            continue
        if role == "open":
            if open_at is not None:
                spans.append([open_at, i, "uncertain"])  # nested/unterminated opener
            open_at, open_uncertain = i, ambiguous
        elif open_at is None:
            prev_end = spans[-1][1] if spans else 0
            spans.append([prev_end, i + 1, "uncertain"])  # stray closer
        else:
            spans.append([open_at, i + 1, "uncertain" if (open_uncertain or ambiguous) else "dialogue"])
            open_at = None
    if open_at is not None:
        continues = (not open_uncertain) and next_text is not None and starts_with_open_quote(next_text)
        spans.append([open_at, len(text), "dialogue-continues" if continues else "uncertain"])
    return sorted(s for s in spans if s[1] > s[0])


def char_label(spans: list[list], pos: int) -> str:
    for s, e, status in spans:
        if s <= pos < e:
            return "uncertain" if status == "uncertain" else "dialogue"
    return "narration"


def sentence_mode(text: str, start: int, end: int, spans: list[list]) -> str:
    labels = set()
    for i in range(start, end):
        if text[i].isspace():
            continue
        labels.add(char_label(spans, i))
    if "uncertain" in labels:
        return "unknown"
    if labels == {"dialogue"}:
        return "dialogue"
    if labels == {"narration"} or not labels:
        return "narration"
    return "mixed"
