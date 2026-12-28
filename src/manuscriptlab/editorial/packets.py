"""Evidence packets: bounded, source-backed questions for the editorial model.

v0.2 (quality iteration 1): a packet carries EXCERPTS made of complete sentences, not isolated
matched words. For each selected occurrence the excerpt holds the matching sentence(s) plus
`excerpt_sentences_before/after` adjacent sentences (crossing paragraph boundaries within the same
section); a short paragraph (<= `full_paragraph_max_words`) is supplied whole. Overlapping excerpts
merge. Occurrences are chosen as a labelled mix of
  * concentrated   - consecutive occurrences from the densest local cluster,
  * possibly_intentional - in dialogue, repeated within one paragraph (refrain/anaphora), or at a
                     section's first/last paragraph,
  * typical        - evenly spaced by source order (fills the rest).
The "anchor menu" lists exact paragraph_id/start/end/quote for every supplied sentence and every
occurrence, so the model can cite without counting characters. `supplied_spans` records exactly
which text was shown; anchors outside those spans are rejected. Packets exceeding the prompt byte
budget drop occurrences (recorded); a packet that still does not fit is skipped and reported.

Control packets ("LLM-only" discovery): deterministic sample of paragraphs with no promoted
evidence, selected by SHA-256 of (seed, paragraph_id); supplied whole; no evidence IDs.
"""
from __future__ import annotations

import hashlib
import json

from ..config import canonical_json, sha256_text
from .rubric import build_messages, humanizer_excerpts, load_rubric


