"""Bounded, sequential, checkpointed editorial run over planned packets.

Limits: max packets, max calls (including retries), per-request timeout (adapter), run wall
cap, 1 retry on transient transport error or invalid envelope only (same packet, bounded
backoff). The model digest is re-checked before each packet; a change aborts as PARTIAL.
A failed model response is never treated as "no problems".
"""
from __future__ import annotations

import json
import time
from collections import Counter

from .ollama import ModelError, PolicyError, TransportError
from .rubric import build_messages
from .validate import EnvelopeError, merge, validate_response


class RunState:
    def __init__(self, plan: dict, adapter, model_info: dict):
        self.plan = plan
        self.delivered: list[dict] = []
        self.rejected: list[dict] = []
        self.abstentions: list[dict] = []
        self.verdicts: list[dict] = []
        self.kept: list[dict] = []
        self.attempts: list[dict] = []
        self.packet_status: dict[str, str] = {p["packet_id"]: "pending" for p in plan["packets"]}
        self.duplicates = 0
        self.malformed_abstentions = 0
        self.calls = 0
        self.stop_reason: str | None = None
        self.adapter = adapter
        self.model_info = model_info

    def summary(self) -> dict:
        evaluated = sum(1 for s in self.packet_status.values() if s == "evaluated")
        failed = sum(1 for s in self.packet_status.values() if s.startswith("failed"))
        return {
            "schema_version": "1.0", "model": self.model_info.get("model"), "model_digest": self.model_info.get("digest"),
            "adapter": self.adapter.name,
            "inference": "SIMULATED (deterministic mock; not real inference)" if self.adapter.simulated else "live local Ollama",
            "packets_planned": len(self.plan["packets"]), "packets_evaluated": evaluated, "packets_failed": failed,
            "packet_status": self.packet_status, "packets_skipped_budget": self.plan["skipped"],
            "candidate_pool": self.plan["candidate_pool"], "candidates_not_sent": self.plan["candidates_not_sent"],
            "calls": self.calls, "delivered": self.delivered, "rejected_count": len(self.rejected),
            "rejected_reasons": dict(sorted(Counter(r["reason"] for r in self.rejected).items())),
            "anchors_repaired": sum(1 for f in self.delivered for a in f["anchors"] if a.get("repaired_from")),
            "duplicates_merged": self.duplicates, "abstentions": len(self.abstentions),
            "abstention_notes": self.abstentions, "malformed_abstentions": self.malformed_abstentions,
            "kept": self.kept, "kept_count": len(self.kept),
            "verdicts": self.verdicts, "verdict_counts": dict(sorted(Counter(x["verdict"] for x in self.verdicts).items())),
            "stop_reason": self.stop_reason,
        }


def run_packets(plan: dict, adapter, model_info: dict, doc_blocks: dict, run_id: str, cfg: dict, checkpoint) -> RunState:
    ec = cfg["editorial"]
    st = RunState(plan, adapter, model_info)
    t_start = time.monotonic()
    try:
        for p in plan["packets"]:
            if time.monotonic() - t_start > ec["run_timeout_s"]:
                st.stop_reason = "run wall-time cap reached"
                break
            if st.calls >= ec["max_calls"]:
                st.stop_reason = "call budget exhausted"
                break
            try:
                if adapter.current_digest() != model_info["digest"]:
                    st.packet_status[p["packet_id"]] = "failed: model digest changed"
                    st.stop_reason = "model digest changed during run; aborted"
                    break
            except (TransportError, ModelError, PolicyError) as exc:
                st.packet_status[p["packet_id"]] = f"failed: digest check ({type(exc).__name__})"
                st.stop_reason = "model digest check failed; aborted"
                break
            messages, schema = build_messages(p, ec["max_findings_per_packet"])
            attempt = 0
            while True:
                attempt += 1
                if st.calls >= ec["max_calls"]:
                    st.packet_status[p["packet_id"]] = "failed: call budget exhausted"
                    st.stop_reason = "call budget exhausted"
                    break
                st.calls += 1
                rec = {"packet_id": p["packet_id"], "attempt": attempt, "started": time.time()}
                try:
                    res = adapter.chat(messages, schema)
                    rec.update({"duration_s": res.duration_s, "prompt_tokens": res.prompt_tokens, "eval_tokens": res.eval_tokens,
                                "done_reason": res.done_reason, "thinking_chars": res.thinking_chars, "raw": res.raw,
                                "thinking": getattr(res, "thinking", None)})
                    v = validate_response(res.raw, p, doc_blocks, run_id, ec["max_findings_per_packet"], ec["max_response_bytes"])
                except (TransportError, EnvelopeError) as exc:
                    rec.update({"outcome": "retryable_error", "detail": f"{type(exc).__name__}: {exc}"})
                    st.attempts.append(rec)
                    if attempt <= ec["retries"]:
                        time.sleep(ec["retry_backoff_s"] * attempt)
                        continue
                    st.packet_status[p["packet_id"]] = f"failed: {type(exc).__name__}"
                    break
                except (ModelError, PolicyError) as exc:
                    rec.update({"outcome": "fatal_error", "detail": f"{type(exc).__name__}: {exc}"})
                    st.attempts.append(rec)
                    st.packet_status[p["packet_id"]] = f"failed: {type(exc).__name__}"
                    st.stop_reason = f"non-retryable model/policy error: {exc}"
                    break
                rec.update({"outcome": "valid_envelope", "accepted": len(v.accepted), "kept": len(v.kept), "rejected": len(v.rejected)})
                st.attempts.append(rec)
                st.rejected += v.rejected
                st.abstentions += v.abstentions
                st.verdicts += v.verdicts
                st.kept += v.kept
                st.malformed_abstentions += v.malformed_abstentions
                st.duplicates += merge(st.delivered, v.accepted)
                st.packet_status[p["packet_id"]] = "evaluated"
                break
            checkpoint(st)
            if st.stop_reason:
                break
    except KeyboardInterrupt:
        st.stop_reason = "cancelled by user"
    for pid, s in st.packet_status.items():
        if s == "pending":
            st.packet_status[pid] = "not evaluated"
    checkpoint(st)
    return st


def attempts_jsonable(st: RunState) -> list[dict]:
    return [json.loads(json.dumps(a, default=str)) for a in st.attempts]
