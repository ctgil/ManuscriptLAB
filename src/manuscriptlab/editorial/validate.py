"""Deterministic validation of model responses (reference integrity only, not artistic validity).

Envelope errors (not a JSON object, wrong schema_version/packet_id, missing/invalid lists, too
many findings, oversized) reject the WHOLE response. Individual findings failing any check are
rejected with a logged reason; quotations are never repaired and intended sources never inferred.

Finding ID = "F-" + first 16 hex of SHA-256 over canonical JSON of
(run_id, rule_id, sorted anchors (paragraph_id,start,end), sorted evidence_ids, normalized
recommendation). Identical IDs within a run are, by construction, identical claims and are merged
as duplicates (provenance keeps every packet_id); there is no other collision handling.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from ..config import canonical_json

SEVERITIES = {"low", "medium", "high"}
ACTIONS = {"keep", "vary", "cut", "condense", "clarify", "reorder", "split", "combine", "restore-specificity", "author-decision"}
MAX_TEXT = 2000


class EnvelopeError(ValueError):
    pass


@dataclass
class ValidationResult:
    accepted: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)  # {"reason":..., "finding": raw}
    abstentions: list[dict] = field(default_factory=list)
    malformed_abstentions: int = 0
    verdicts: list[dict] = field(default_factory=list)
    kept: list[dict] = field(default_factory=list)  # reference-validated findings with action "keep" (D53)


def parse_envelope(raw: str, packet: dict, max_findings: int, max_bytes: int) -> dict:
    if len(raw.encode("utf-8")) > max_bytes:
        raise EnvelopeError("response exceeds byte cap")
    s = raw.strip()
    try:
        obj = json.loads(s)
    except json.JSONDecodeError as exc:
        raise EnvelopeError(f"invalid JSON: {exc.msg}") from None
    if not isinstance(obj, dict):
        raise EnvelopeError("response is not a JSON object")
    if obj.get("schema_version") != "1.0":
        raise EnvelopeError("schema_version must be '1.0'")
    if obj.get("packet_id") != packet["packet_id"]:
        raise EnvelopeError("packet_id mismatch")
    if not isinstance(obj.get("findings"), list) or not isinstance(obj.get("abstentions", []), list):
        raise EnvelopeError("findings/abstentions must be lists")
    if len(obj["findings"]) > max_findings:
        raise EnvelopeError(f"too many findings ({len(obj['findings'])} > {max_findings})")
    if packet.get("prompt_variant") == "verdict-first":
        vs = obj.get("verdicts")
        if not isinstance(vs, list):
            raise EnvelopeError("verdicts must be a list")
        seen = []
        for x in vs:
            if not (isinstance(x, dict) and x.get("evidence_id") in packet["evidence_ids"]
                    and x.get("verdict") in ("leave_alone", "revise") and isinstance(x.get("reason"), str) and x["reason"].strip()):
                raise EnvelopeError("malformed verdict")
            seen.append(x["evidence_id"])
        if sorted(seen) != sorted(packet["evidence_ids"]):
            raise EnvelopeError("verdicts must give exactly one verdict per packet evidence_id")
    return obj


_ID_RE = re.compile(r"\b(?:S\d{4}-P\d{4}|S\d{4}|E-\d{6}|F-[0-9a-f]{16}|PK-\d{3}|X\d+)\b")


def _numbers(text: str) -> set[str]:
    """Numbers as written; thousands separators removed ("1,000" -> "1000"). Digits inside packet identifiers
    (paragraph, section, evidence, finding, packet, excerpt IDs) are references, not numeric claims."""
    text = _ID_RE.sub(" ", text)
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text)}


def _walk_numbers(obj, nums: set[str]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        nums.add(str(obj))
        if isinstance(obj, float):
            if obj.is_integer():
                nums.add(str(int(obj)))
            nums.update({f"{obj:.1f}", f"{obj:.2f}", str(round(obj))})
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_numbers(v, nums)
    elif isinstance(obj, list):
        for v in obj:
            _walk_numbers(v, nums)


def _allowed_numbers(packet: dict) -> set[str]:
    """Numbers the model may cite: every numeric value in the packet's evidence entries (metrics, densities,
    family member counts), numbers stated in the coverage note, counts of supplied occurrences/excerpts,
    numbers in supplied section headings, and the rate units used in the packet (1,000 and 10,000 words)."""
    view = packet["model_view"]
    nums: set[str] = {"1000", "10000"}
    for e in view["evidence"]:
        _walk_numbers({k: v for k, v in e.items() if k != "false_positive_notes"}, nums)
    nums |= _numbers(view.get("coverage_note", ""))
    nums.add(str(len(view["anchor_menu"])))
    nums.add(str(sum(1 for a in view["anchor_menu"] if a.get("kind") == "occurrence")))
    nums.add(str(len(view.get("excerpts", []))))
    for x in view.get("excerpts", []):   # chapter numbers in supplied headings ("Chapter 8")
        nums |= _numbers(x.get("section") or "")
    for e in view["evidence"]:
        if isinstance(e.get("peak_density"), dict):
            nums |= _numbers(e["peak_density"].get("section") or "")
    return nums


def check_finding(f, packet: dict, doc_blocks: dict) -> str | None:
    """Return a rejection reason or None if valid."""
    if not isinstance(f, dict):
        return "finding is not an object"
    req = {"rule_id": str, "evidence_ids": list, "anchors": list, "severity": str, "assessment": str,
           "recommendation": str}
    for k, t in req.items():
        if not isinstance(f.get(k), t):
            return f"missing or wrong type: {k}"
    if f["rule_id"] not in packet["allowed_rules"]:
        return "rule_id not allowed for packet"
    if f["severity"] not in SEVERITIES:
        return "unknown severity"
    if "action" in f and f["action"] not in ACTIONS:
        return "unknown action"
    for k in ("assessment", "recommendation"):
        if not f[k].strip() or len(f[k]) > MAX_TEXT:
            return f"empty or oversized {k}"
    ex = f.get("example_revision")
    if ex is not None and (not isinstance(ex, str) or len(ex) > MAX_TEXT):
        return "invalid example_revision"
    unc = f.get("uncertainty")
    if unc is not None and not isinstance(unc, str):
        return "invalid uncertainty"
    if packet["kind"] == "control":
        if f["evidence_ids"]:
            return "control packet finding cites evidence IDs"
    else:
        if not f["evidence_ids"]:
            return "evidence packet finding cites no evidence ID"
        if any(not isinstance(x, str) or x not in packet["evidence_ids"] for x in f["evidence_ids"]):
            return "unknown evidence ID"
    if not f["anchors"]:
        return "no anchors"
    supplied = set(packet["supplied_paragraphs"])
    menu: dict[str, list[tuple[int, int]]] = {}
    for m in packet.get("model_view", {}).get("anchor_menu", []):
        menu.setdefault(m["paragraph_id"], []).append((m["start"], m["end"]))
    fixed = []
    for a in f["anchors"]:
        if not isinstance(a, dict) or not isinstance(a.get("paragraph_id"), str) or not isinstance(a.get("quote"), str):
            return "malformed anchor"
        if not all(isinstance(a.get(k), int) and not isinstance(a.get(k), bool) for k in ("start", "end")):
            return "anchor offsets not integers"
        if a["paragraph_id"] not in supplied:
            return "anchor outside supplied spans"
        b = doc_blocks.get(a["paragraph_id"])
        if b is None:
            return "unknown paragraph"
        in_range = 0 <= a["start"] < a["end"] <= len(b.text)
        if not in_range or b.text[a["start"]:a["end"]] != a["quote"]:
            # D37/D55 offset correction: never alters the quote. Allowed only when the quote is verbatim, occurs
            # exactly once in the paragraph, and that one occurrence lies inside text this packet's anchor menu
            # offered for the paragraph (a whole menu quote, or part of one such as a sentence without its period).
            q = a["quote"]
            i = b.text.find(q) if q.strip() else -1
            offered = i >= 0 and any(s0 <= i and i + len(q) <= e0 for s0, e0 in menu.get(a["paragraph_id"], ()))
            if offered and b.text.find(q, i + 1) == -1:
                a = dict(a, start=i, end=i + len(q), repaired_from=[a["start"], a["end"]])
            elif not in_range:
                return "anchor offsets out of range"
            elif q in b.text:
                return "quote does not match source at offsets"
            else:
                return "quote not found in source paragraph"
        spans = packet.get("supplied_spans")
        if spans is not None and not any(s0 <= a["start"] and a["end"] <= e0 for s0, e0 in spans.get(a["paragraph_id"], [])):
            return "anchor outside supplied spans"
        fixed.append(a)
    f["anchors"] = fixed
    allowed = _allowed_numbers(packet)
    quoted = "".join(a["quote"] for a in f["anchors"])
    for n in _numbers(f["assessment"]) | _numbers(f["recommendation"]):
        if n not in allowed and n not in quoted:
            return f"unsupported numeric claim: {n}"
    return None


# Meaning-word check (D49): flags, never rejects or repairs. An example revision that swaps a word for
# another of the same small closed class (before->after) or adds/drops a negation can silently reverse a
# story fact while reading as a pure style fix. The owner decides; the flag only points at the swap.
MEANING_CLASSES = {
    "temporal order": {"before", "after", "until", "till", "since", "once", "while", "when", "then", "already", "yet", "still"},
    "quantity": {"all", "every", "each", "some", "any", "none", "most", "few", "many", "both", "either", "neither"},
    "frequency": {"always", "never", "often", "sometimes", "rarely", "seldom", "usually", "ever"},
    "modality": {"can", "could", "may", "might", "must", "should", "would", "will", "shall"},
}
NEGATORS = {"not", "no", "never", "nobody", "nothing", "none", "nowhere", "neither", "nor", "without", "cannot"}
_WORD_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")


def _words(text: str) -> list[str]:
    out = []
    for w in _WORD_RE.findall(text.lower().replace("\u2019", "'")):
        if w.endswith("n't"):
            out.append("not")
            w = w[:-3]
            w = {"ca": "can", "wo": "will", "sha": "shall"}.get(w, w)
        if w:
            out.append(w)
    return out


def meaning_flags(example: str | None, anchors: list[tuple[str, str]]) -> list[str]:
    """Flag closed-class swaps and negation changes between an example revision and the passage it rewrites.

    anchors: (quote, paragraph text) per anchor. A quote much shorter than the revision (a fragment such as
    one word or a dash) is replaced by its paragraph. The original is the candidate containing most of the
    revision's words; comparing against all anchors at once hid a real before->after swap behind an "after"
    in another passage. Dropped words are flagged only when the revision covers most of the original, so a
    partial rewrite is not accused of deleting what it never touched."""
    if not example or not anchors:
        return []
    ex = set(_words(example))
    if not ex:
        return []
    cands = []
    for quote, para in anchors:
        q = set(_words(quote))
        cands.append(q if len(q) >= 0.5 * len(ex) else set(_words(para)) | q)
    orig = max(cands, key=lambda c: (len(ex & c) / len(ex), -len(c)))
    covers = len(ex & orig) / (len(orig) or 1) >= 0.6
    flags = []
    for name, cls in MEANING_CLASSES.items():
        new = sorted((ex & cls) - orig)
        gone = sorted((orig & cls) - ex)
        if new and gone and covers:
            flags.append(f"{name} word changed: {'/'.join(gone)} -> {'/'.join(new)}")
    if neg_new := sorted((ex & NEGATORS) - orig):
        flags.append(f"negation added: {'/'.join(neg_new)}")
    if covers and (orig & NEGATORS) and not (ex & NEGATORS):
        flags.append(f"negation dropped: {'/'.join(sorted(orig & NEGATORS))}")
    return flags


def normalize_finding(f: dict, packet: dict, run_id: str) -> dict:
    anchors = [{"paragraph_id": a["paragraph_id"], "start": a["start"], "end": a["end"], "quote": a["quote"],
                **({"repaired_from": a["repaired_from"]} if "repaired_from" in a else {})} for a in f["anchors"]]
    anchors.sort(key=lambda a: (a["paragraph_id"], a["start"], a["end"]))
    norm_rec = " ".join(f["recommendation"].lower().split())
    key = canonical_json([run_id, f["rule_id"], [[a["paragraph_id"], a["start"], a["end"]] for a in anchors],
                          sorted(f["evidence_ids"]), norm_rec])
    return {"finding_id": "F-" + hashlib.sha256(key.encode()).hexdigest()[:16], "run_id": run_id,
            "packet_id": packet["packet_id"], "packet_kind": packet["kind"], "rule_id": f["rule_id"],
            "evidence_ids": sorted(f["evidence_ids"]), "anchors": anchors, "severity": f["severity"],
            "assessment": f["assessment"].strip(), "recommendation": f["recommendation"].strip(),
            **({"action": f["action"]} if f.get("action") else {}),
            "example_revision": f.get("example_revision") or None, "uncertainty": (f.get("uncertainty") or "").strip() or None,
            "provenance": [packet["packet_id"]], "label": "model interpretation (validated references only)"}


def validate_response(raw: str, packet: dict, doc_blocks: dict, run_id: str, max_findings: int, max_bytes: int) -> ValidationResult:
    obj = parse_envelope(raw, packet, max_findings, max_bytes)
    res = ValidationResult()
    verdict = {x["evidence_id"]: x["verdict"] for x in obj.get("verdicts") or []}
    for x in obj.get("verdicts") or []:
        res.verdicts.append({"packet_id": packet["packet_id"], "evidence_id": x["evidence_id"], "verdict": x["verdict"],
                             "reason": x["reason"].strip()[:MAX_TEXT]})
    for f in obj["findings"]:
        reason = None
        if verdict and isinstance(f, dict) and isinstance(f.get("evidence_ids"), list):
            if any(verdict.get(e) == "leave_alone" for e in f["evidence_ids"] if isinstance(e, str)):
                reason = "finding contradicts the model's own leave_alone verdict"
        reason = reason or check_finding(f, packet, doc_blocks)
        if reason:
            res.rejected.append({"packet_id": packet["packet_id"], "reason": reason, "finding": f})
        else:
            nf = normalize_finding(f, packet, run_id)
            flags = meaning_flags(nf["example_revision"], [(a["quote"], doc_blocks[a["paragraph_id"]].text) for a in nf["anchors"]])
            if flags:
                nf["meaning_flags"] = flags
            (res.kept if nf.get("action") == "keep" else res.accepted).append(nf)
    for a in obj.get("abstentions", []):
        if isinstance(a, dict) and isinstance(a.get("reason"), str) and a["reason"].strip():
            res.abstentions.append({"packet_id": packet["packet_id"], "rule_id": a.get("rule_id"), "reason": a["reason"].strip()[:MAX_TEXT]})
        else:
            res.malformed_abstentions += 1  # counted, not displayed as an editorial statement
    return res


def merge(delivered: list[dict], new: list[dict]) -> int:
    """Merge new validated findings into delivered; identical IDs (or identical rule+anchor set) merge.
    Overlapping anchors with the same rule are kept and cross-referenced, never erased."""
    dups = 0
    by_id = {f["finding_id"]: f for f in delivered}
    by_anchor = {(f["rule_id"], tuple((a["paragraph_id"], a["start"], a["end"]) for a in f["anchors"])): f for f in delivered}
    for f in new:
        akey = (f["rule_id"], tuple((a["paragraph_id"], a["start"], a["end"]) for a in f["anchors"]))
        existing = by_id.get(f["finding_id"]) or by_anchor.get(akey)
        if existing:
            dups += 1
            existing["provenance"] = sorted(set(existing["provenance"]) | set(f["provenance"]))
            if existing["recommendation"] != f["recommendation"]:
                existing.setdefault("alternative_recommendations", []).append(f["recommendation"])
            continue
        for g in delivered:
            if g["rule_id"] == f["rule_id"] and any(a["paragraph_id"] == b["paragraph_id"] and a["start"] < b["end"] and b["start"] < a["end"]
                                                    for a in f["anchors"] for b in g["anchors"]):
                f.setdefault("overlaps_with", []).append(g["finding_id"])
        delivered.append(f)
        by_id[f["finding_id"]] = f
        by_anchor[akey] = f
    return dups
