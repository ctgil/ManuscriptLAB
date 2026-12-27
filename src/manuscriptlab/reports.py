"""Markdown report rendering. Separates measured evidence, data quality, model interpretation,
suggested action and human disposition. No quality or authorship score is ever produced."""
from __future__ import annotations

from collections import defaultdict


def md(s) -> str:
    return (str(s).replace("\\", "\\\\").replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|")
            .replace("*", "\\*").replace("_", "\\_").replace("`", "\\`").replace("\n", " ⏎ "))


def _quote(q: str) -> str:
    return "“" + md(q) + "” _(extracted text)_"


def render(manifest: dict, evidence: list[dict], findings: dict | None, headings: dict[str, str]) -> str:
    inv = manifest["inventory"]
    L = []
    title = manifest["input"].get("title") or manifest["input"]["file_name"]
    L += [f"# ManuscriptLab report — {md(title)}", ""]
    L += [f"**Status:** {manifest['status']} · **Mode:** {manifest['mode']} · **Scope:** {md(manifest['scope'])}  ",
          f"**Run:** `{manifest['run_id']}` · **Input SHA-256:** `{manifest['input']['sha256_before']}` "
          f"(unchanged after run: {manifest['input']['sha256_after'] == manifest['input']['sha256_before']})", "",
          "> Advisory only. ManuscriptLab never edits the manuscript. Measured patterns are candidates, not defects; "
          "there is no manuscript-quality score and no AI-authorship judgement. The human decides every action.", ""]
    # ---------------- Executive summary
    promoted = [e for e in evidence if e["promoted"]]
    selected = [e for e in evidence if e["selected"]]
    L += ["## 1. Executive summary (measured)", ""]
    L += [f"- Eligible prose: **{inv['eligible_words']:,} words**, {inv['sentences']:,} sentences, {inv['paragraphs']:,} paragraphs "
          f"in {inv['sections_included']} included spine sections ({len(inv['sections_excluded'])} excluded).",
          f"- Evidence records: {len(evidence)} (promoted candidates: {len(promoted)}; selected for editorial review: {len(selected)}).",
          ]
    if findings is None:
        L += ["- Editorial model: **not run** (diagnose mode). Recommendations below are absent by design."]
    else:
        fs = findings
        L += [f"- Editorial model: `{md(fs['model'])}` digest `{fs['model_digest'][:12] if fs.get('model_digest') else 'n/a'}` "
              f"({fs['inference']}).",
              f"- Packets: {fs['packets_planned']} planned, {fs['packets_evaluated']} evaluated, {fs['packets_failed']} failed; "
              f"candidates not sent: {fs['candidates_not_sent']}.",
              f"- Findings: **{len(fs['delivered'])} delivered** (validated), {fs['rejected_count']} rejected by validation, "
              f"{fs['duplicates_merged']} merged as duplicates, {fs['abstentions']} abstentions."]
    L.append("")
    # ---------------- Scope and coverage
    L += ["## 2. Scope, coverage and data quality", ""]
    L += ["| Section | Member | Heading | Paragraphs |", "|---|---|---|---|"]
    for s in inv["included"]:
        L.append(f"| {s['section_id']} | {md(s['member_path'])} | {md(s['heading'] or '—')} | {s['paragraphs']} |")
    L.append("")
    if inv["sections_excluded"]:
        L += ["Excluded from analysis:", ""]
        L += [f"- {e['section_id']} `{md(e['member_path'])}` — {md(e['reason'])}" for e in inv["sections_excluded"]]
        L.append("")
    modes = inv.get("sentence_modes", {})
    L += [f"- Sentence quote labels: " + ", ".join(f"{k} {v}" for k, v in modes.items())
          + ". Speakers are never inferred; `unknown` marks ambiguous quotation.",
          f"- Analyzer coverage: " + "; ".join(f"{k}: {v.get('processed_words', v.get('processed_sentences'))}/"
                                              f"{v.get('eligible_words', v.get('eligible_sentences'))} "
                                              f"{'words' if 'eligible_words' in v else 'sentences'}"
                                              for k, v in manifest["coverage"]["analyzers"].items()),
          "- Headings, scene breaks and excluded sections are not counted as prose."]
    if manifest["warnings"]:
        L += ["- Warnings:"] + [f"  - {md(w)}" for w in manifest["warnings"]]
    L.append("")
    # ---------------- Pattern groups
    L += ["## 3. Measured pattern groups (candidates, not defects)", ""]
    if not promoted:
        L += ["No candidate met promotion thresholds.", ""]
    ranked = sorted(promoted, key=lambda e: e["rank"])
    detailed = [e for e in ranked if e["selected"]]
    rest = [e for e in ranked if not e["selected"]]
    for e in detailed:
        m = e["metric"]
        rate = f"{m['rate']} per {m['rate_per']:,} {m['denominator_unit']}" if m.get("rate") is not None and m.get("rate_per") else "n/a"
        L += [f"### {e['evidence_id']} · {e['rule_id']} · {md(e['label'])}", "",
              f"- Count: **{e['occurrence_total']}** in {e['affected_sections']}/{e['eligible_sections']} sections "
              f"({', '.join(f'{k}: {v}' for k, v in e['section_counts'].items())}); rate {rate}.",
              f"- Rank {e['rank']} (score {e['rank_score']}, heuristic, not a confidence); "
              f"{'selected for editorial review' if e['selected'] else 'not selected (per-rule cap)'}.",
              f"- Locations in evidence record: {len(e['locations'])} of {e['occurrence_total']}"
              + (f" — {md(e['sampling'])}" if e["sampling"] else " (complete)")
              + f"; representative instances below: {min(6, len(e['locations']))}."]
        for loc in e["locations"][:6]:
            L.append(f"  - `{loc['paragraph_id']}`[{loc['start']}:{loc['end']}] ({md(headings.get(loc['paragraph_id'][:5], ''))}): {_quote(loc['quote'])}")
        if e["notes"]:
            L.append(f"- False-positive notes: {md(' '.join(e['notes']))}")
        L.append("")
    if rest:
        L += [f"Other promoted candidates not selected for review ({len(rest)}; first 25 shown, all in evidence.jsonl):", "",
              "| Evidence | Rule | Pattern | Count | Sections |", "|---|---|---|---|---|"]
        L += [f"| {e['evidence_id']} | {e['rule_id']} | {md(e['label'])[:60]} | {e['occurrence_total']} | "
              f"{e['affected_sections']}/{e['eligible_sections']} |" for e in rest[:25]]
        L.append("")
    # ---------------- Recommendations
    L += ["## 4. Editorial interpretation and suggested actions", ""]
    if findings is None:
        L += ["Not produced in diagnose mode.", ""]
    elif not findings["delivered"]:
        L += ["**No validated findings in reviewed subset.** This is not evidence that unreviewed text is free of issues.", ""]
    else:
        L += ["Model interpretation is advisory and was validated only for reference integrity (IDs, anchors, quotes), "
              "not for artistic validity. Every item awaits your disposition.", ""]
        order = {"high": 0, "medium": 1, "low": 2}
        for f in sorted(findings["delivered"], key=lambda f: (order[f["severity"]], f["anchors"][0]["paragraph_id"], f["finding_id"])):
            L += [f"### {f['finding_id']} · {f['rule_id']} · severity {f['severity']} (model judgement)", ""]
            for a in f["anchors"]:
                fix = (f" _(position corrected from [{a['repaired_from'][0]}:{a['repaired_from'][1]}]; quote unchanged)_"
                       if a.get("repaired_from") else "")
                L.append(f"- `{a['paragraph_id']}`[{a['start']}:{a['end']}] ({md(headings.get(a['paragraph_id'][:5], ''))}): {_quote(a['quote'])}{fix}")
            L += [f"- Evidence: {', '.join(f['evidence_ids']) or 'source span only (LLM-only packet)'} · packet `{f['packet_id']}`",
                  f"- **Reader impact (model):** {md(f['assessment'])}",
                  f"- **Suggested action (model):** {md(f['recommendation'])}"]
            if f.get("example_revision"):
                L.append(f"- Illustrative minimal revision (optional, not applied): {md(f['example_revision'])}")
            L += [f"- Uncertainty: {md(f.get('uncertainty') or '—')}", "- Human disposition: **pending**", ""]
        if findings.get("abstention_notes"):
            L += ["### Protected / intentional features and abstentions (model)", ""]
            L += [f"- `{a['packet_id']}`: {md(a['reason'])}" for a in findings["abstention_notes"]]
            L.append("")
    # ---------------- Not reviewed
    L += ["## 5. Not reviewed / limitations", ""]
    not_sel = [e for e in promoted if not e["selected"]]
    L += [f"- Promoted candidates not selected for review: {len(not_sel)}.",
          f"- Non-promoted evidence (audit/cross-check only): {len(evidence) - len(promoted)} records in evidence.jsonl.",
          "- Deferred in v0.1: semantic redundancy, character/voice consistency, continuity, developmental pacing (FUT01–FUT04).",
          "- Parser-derived patterns can misfire on dialogue and complex syntax; dialogue is excluded from targeted syntax detectors."]
    if findings is not None:
        L += [f"- Packets not evaluated: {findings['packets_planned'] - findings['packets_evaluated']}; the model saw only the packets listed in findings.json, not the whole book."]
        if findings.get("rejected_reasons"):
            L += ["- Rejected model output (reasons, counts): " + "; ".join(f"{md(k)} ×{v}" for k, v in findings["rejected_reasons"].items())]
    L += ["", "## 6. Your decisions", "",
          "Edit `dispositions.json` (status: pending/accept/modify/reject/intentional/defer), then run "
          "`manuscriptlab import-feedback <run>/dispositions.json --run <run>`. Nothing is applied to the EPUB.", ""]
    return "\n".join(L) + "\n"


def headings_by_section(doc) -> dict[str, str]:
    return {s.section_id: (s.heading or s.member_path) for s in doc.sections}
