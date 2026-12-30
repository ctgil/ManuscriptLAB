"""Markdown report rendering. Separates measured evidence, data quality, model interpretation,
suggested action and human disposition. No quality or authorship score is ever produced."""
from __future__ import annotations

from collections import defaultdict


def md(s) -> str:
    return (str(s).replace("\\", "\\\\").replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|")
            .replace("*", "\\*").replace("_", "\\_").replace("`", "\\`").replace("\n", " ⏎ "))


def _quote(q: str) -> str:
    return "“" + md(q) + "” _(extracted text)_"


def _in_context(blocks, loc) -> str:
    """The full sentence(s) containing an occurrence, with the occurrence in bold."""
    if not blocks or loc["paragraph_id"] not in blocks:
        return _quote(loc["quote"])
    b = blocks[loc["paragraph_id"]]
    ss = [s for s in b.sentences if s.start < loc["end"] and loc["start"] < s.end] or []
    if not ss:
        return _quote(loc["quote"])
    a, z = ss[0].start, ss[-1].end
    t = b.text
    return ("“" + md(t[a:loc["start"]]) + "**" + md(t[loc["start"]:loc["end"]]) + "**" + md(t[loc["end"]:z])
            + "” _(extracted text; occurrence in bold)_")


def _profile(metrics: dict, inv: dict, headings: dict) -> list[str]:
    st, lx = metrics.get("style", {}), metrics.get("lexical", {})
    if not st:
        return []
    L = ["### Prose profile (measured; descriptive, not a quality score)", ""]
    d = st["sentence_length_words"]
    L.append(f"- Sentence length (words): mean {d['mean']:.1f}, median {d['median']:g}, middle 80% {d['q10']:g}–{d['q90']:g}, "
             f"range {d['min']}–{d['max']} (n = {d['n']:,}).")
    if st.get("sentence_length_histogram"):
        L.append("- Distribution: " + " · ".join(f"{h['bucket']}: {h['count']:,} ({h['share']:.0%})"
                                               for h in st["sentence_length_histogram"]) + ".")
    bym = st.get("sentence_length_by_mode", {})
    L.append("- Mean sentence length by quote label: " + ", ".join(
        f"{k} {v['mean']:.1f} (n {v['n']:,})" for k, v in bym.items() if v.get("n")) + ".")
    share = st.get("word_share_by_quote_label", {})
    modes = inv.get("sentence_modes", {})
    L.append("- Dialogue vs narration: " + ", ".join(f"{k} {v:.1%} of words" for k, v in share.items() if v is not None)
             + "; sentences " + ", ".join(f"{k} {v:,}" for k, v in modes.items()) + ".")
    m = lx.get("mattr", {})
    per = {k: v["value"] for k, v in lx.get("mattr_per_section", {}).items() if v.get("value") is not None}
    if m.get("value") is not None:
        lo = min(per, key=per.get) if per else None
        hi = max(per, key=per.get) if per else None
        L.append(f"- Lexical diversity (MATTR, {m['window']}-word window): {m['value']:.3f} overall"
                 + (f"; by chapter {per[lo]:.3f} ({md(headings.get(lo, lo))}) to {per[hi]:.3f} ({md(headings.get(hi, hi))})" if per else "")
                 + ". Diversity is not a quality ranking.")
    ps = st.get("per_section", {})
    if ps:
        L += ["", "| Section | Words | Mean sentence length | Dialogue share | MATTR |", "|---|---|---|---|---|"]
        for sid, v in ps.items():
            mean = v["sentence_length_words"]["mean"]
            L.append(f"| {md(headings.get(sid, sid))} | {v['words']:,} | {'' if mean is None else format(mean, '.1f')} | "
                     f"{'' if v.get('dialogue_word_share') is None else format(v['dialogue_word_share'], '.0%')} | "
                     f"{format(per[sid], '.3f') if sid in per else ''} |")
    L.append("")
    return L


