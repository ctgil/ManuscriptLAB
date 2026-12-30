"""Deterministic diagnostic pipeline: ingest -> parse -> analyzers -> ranked evidence -> artifacts."""
from __future__ import annotations

import json
import math
import platform
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .analyzers import lexical, style, syntax
from .analyzers.common import AnalyzerResult, Corpus, EvidenceDraft, clusters
from .config import RULES_DIR, sha256_file, sha256_obj
from .document import Document
from .ingest import ingest, inventory
from .nlp import ParsedParagraph, process, verify_offsets
from .store import init_db, save_document, write_json, write_jsonl

SCHEMA_VERSION = "1.0"
ANALYZERS = (lexical, syntax, style)


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rules_fingerprint() -> dict:
    out = {}
    for p in sorted(RULES_DIR.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(RULES_DIR))] = sha256_file(p)
    return out


@dataclass
class Diagnosis:
    run_id: str
    doc: Document
    paragraphs: list[ParsedParagraph]
    corpus: Corpus
    results: list[AnalyzerResult]
    evidence: list[dict]          # numbered evidence records (full hits under "_hits")
    inventory: dict
    coverage: dict


def _burst(hits, corpus: Corpus, window=5) -> float:
    pos = sorted(corpus.para_pos[h.paragraph_id] for h in hits)
    best, j = 0, 0
    for i in range(len(pos)):
        while pos[i] - pos[j] >= window:
            j += 1
        best = max(best, i - j + 1)
    return min(1.0, best / 3)


def _densities(hits, sec_of, corpus: Corpus) -> dict | None:
    """Chapter-length-normalized densities (occurrences per 1,000 eligible words of each section)."""
    if not hits or corpus.total_words == 0:
        return None
    counts: dict[str, int] = {}
    for h in hits:
        counts[sec_of[h.paragraph_id]] = counts.get(sec_of[h.paragraph_id], 0) + 1
    overall = len(hits) * 1000 / corpus.total_words
    per = {sid: round(counts.get(sid, 0) * 1000 / wds, 3) for sid, wds in corpus.section_words.items() if wds}
    vals = list(per.values())
    mean = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
    peaks = sorted((sid for sid, v in per.items() if counts.get(sid, 0) >= 2 and v >= 2 * overall), key=lambda s: -per[s])
    return {"unit": "per 1,000 eligible words", "overall": round(overall, 3), "per_section": per,
            "max": max(vals), "max_section": max(per, key=per.get), "max_to_overall": round(max(vals) / overall, 3),
            "cv_across_sections": round(sd / mean, 3) if mean else None, "peak_sections": peaks}


def _local_clusters(hits, sent_pos, corpus: Corpus, cl: dict) -> dict:
    """Rolling-window repetition clusters over sentence and paragraph positions (reading order)."""
    out = {}
    for unit, window, key in (("sentence", cl["sentence_window"], lambda h: sent_pos.get(h.sentence_id)),
                              ("paragraph", cl["paragraph_window"], lambda h: corpus.para_pos[h.paragraph_id])):
        hs = sorted((h for h in hits if key(h) is not None), key=key)
        pos = [key(h) for h in hs]
        cs = clusters(pos, window, cl["min_occurrences"])
        top = sorted(cs, key=lambda c: (-(c[1] - c[0] + 1), c[0]))[:3]
        out[f"{unit}_window"] = {"window": window, "min_occurrences": cl["min_occurrences"], "clusters": len(cs),
                                 "occurrences_in_clusters": sum(b - a + 1 for a, b in cs),
                                 "max_cluster": max((b - a + 1 for a, b in cs), default=0),
                                 "top": [{"count": b - a + 1, "first_paragraph": hs[a].paragraph_id,
                                          "last_paragraph": hs[b].paragraph_id, "span_units": pos[b] - pos[a] + 1}
                                         for a, b in top]}
    return out


