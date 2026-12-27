"""Evidence packets: bounded, source-backed questions for the editorial model.

A packet contains original canonical text (not just scores): the selected occurrences, their
paragraphs plus `context_paragraphs` neighbours within the same section, an "anchor menu"
(exact paragraph_id/start/end/quote for every occurrence and every sentence of the supplied
passages, so the model can cite without counting characters), the rubric entry and mapped
Humanizer excerpts. Packets exceeding the prompt byte budget are reduced by dropping
occurrences (recorded); a packet that still does not fit is skipped and reported, never
silently truncated.

Control packets ("LLM-only" discovery): deterministic sample of paragraphs with no promoted
evidence, selected by SHA-256 of (seed, paragraph_id); they carry no evidence IDs.
"""
from __future__ import annotations

import hashlib
import json

from ..config import canonical_json, sha256_text
from .rubric import build_messages, humanizer_excerpts, load_rubric


def _sample(n: int, k: int) -> list[int]:
    if n <= k:
        return list(range(n))
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


class PacketBuilder:
    def __init__(self, doc, evidence: list[dict], cfg: dict, run_id: str):
        self.doc, self.evidence, self.cfg, self.run_id = doc, evidence, cfg, run_id
        self.ec = cfg["editorial"]
        self.blocks = doc.block_index()
        self.heading = {s.section_id: (s.heading or s.member_path) for s in doc.sections}
        self.order = [b.paragraph_id for _, b in doc.eligible_blocks()]
        self.pos = {p: i for i, p in enumerate(self.order)}

    def _context(self, pids: list[str]) -> list[str]:
        k = self.ec["context_paragraphs"]
        want = set()
        for pid in pids:
            i = self.pos[pid]
            sec = self.blocks[pid].section_id
            for j in range(max(0, i - k), min(len(self.order), i + k + 1)):
                if self.blocks[self.order[j]].section_id == sec:
                    want.add(self.order[j])
        return sorted(want, key=lambda p: self.pos[p])

    def _passages(self, pids):
        out, menu = [], []
        for pid in pids:
            b = self.blocks[pid]
            out.append({"paragraph_id": pid, "section": self.heading[b.section_id], "text": b.text})
            for s in b.sentences:
                menu.append({"paragraph_id": pid, "start": s.start, "end": s.end, "quote": s.text, "kind": "sentence",
                             "quote_label": s.mode})
        return out, menu

    def _finish(self, packet_id: str, kind: str, rules: list[str], ev: list[dict], occ: list[dict], pids: list[str],
                question: str, notes: list[str]) -> dict:
        passages, menu = self._passages(self._context(pids) if kind == "evidence" else pids)
        rub = load_rubric()
        view = {
            "packet_id": packet_id, "kind": kind, "question": question,
            "allowed_rules": rules,
            "rule_exclusions": {r: rub["rules"][r]["exclusions"] for r in rules},
            "evidence": [{"evidence_id": e["evidence_id"], "rule_id": e["rule_id"], "label": e["label"],
                          "metric": e["metric"], "occurrence_total": e["occurrence_total"],
                          "affected_sections": e["affected_sections"], "eligible_sections": e["eligible_sections"],
                          "false_positive_notes": e["notes"]} for e in ev],
            "anchor_menu": [dict(o, kind="occurrence") for o in occ] + menu,
            "passages": passages,
            "coverage_note": " ".join(notes),
        }
        packet = {"schema_version": "1.0", "packet_id": packet_id, "run_id": self.run_id, "kind": kind,
                  "allowed_rules": rules, "evidence_ids": [e["evidence_id"] for e in ev],
                  "humanizer_excerpts": humanizer_excerpts(rules), "model_view": view,
                  "supplied_paragraphs": [p["paragraph_id"] for p in passages], "notes": notes}
        messages, schema = build_messages(packet, self.ec["max_findings_per_packet"])
        packet["prompt_bytes"] = len(canonical_json(messages).encode("utf-8"))
        packet["packet_sha256"] = sha256_text(canonical_json({k: v for k, v in packet.items() if k != "prompt_bytes"}))
        return packet

    def evidence_packet(self, e: dict, packet_id: str) -> dict | None:
        hits = sorted(e["_hits"], key=lambda h: (self.pos[h["paragraph_id"]], h["start"]))
        k = self.ec["packet_occurrences"]
        budget = self.ec["prompt_budget_bytes"]
        while k >= 1:
            idx = _sample(len(hits), k)
            chosen = [hits[i] for i in idx]
            occ = [{"evidence_id": e["evidence_id"], "paragraph_id": h["paragraph_id"], "start": h["start"], "end": h["end"],
                    "quote": self.blocks[h["paragraph_id"]].text[h["start"]:h["end"]]} for h in chosen]
            notes = [f"{len(chosen)} of {e['occurrence_total']} occurrences shown (evenly spaced by source order);"
                     f" full list kept locally."] if len(chosen) < len(hits) else ["All occurrences shown."]
            rub = load_rubric()["rules"][e["rule_id"]]
            q = f"{rub['name']}: {rub['question']}"
            p = self._finish(packet_id, "evidence", [e["rule_id"]], [e], occ, sorted({h["paragraph_id"] for h in chosen}, key=self.pos.get), q, notes)
            if p["prompt_bytes"] <= budget:
                p["occurrences_sent"] = len(chosen)
                p["occurrences_total"] = e["occurrence_total"]
                return p
            k = k - 1 if k > 1 else 0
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


def plan_packets(doc, evidence: list[dict], cfg: dict, run_id: str, max_packets: int) -> dict:
    ec = cfg["editorial"]
    pb = PacketBuilder(doc, evidence, cfg, run_id)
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
