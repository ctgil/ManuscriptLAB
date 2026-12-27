"""Numbers-only comparison of two runs (baseline vs revised). Emits counts and rates, never manuscript text,
so the output can be shared without exposing prose. Pattern labels (which can contain manuscript words) are
deliberately omitted; rules and pattern-family IDs are generic.

Measures
* candidates: evidence records, promoted, selected (overall, by rule, by pattern family)
* ranking categories among promoted / selected (revised runs only)
* detection coverage: distinct hit spans per rule (all records = measurements), and the share of the baseline's
  promoted spans that still lie inside a promoted span of the revised run
* editorial workload and validation: packets, prompt bytes/tokens, latency, delivered, rejected (+reasons),
  abstentions, corrected anchors
* usefulness / false positives from optional labels files (human or provisional assessor, reported as such)
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path


def _family(pattern_id: str) -> str:
    # strip label-bearing suffixes (e.g. "SYN04-OPENER-BURST:she" -> "SYN04-OPENER-BURST")
    return re.split(r"[:]", pattern_id)[0]


def _evidence(run: Path) -> list[dict]:
    return [json.loads(line) for line in (run / "evidence.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def _spans(run: Path, evidence: list[dict], promoted_only: bool) -> dict[str, set]:
    rule_of = {e["evidence_id"]: e["rule_id"] for e in evidence if e["promoted"] or not promoted_only}
    out: dict[str, set] = defaultdict(set)
    con = sqlite3.connect(run / "manuscriptlab.sqlite")
    try:
        for eid, pid, s, e in con.execute("SELECT evidence_id, paragraph_id, start, end FROM hits"):
            if eid in rule_of:
                out[rule_of[eid]].add((pid, s, e))
    finally:
        con.close()
    return out


def diagnostics(run: Path) -> dict:
    ev = _evidence(run)
    prom = [e for e in ev if e["promoted"]]
    sel = [e for e in ev if e["selected"]]
    spans_all = _spans(run, ev, False)
    cat = lambda es: dict(sorted(Counter((e.get("rank_adjustment") or {}).get("category") or "distinctive" for e in es).items()))
    return {
        "evidence_records": len(ev), "promoted": len(prom), "selected": len(sel),
        "promoted_by_rule": dict(sorted(Counter(e["rule_id"] for e in prom).items())),
        "selected_by_rule": dict(sorted(Counter(e["rule_id"] for e in sel).items())),
        "promoted_by_family": dict(sorted(Counter(_family(e["pattern_id"]) for e in prom).items())),
        "selected_by_family": dict(sorted(Counter(_family(e["pattern_id"]) for e in sel).items())),
        "promoted_by_ranking_category": cat(prom), "selected_by_ranking_category": cat(sel),
        "distinct_hit_spans_by_rule": {r: len(v) for r, v in sorted(spans_all.items())},
        "selected_occurrences_total": sum(e["occurrence_total"] for e in sel),
    }


def retained_coverage(base: Path, new: Path) -> dict:
    """Share of the baseline's promoted hit spans that overlap a promoted hit span in the revised run (same rule)."""
    b = _spans(base, _evidence(base), True)
    n = _spans(new, _evidence(new), True)
    out = {}
    for rule, spans in sorted(b.items()):
        idx: dict[str, list] = defaultdict(list)
        for pid, s, e in n.get(rule, ()):
            idx[pid].append((s, e))
        kept = sum(1 for pid, s, e in spans if any(s2 < e and s < e2 for s2, e2 in idx.get(pid, ())))
        out[rule] = {"baseline_promoted_spans": len(spans), "still_promoted": kept,
                     "share": round(kept / len(spans), 4) if spans else None}
    return out