def _sample(n: int, k: int) -> list[int]:
    if n <= k:
        return list(range(n))
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def _sparse(rule_id: str, dens: dict | None, lc: dict | None, rk: dict) -> bool:
    """True when a habit-type rule (ranking.sparse_rules) fires below ranking.sparse_max_rate per 1,000 eligible
    words AND has no sentence- or paragraph-window cluster: isolated single uses, not a pattern."""
    sp = rk.get("sparse_rules") or []
    if rule_id not in sp or not dens or not lc:
        return False
    return dens["overall"] < rk.get("sparse_max_rate", 0.0) and all(v["clusters"] == 0 for v in lc.values())


def build_evidence(run_id: str, doc: Document, corpus: Corpus, results: list[AnalyzerResult], cfg: dict) -> list[dict]:
    rk = cfg["ranking"]
    w = rk["weights"]
    texts = {p.paragraph_id: p.text for p in corpus.paragraphs}
    sec_of = {p.paragraph_id: p.section_id for p in corpus.paragraphs}
    eligible_sections = len(corpus.section_ids)
    cw = rk.get("category_weights", {})
    cl = cfg["clustering"]
    sent_pos = {s.sentence.sentence_id: i for i, (_, s) in enumerate(corpus.sentences())}
    drafts: list[tuple[AnalyzerResult, EvidenceDraft]] = [(r, d) for r in results for d in r.evidence]
    drafts.sort(key=lambda x: (x[1].rule_id, x[1].analyzer, x[1].pattern_id))
    records = []
    for n, (r, d) in enumerate(drafts, 1):
        hits = d.hits
        affected = sorted({sec_of[h.paragraph_id] for h in hits})
        section_counts = {sid: sum(1 for h in hits if sec_of[h.paragraph_id] == sid) for sid in affected}
        count = len(hits)
        metric = d.metric or {"name": "count", "value": count, "denominator": corpus.total_words,
                              "denominator_unit": "eligible words", "rate_per": cfg["lexical"]["rate_per"],
                              "rate": None if corpus.total_words == 0 else round(count * cfg["lexical"]["rate_per"] / corpus.total_words, 4)}
        idx = _sample(count, rk["max_locations_per_evidence"])
        locs = [{"paragraph_id": hits[i].paragraph_id, "sentence_id": hits[i].sentence_id, "start": hits[i].start,
                 "end": hits[i].end, "quote": texts[hits[i].paragraph_id][hits[i].start:hits[i].end],
                 **({"group": hits[i].group} if hits[i].group is not None else {})} for i in idx]
        score = None
        cat = d.extra.get("rank_category")
        dens = _densities(hits, sec_of, corpus)
        lc = _local_clusters(hits, sent_pos, corpus, cl) if hits else None
        if not cat and _sparse(d.rule_id, dens, lc, rk):
            cat = "sparse_scattered"  # D51: rare and never bunched; a habit-type rule has no habit to report
        weight = cw.get(cat, 1.0) if cat else 1.0
        if d.promoted and hits:
            score = round(weight * (w["count"] * math.log2(1 + count) + w["section_spread"] * (len(affected) / max(1, eligible_sections))
                                    + w["burst"] * _burst(hits, corpus) + w["specificity"] * d.specificity), 6)
        records.append({
            "schema_version": SCHEMA_VERSION, "run_id": run_id, "evidence_id": f"E-{n:06d}",
            "document_sha256": doc.sha256,
            "analyzer": {"id": r.analyzer_id, "version": r.version, "config_sha256": r.config_sha256},
            "rule_id": d.rule_id, "pattern_id": d.pattern_id, "label": d.label, "scope": d.scope,
            "metric": metric, "eligible_sections": eligible_sections, "affected_sections": len(affected),
            "section_counts": section_counts,
            "occurrence_total": count,
            "distinct_sentences": len({h.sentence_id for h in hits if h.sentence_id}),
            "distinct_paragraphs": len({h.paragraph_id for h in hits}),
            "locations": locs, "locations_complete": len(locs) == count,
            "sampling": None if len(locs) == count else f"{len(locs)} of {count} evenly spaced by source order; full list in local store",
            "promoted": bool(d.promoted and hits), "rank_score": score, "rank": None, "selected": False,
            "specificity": d.specificity, "notes": d.notes, "extra": d.extra,
            "rank_adjustment": {"category": cat, "weight": weight} if cat else None,
            "section_density": dens,
            "local_clusters": lc,
            "_hits": [{"paragraph_id": h.paragraph_id, "sentence_id": h.sentence_id, "start": h.start, "end": h.end,
                       **({"group": h.group} if h.group is not None else {})} for h in hits],
        })
    promoted = sorted((r for r in records if r["promoted"]),
                      key=lambda r: (-r["rank_score"], r["rule_id"], r["pattern_id"]))
    per_rule: dict[str, int] = {}
    for i, r in enumerate(promoted, 1):
        r["rank"] = i
        if r.get("rank_adjustment") and r["rank_adjustment"]["weight"] < 1 and not rk.get("select_downweighted", False):
            continue  # down-weighted categories stay promoted and listed, but do not take review slots
        per_rule[r["rule_id"]] = per_rule.get(r["rule_id"], 0) + 1
        r["selected"] = per_rule[r["rule_id"]] <= rk["top_n_per_rule"]
    return records