def _sample(n: int, k: int) -> list[int]:
    if n <= 0 or k <= 0:
        return []
    if n <= k:
        return list(range(n))
    if k == 1:
        return [n // 2]
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


class PacketBuilder:
    def __init__(self, doc, evidence: list[dict], cfg: dict, run_id: str):
        self.doc, self.evidence, self.cfg, self.run_id = doc, evidence, cfg, run_id
        self.ec = cfg["editorial"]
        self.blocks = doc.block_index()
        self.heading = {s.section_id: (s.heading or s.member_path) for s in doc.sections}
        self.order = [b.paragraph_id for _, b in doc.eligible_blocks()]
        self.pos = {p: i for i, p in enumerate(self.order)}
        # reading-order sentence list: (paragraph_id, sentence)
        self.sents = [(pid, s) for pid in self.order for s in self.blocks[pid].sentences]
        self.spos = {s.sentence_id: i for i, (_, s) in enumerate(self.sents)}
        sec_paras: dict[str, list[str]] = {}
        for pid in self.order:
            sec_paras.setdefault(self.blocks[pid].section_id, []).append(pid)
        self.edge_paras = {ps[0] for ps in sec_paras.values()} | {ps[-1] for ps in sec_paras.values()}

    # ------------------------------------------------------------------ helpers
    def _sentences_of_hit(self, h: dict) -> list[int]:
        b = self.blocks[h["paragraph_id"]]
        idx = [self.spos[s.sentence_id] for s in b.sentences if s.start < h["end"] and h["start"] < s.end]
        return idx or [self.spos[b.sentences[0].sentence_id]] if b.sentences else []

    def _window(self, idx: list[int]) -> set[int]:
        """Matching sentences + adjacent sentences in the same section; whole short paragraphs."""
        before, after = self.ec["excerpt_sentences_before"], self.ec["excerpt_sentences_after"]
        sec = self.blocks[self.sents[idx[0]][0]].section_id
        out = set()
        for i in range(max(0, min(idx) - before), min(len(self.sents), max(idx) + after + 1)):
            if self.blocks[self.sents[i][0]].section_id == sec:
                out.add(i)
        for pid in {self.sents[i][0] for i in idx}:
            b = self.blocks[pid]
            if len(b.text.split()) <= self.ec["full_paragraph_max_words"]:
                out |= {self.spos[s.sentence_id] for s in b.sentences}
        return out

    def _excerpts(self, groups: list[tuple[set[int], list[str], list[dict]]]):
        """groups: (sentence indexes, reasons, matches). Merges overlapping/adjacent groups."""
        groups = sorted(groups, key=lambda g: min(g[0]))
        merged: list[list] = []
        for g in groups:
            if merged and min(g[0]) <= max(merged[-1][0]) + 1 and \
                    self.blocks[self.sents[min(g[0])][0]].section_id == self.blocks[self.sents[max(merged[-1][0])][0]].section_id:
                merged[-1][0] |= g[0]
                merged[-1][1] = sorted(set(merged[-1][1]) | set(g[1]))
                merged[-1][2] += g[2]
            else:
                merged.append([set(g[0]), sorted(set(g[1])), list(g[2])])
        excerpts, menu, spans = [], [], {}
        for n, (idx, reasons, matches) in enumerate(merged, 1):
            sents = []
            for i in sorted(idx):
                pid, s = self.sents[i]
                role = "match" if any(m["paragraph_id"] == pid and s.start < m["end"] and m["start"] < s.end for m in matches) else "context"
                sents.append({"paragraph_id": pid, "start": s.start, "end": s.end, "text": s.text, "role": role})
                menu.append({"paragraph_id": pid, "start": s.start, "end": s.end, "quote": s.text, "kind": "sentence",
                             "quote_label": s.mode})
                spans.setdefault(pid, []).append([s.start, s.end])
            first_pid = sents[0]["paragraph_id"]
            excerpts.append({"excerpt_id": f"X{n}", "section": self.heading[self.blocks[first_pid].section_id],
                             "selection": reasons, "sentences": sents,
                             "paragraph_breaks_before": [x["paragraph_id"] for k, x in enumerate(sents)
                                                         if k and x["paragraph_id"] != sents[k - 1]["paragraph_id"]]})
        for pid in spans:  # merge contiguous spans
            sp = sorted(spans[pid])
            out = [sp[0]]
            for a, b in sp[1:]:
                if a <= out[-1][1] + 1:
                    out[-1][1] = max(out[-1][1], b)
                else:
                    out.append([a, b])
            spans[pid] = out
        return excerpts, menu, spans

    def _finish(self, packet_id: str, kind: str, rules: list[str], ev: list[dict], occ: list[dict], pids: list[str],
                question: str, notes: list[str], groups=None) -> dict:
        if groups is None:  # control / designed packets: supply listed paragraphs whole
            groups = [({self.spos[s.sentence_id] for s in self.blocks[pid].sentences}, ["supplied_paragraph"], [])
                      for pid in pids if self.blocks[pid].sentences]
        excerpts, menu, spans = self._excerpts(groups)
        rub = load_rubric()
        view = {
            "packet_id": packet_id, "kind": kind, "question": question,
            "allowed_rules": rules,
            "rule_exclusions": {r: rub["rules"][r]["exclusions"] for r in rules},
            "evidence": [{"evidence_id": e["evidence_id"], "rule_id": e["rule_id"], "label": e["label"],
                          "metric": e["metric"], "occurrence_total": e["occurrence_total"],
                          "affected_sections": e["affected_sections"], "eligible_sections": e["eligible_sections"],
                          **({"family_members": e["extra"]["members"]} if e.get("extra", {}).get("members") else {}),
                          **({"peak_density": {"section": self.heading.get(e["section_density"]["max_section"]),
                                               "per_1000_words": e["section_density"]["max"],
                                               "manuscript_per_1000_words": e["section_density"]["overall"]}}
                             if e.get("section_density") else {}),
                          "false_positive_notes": e["notes"]} for e in ev],
            "anchor_menu": [dict(o, kind="occurrence") for o in occ] + menu,
            "excerpts": excerpts,
            "coverage_note": " ".join(notes),
        }
        packet = {"schema_version": "1.1", "packet_id": packet_id, "run_id": self.run_id, "kind": kind,
                  "allowed_rules": rules, "evidence_ids": [e["evidence_id"] for e in ev],
                  "humanizer_excerpts": humanizer_excerpts(rules), "model_view": view,
                  "supplied_paragraphs": sorted(spans, key=self.pos.get), "supplied_spans": spans, "notes": notes}
        if self.ec.get("prompt_variant", "standard") != "standard":  # standard packets stay byte-identical to earlier runs
            packet["prompt_variant"] = self.ec["prompt_variant"]
        messages, schema = build_messages(packet, self.ec["max_findings_per_packet"])
        packet["prompt_bytes"] = len(canonical_json(messages).encode("utf-8"))
        packet["packet_sha256"] = sha256_text(canonical_json({k: v for k, v in packet.items() if k != "prompt_bytes"}))
        return packet

    # ------------------------------------------------------------------ representative selection (item 8)
    def representative(self, hits: list[dict], k: int, require: set[str] = frozenset()) -> list[tuple[int, str]]:
        """Pick up to k hit indexes labelled concentrated / possibly_intentional / typical (source order)."""
        rep = self.ec["representative"]
        chosen: dict[int, str] = {}
        for i, h in enumerate(hits):
            if h["paragraph_id"] in require and len(chosen) < k:
                chosen.setdefault(i, "required")
        # concentrated: the tightest run of consecutive occurrences inside one section (sentence distance),
        # limited to the configured sentence window
        sec_idx = {sid: n for n, sid in enumerate(dict.fromkeys(self.blocks[p].section_id for p in self.order))}
        pos = [min(self._sentences_of_hit(h) or [0]) + 10**7 * sec_idx[self.blocks[h["paragraph_id"]].section_id] for h in hits]
        run = min(len(hits), max(2, rep["concentrated"] + 1))
        if rep["concentrated"] and len(hits) >= 2:
            span, a = min((pos[i + run - 1] - pos[i], i) for i in range(len(hits) - run + 1))
            if span < self.cfg["clustering"]["sentence_window"]:
                for i in range(a, a + run):
                    if sum(1 for v in chosen.values() if v == "concentrated") >= rep["concentrated"] or len(chosen) >= k:
                        break
                    chosen.setdefault(i, "concentrated")
        per_para: dict[str, int] = {}
        for h in hits:
            per_para[h["paragraph_id"]] = per_para.get(h["paragraph_id"], 0) + 1
        # possibly intentional, rotating through reasons: dialogue/voice, refrain within a paragraph, chapter edge
        reasons = [
            [i for i, h in enumerate(hits) if any(self.sents[j][1].mode in {"dialogue", "mixed"} for j in self._sentences_of_hit(h))],
            [i for i, h in enumerate(hits) if per_para[h["paragraph_id"]] >= 2],
            [i for i, h in enumerate(hits) if h["paragraph_id"] in self.edge_paras],
        ]
        quota = min(rep["possibly_intentional"], k - len(chosen))
        taken = 0
        while taken < quota and any(i not in chosen for r in reasons for i in r):
            for r in reasons:
                free = [i for i in r if i not in chosen]
                if free and taken < quota:
                    chosen[free[len(free) // 2]] = "possibly_intentional"
                    taken += 1
        rest = [i for i in range(len(hits)) if i not in chosen]
        for j in _sample(len(rest), k - len(chosen)):
            chosen.setdefault(rest[j], "typical")
        return sorted(chosen.items())

    def evidence_packet(self, e: dict, packet_id: str, require_paragraphs: set[str] = frozenset()) -> dict | None:
        hits = sorted(e["_hits"], key=lambda h: (self.pos[h["paragraph_id"]], h["start"]))
        k = self.ec["packet_occurrences"]
        budget = self.ec["prompt_budget_bytes"]
        rub = load_rubric()["rules"][e["rule_id"]]
        q = f"{rub['name']}: {rub['question']}"
        while k >= 1:
            picks = self.representative(hits, k, require_paragraphs)
            occ, groups = [], []
            for i, reason in picks:
                h = hits[i]
                m = {"evidence_id": e["evidence_id"], "paragraph_id": h["paragraph_id"], "start": h["start"], "end": h["end"],
                     "quote": self.blocks[h["paragraph_id"]].text[h["start"]:h["end"]], "selection": reason}
                occ.append(m)
                groups.append((self._window(self._sentences_of_hit(h)), [reason], [m]))
            mix = {r: sum(1 for _, x in picks if x == r) for r in ("concentrated", "possibly_intentional", "typical", "required")}
            notes = [f"{len(picks)} of {e['occurrence_total']} occurrences shown as complete sentences with adjacent context ("
                     + ", ".join(f"{v} {k_.replace('_', ' ')}" for k_, v in mix.items() if v) + "); full list kept locally."]
            p = self._finish(packet_id, "evidence", [e["rule_id"]], [e], occ, [], q, notes, groups)
            if p["prompt_bytes"] <= budget:
                p["occurrences_sent"] = len(picks)
                p["occurrences_total"] = e["occurrence_total"]
                p["selection_mix"] = mix
                return p
            k -= 1
        return None

    def control_packets(self, n: int, start_index: int, exclude_pids: set[str]) -> list[dict]:
        seed = str(self.ec["seed"])
        flagged = set(exclude_pids)
        cands = [p for p in self.order if p not in flagged and len(self.blocks[p].text.split()) >= 20]
        cands.sort(key=lambda p: hashlib.sha256(f"{seed}:{p}".encode()).hexdigest())
        out = []
        rules = load_rubric()["control_packet_rules"]
        for i, pid in enumerate(cands[:n]):
            q = ("Unflagged passage sampled for open review (no analyzer evidence). Report only clear, concrete issues; "
                 "a sound passage needs no change.")
            p = self._finish(f"PK-{start_index + i:03d}", "control", rules, [], [], [pid], q,
                             [f"Control/discovery packet: deterministic sample (seed {seed}) of unflagged paragraphs; "
                              f"{len(cands)} candidates."])
            if p["prompt_bytes"] <= self.ec["prompt_budget_bytes"]:
                out.append(p)
        return out


def plan_packets(doc, evidence: list[dict], cfg: dict, run_id: str, max_packets: int,
                 patterns: list[str] | None = None) -> dict:
    """Default: top-ranked selected candidates + control sample. With `patterns`: exactly the promoted records whose
    pattern_id is listed, in the listed order, and no control packet (a fixed set for comparing models)."""
    ec = cfg["editorial"]
    pb = PacketBuilder(doc, evidence, cfg, run_id)
    if patterns:
        by_pid = {e["pattern_id"]: e for e in evidence if e["promoted"]}
        missing = [x for x in patterns if x not in by_pid]
        if missing:
            raise ValueError(f"--patterns not found among promoted evidence: {', '.join(missing)}")
        selected, n_control = [by_pid[x] for x in patterns], 0
    else:
        selected = sorted((e for e in evidence if e["selected"]), key=lambda e: e["rank"])
        n_control = min(ec["control_packets"], max_packets)
    n_ev = max_packets - n_control
    packets, skipped = [], []
    for e in selected:
        if len(packets) >= n_ev:
            break
        p = pb.evidence_packet(e, f"PK-{len(packets) + 1:03d}")
        if p is None:
            skipped.append({"evidence_id": e["evidence_id"], "reason": "exceeds prompt budget even with 1 occurrence"})
            continue
        packets.append(p)
    flagged = {h["paragraph_id"] for e in evidence if e["promoted"] for h in e["_hits"]}
    packets += pb.control_packets(n_control, len(packets) + 1, flagged)
    sent = {p["evidence_ids"][0] for p in packets if p["evidence_ids"]}
    return {"packets": packets, "skipped": skipped,
            "candidate_pool": sum(1 for e in evidence if e["promoted"]),
            "selected_candidates": len(selected),
            "candidates_not_sent": sum(1 for e in evidence if e["promoted"] and e["evidence_id"] not in sent)}


def retained_packet(p: dict) -> str:
    return json.dumps(p, ensure_ascii=False, sort_keys=True)