def render(manifest: dict, evidence: list[dict], findings: dict | None, headings: dict[str, str],
           metrics: dict | None = None, blocks: dict | None = None) -> str:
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
              f"{fs.get('kept_count', 0)} left alone by the model, {fs['duplicates_merged']} merged as duplicates, "
              f"{fs['abstentions']} abstentions."]
    L.append("")
    L += _profile(metrics or {}, inv, headings)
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
              f"{'selected for editorial review' if e['selected'] else 'not selected (per-rule cap)'}"
              + (f"; ranking reduced ×{e['rank_adjustment']['weight']} as {e['rank_adjustment']['category'].replace('_', ' ')}"
                 if e.get("rank_adjustment") else "") + ".",
              f"- Locations in evidence record: {len(e['locations'])} of {e['occurrence_total']}"
              + (f" — {md(e['sampling'])}" if e["sampling"] else " (complete)")
              + f"; representative instances below: {min(6, len(e['locations']))}."]
        if e.get("extra", {}).get("members"):
            L.append("- Family members (original counts): " + "; ".join(f"“{md(m['label'])}” {m['count']}" for m in e["extra"]["members"][:8])
                     + (" …" if len(e["extra"]["members"]) > 8 else "") + ".")
        dn = e.get("section_density")
        if dn:
            peaks = ", ".join(f"{md(headings.get(s, s))} {dn['per_section'][s]}" for s in dn["peak_sections"][:3])
            L.append(f"- Density per 1,000 words: {dn['overall']} overall; highest {dn['max']} in {md(headings.get(dn['max_section'], dn['max_section']))}"
                     + (f"; peaks (≥ 2× overall): {peaks}" if peaks else "") + ".")
        lc = e.get("local_clusters") or {}
        sw = lc.get("sentence_window")
        if sw and sw["clusters"]:
            t0 = sw["top"][0]
            L.append(f"- Local clusters: {sw['clusters']} (≥ {sw['min_occurrences']} within {sw['window']} sentences); largest "
                     f"{t0['count']} occurrences over {t0['span_units']} sentences ({t0['first_paragraph']}–{t0['last_paragraph']}).")
        for loc in e["locations"][:6]:
            L.append(f"  - `{loc['paragraph_id']}`[{loc['start']}:{loc['end']}] ({md(headings.get(loc['paragraph_id'][:5], ''))}): {_in_context(blocks, loc)}")
        if e["notes"]:
            L.append(f"- False-positive notes: {md(' '.join(e['notes']))}")
        L.append("")
    if rest:
        L += [f"Other promoted candidates not selected for review ({len(rest)}; first 25 shown, all in evidence.jsonl):", "",
              "| Evidence | Rule | Pattern | Count | Sections | Ranking note |", "|---|---|---|---|---|---|"]
        L += [f"| {e['evidence_id']} | {e['rule_id']} | {md(e['label'])[:60]} | {e['occurrence_total']} | "
              f"{e['affected_sections']}/{e['eligible_sections']} | "
              f"{md(e['rank_adjustment']['category'].replace('_', ' ')) if e.get('rank_adjustment') else ''} |" for e in rest[:25]]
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
                for fl in f.get("meaning_flags") or []:
                    L.append(f"  - ⚠ Check meaning: {md(fl)} (the revision may change what happens, not just how it reads)")
            L += [f"- Uncertainty: {md(f.get('uncertainty') or '—')}", "- Human disposition: **pending**", ""]
    if findings is not None and findings.get("kept"):
        L += ["### Text the model would leave alone (action \"keep\"; quotes validated)", "",
              "Not suggestions: the model judged these flagged passages work as written.", ""]
        for f in findings["kept"]:
            more = f" (+{len(f['anchors']) - 1} more)" if len(f["anchors"]) > 1 else ""
            L.append(f"- `{f['anchors'][0]['paragraph_id']}` · {f['rule_id']} · {_quote(f['anchors'][0]['quote'])}{more}: "
                     f"{md(f['assessment'])}")
        L.append("")
    if findings is not None:
        if findings.get("verdicts"):
            L += ["### Model verdicts per evidence group (verdict-first prompt)", "",
                  "The model decided per group whether to leave the writing alone before writing any finding.", "",
                  "| Packet | Evidence | Verdict | Model's reason |", "|---|---|---|---|"]
            L += [f"| `{x['packet_id']}` | `{x['evidence_id']}` | {'leave alone' if x['verdict'] == 'leave_alone' else '**revise**'} "
                  f"| {md(x['reason']).replace('|', '/')} |" for x in findings["verdicts"]]
            L.append("")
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