def validate_evidence_anchors(records: list[dict], doc: Document) -> list[str]:
    blocks = doc.block_index()
    errors = []
    for r in records:
        for loc in r["locations"]:
            b = blocks.get(loc["paragraph_id"])
            if b is None or not (0 <= loc["start"] < loc["end"] <= len(b.text)) or b.text[loc["start"]:loc["end"]] != loc["quote"]:
                errors.append(f"{r['evidence_id']} ({r['pattern_id']}): invalid anchor {loc['paragraph_id']}[{loc['start']}:{loc['end']}]")
            if loc.get("sentence_id"):
                s = next((s for s in b.sentences if s.sentence_id == loc["sentence_id"]), None) if b else None
                if s is None or not (s.start <= loc["start"] and loc["start"] < s.end):
                    errors.append(f"{r['evidence_id']}: anchor not inside sentence {loc['sentence_id']}")
        for h in r["_hits"]:
            b = blocks.get(h["paragraph_id"])
            if b is None or not (0 <= h["start"] < h["end"] <= len(b.text)):
                errors.append(f"{r['evidence_id']} ({r['pattern_id']}): invalid stored hit {h}")
    return errors


def diagnose(epub: Path, cfg: dict, run_id: str) -> Diagnosis:
    doc = ingest(epub, cfg)
    paragraphs = process(doc, cfg)
    errors = verify_offsets(doc)
    if errors:
        raise RuntimeError("Sentence offset verification failed: " + "; ".join(errors[:5]))
    corpus = Corpus.build(paragraphs, [s.section_id for s in doc.included_sections()])
    if corpus.total_words == 0:
        raise RuntimeError("No eligible words after segmentation")
    results = [a.analyze(corpus, cfg) for a in ANALYZERS]
    evidence = build_evidence(run_id, doc, corpus, results, cfg)
    errs = validate_evidence_anchors(evidence, doc)
    if errs:
        raise RuntimeError("Evidence anchor validation failed: " + "; ".join(errs[:5]))
    inv = inventory(doc)
    modes = {}
    for _, b in doc.eligible_blocks():
        for s in b.sentences:
            modes[s.mode] = modes.get(s.mode, 0) + 1
    inv.update({"eligible_words": corpus.total_words, "sentences": corpus.total_sentences,
                "sentence_modes": dict(sorted(modes.items())),
                "sentence_mode_share": {k: round(v / corpus.total_sentences, 4) for k, v in sorted(modes.items())},
                "split_paragraphs": doc.segmentation.get("split_paragraphs", [])})
    coverage = {r.analyzer_id: r.coverage for r in results}
    return Diagnosis(run_id, doc, paragraphs, corpus, results, evidence, inv, coverage)


def public_evidence(records: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if k != "_hits"} for r in records]