def editorial(run: Path, labels: dict | None) -> dict:
    m = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    f = json.loads((run / "findings.json").read_text(encoding="utf-8"))
    inf = m["editorial"]["inference_summary"]
    pk = m["editorial"]["packets"]
    out = {
        "model": m["editorial"]["model"].get("model"), "prompt_template": m["editorial"]["prompt_template"],
        "status": m["status"], "packets": len(pk), "packets_evaluated": f["packets_evaluated"],
        "evidence_packets_by_rule": dict(sorted(Counter(r for p in pk if p["kind"] == "evidence" for r in p["rules"]).items())),
        "prompt_bytes_total": sum(p["prompt_bytes"] for p in pk),
        "prompt_bytes_mean": round(sum(p["prompt_bytes"] for p in pk) / len(pk)) if pk else None,
        "prompt_tokens_total": inf["prompt_tokens_total"], "eval_tokens_total": inf["eval_tokens_total"],
        "latency_s_total": inf["latency_s_total"],
        "findings_delivered": len(f["delivered"]), "findings_rejected": f["rejected_count"],
        "rejected_reasons": f["rejected_reasons"], "abstentions": f["abstentions"],
        "malformed_abstentions": f["malformed_abstentions"], "anchors_repaired": f.get("anchors_repaired", 0),
        "delivered_by_rule": dict(sorted(Counter(x["rule_id"] for x in f["delivered"]).items())),
        "mean_anchor_chars": round(sum(len(a["quote"]) for x in f["delivered"] for a in x["anchors"])
                                   / max(1, sum(len(x["anchors"]) for x in f["delivered"])), 1),
    }
    if labels:
        lab = labels["labels"]
        d_ids = [x["finding_id"] for x in f["delivered"]]
        judged = [lab[i] for i in d_ids if i in lab and lab[i].get("useful") is not None]  # null = not yet judged
        out["labels"] = {
            "assessor": labels.get("assessor"), "assessor_kind": labels.get("assessor_kind"),
            "delivered_labelled": len(judged), "delivered_unlabelled": len(d_ids) - len(judged),
            "useful": sum(1 for j in judged if j.get("useful")),
            "false_positive": sum(1 for j in judged if j.get("false_positive")),
            "useful_rate": round(sum(1 for j in judged if j.get("useful")) / len(judged), 4) if judged else None,
            "false_positive_rate": round(sum(1 for j in judged if j.get("false_positive")) / len(judged), 4) if judged else None,
            "packets_with_useful_finding": len({x["packet_id"] for x in f["delivered"] if lab.get(x["finding_id"], {}).get("useful")}),
            "rejected_that_would_have_been_useful": labels.get("rejected_useful", None),
            "candidate_labels": labels.get("candidates"),
        }
    return out


def _delta(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return {"baseline": a, "revised": b, "change": round(b - a, 4)}
    return {"baseline": a, "revised": b}


def run_compare(base: Path, new: Path, base_review: Path | None, new_review: Path | None,
                base_labels: Path | None, new_labels: Path | None, out: Path) -> int:
    from .store import write_json
    res = {"schema_version": "1.0", "note": "Numbers only; no manuscript text or pattern labels.",
           "diagnostics": {}, "detection_coverage_retained": retained_coverage(base, new)}
    db, dn = diagnostics(base), diagnostics(new)
    for k in db.keys() | dn.keys():
        res["diagnostics"][k] = _delta(db.get(k), dn.get(k))
    if base_review and new_review:
        lb = json.loads(base_labels.read_text()) if base_labels else None
        ln = json.loads(new_labels.read_text()) if new_labels else None
        eb, en = editorial(base_review, lb), editorial(new_review, ln)
        res["editorial"] = {k: _delta(eb.get(k), en.get(k)) for k in eb.keys() | en.keys()}
    write_json(out, res)
    d = res["diagnostics"]
    print("| Measure | Baseline | Revised |\n|---|---|---|")
    for k in ("evidence_records", "promoted", "selected", "selected_occurrences_total"):
        print(f"| {k} | {d[k]['baseline']} | {d[k]['revised']} |")
    if "editorial" in res:
        for k in ("packets", "prompt_bytes_mean", "prompt_tokens_total", "latency_s_total", "findings_delivered",
                  "findings_rejected", "abstentions", "anchors_repaired"):
            e = res["editorial"][k]
            print(f"| {k} | {e['baseline']} | {e['revised']} |")
        lab = res["editorial"].get("labels")
        if lab:
            for side in ("baseline", "revised"):
                v = lab.get(side) or {}
                if v:
                    print(f"| labels ({side}, {v.get('assessor_kind')}) | useful {v['useful']}/{v['delivered_labelled']} | "
                          f"false positive {v['false_positive']}/{v['delivered_labelled']} |")
    print(f"Written: {out}")
    return 0