def write_diagnostic_artifacts(out: Path, dx: Diagnosis, cfg: dict, include_source_text=True) -> None:
    con = init_db(out / "manuscriptlab.sqlite")
    try:
        with con:
            con.execute("INSERT INTO runs (run_id, mode, document_sha256, source_name, started_utc, config_sha256) VALUES (?,?,?,?,?,?)",
                        (dx.run_id, "diagnose", dx.doc.sha256, dx.doc.source_name, utcnow(), sha256_obj(cfg)))
        save_document(con, dx.run_id, dx.doc)
        with con:
            for r in dx.results:
                for k, v in r.metrics.items():
                    con.execute("INSERT INTO metrics VALUES (?,?,?,?)", (dx.run_id, r.analyzer_id, k, json.dumps(v, ensure_ascii=False)))
            for e in dx.evidence:
                con.execute("INSERT INTO evidence VALUES (?,?,?,?,?)",
                            (dx.run_id, e["evidence_id"], e["rule_id"], e["analyzer"]["id"],
                             json.dumps({k: v for k, v in e.items() if k != "_hits"}, ensure_ascii=False)))
                for i, h in enumerate(e["_hits"]):
                    con.execute("INSERT INTO hits VALUES (?,?,?,?,?,?)",
                                (dx.run_id, e["evidence_id"], i, h["paragraph_id"], h["start"], h["end"]))
    finally:
        con.close()
    rows = []
    for s in dx.doc.sections:
        for b in s.blocks:
            row = {"schema_version": SCHEMA_VERSION, "section_id": s.section_id, "spine_ordinal": s.spine_ordinal,
                   "member_path": s.member_path, "section_included": s.included, "paragraph_id": b.paragraph_id,
                   "block_ordinal": b.block_ordinal, "kind": b.kind, "heading": s.heading,
                   "chars": len(b.text), "quote_spans": b.quote_spans,
                   "sentences": [{"sentence_id": t.sentence_id, "start": t.start, "end": t.end, "mode": t.mode} for t in b.sentences]}
            if include_source_text:
                row["text"] = b.text
            rows.append(row)
    write_jsonl(out / "source_map.jsonl", rows)
    write_jsonl(out / "evidence.jsonl", public_evidence(dx.evidence))
    write_json(out / "metrics.json", {"schema_version": SCHEMA_VERSION, "run_id": dx.run_id,
                                      "analyzers": {r.analyzer_id: {"version": r.version, "config_sha256": r.config_sha256,
                                                                    "metrics": r.metrics, "warnings": r.warnings,
                                                                    "coverage": r.coverage} for r in dx.results}})


def base_manifest(dx: Diagnosis, cfg: dict, mode: str, epub: Path, started: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION, "run_id": dx.run_id, "mode": mode, "tool": "manuscriptlab",
        "tool_version": __version__, "started_utc": started, "finished_utc": None,
        "input": {"file_name": epub.name, "sha256_before": dx.doc.sha256, "sha256_after": None,
                  "bytes": epub.stat().st_size, "opf_path": dx.doc.opf_path, "title": dx.doc.title,
                  "language": dx.doc.language},
        "parser_version": dx.doc.parser_version, "ingest_config_sha256": dx.doc.ingest_config_sha256,
        "segmentation": dx.doc.segmentation,
        "config_sha256": sha256_obj(cfg), "rules_sha256": rules_fingerprint(),
        "analyzers": [{"id": r.analyzer_id, "version": r.version, "config_sha256": r.config_sha256} for r in dx.results],
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(), "machine": platform.machine()},
        "inventory": dx.inventory, "coverage": {"analyzers": dx.coverage},
        "evidence": {"records": len(dx.evidence), "promoted": sum(e["promoted"] for e in dx.evidence),
                     "selected_for_review": sum(e["selected"] for e in dx.evidence)},
        "warnings": list(dx.doc.warnings) + [w for r in dx.results for w in r.warnings],
        "status": None, "scope": None, "exit_code": None,
    }
