"""Deterministic fake adapter for offline tests. Output is SIMULATED, never real inference,
and never evidence of editorial quality."""
from __future__ import annotations

import json
from typing import Callable

from .ollama import ChatResult

MOCK_DIGEST = "0" * 64


def default_script(packet_view: dict) -> str:
    """One low-severity finding citing the first occurrence anchor; control packets abstain."""
    if packet_view["kind"] == "control" or not packet_view["evidence"]:
        return json.dumps({"schema_version": "1.0", "packet_id": packet_view["packet_id"], "findings": [],
                           "abstentions": [{"rule_id": None, "reason": "[SIMULATED] No clear issue in sampled passage."}]})
    a = next(x for x in packet_view["anchor_menu"] if x["kind"] == "occurrence")
    ev = packet_view["evidence"][0]
    return json.dumps({"schema_version": "1.0", "packet_id": packet_view["packet_id"], "findings": [{
        "rule_id": ev["rule_id"], "evidence_ids": [ev["evidence_id"]],
        "anchors": [{"paragraph_id": a["paragraph_id"], "start": a["start"], "end": a["end"], "quote": a["quote"]}],
        "severity": "low", "assessment": "[SIMULATED] Deterministic mock assessment.",
        "recommendation": "[SIMULATED] Review this occurrence in context.", "example_revision": None,
        "uncertainty": "[SIMULATED] Mock adapter; no editorial judgement."}], "abstentions": []})


class MockAdapter:
    name = "mock"
    simulated = True

    def __init__(self, script: Callable[[dict], str | Exception] | None = None, digests: list[str] | None = None):
        self.script = script or default_script
        self.model = "mock-deterministic"
        self.endpoint = "mock://offline"
        self.pinned_digest = None
        self._digests = list(digests) if digests else None
        self.calls: list[dict] = []

    def preflight(self) -> dict:
        self.pinned_digest = MOCK_DIGEST
        return {"model": self.model, "digest": MOCK_DIGEST, "server_version": "mock", "endpoint": self.endpoint,
                "simulated": True}

    def current_digest(self) -> str:
        if self._digests:
            return self._digests.pop(0) if len(self._digests) > 1 else self._digests[0]
        return MOCK_DIGEST

    def served_context(self):
        return None

    def chat(self, messages, schema) -> ChatResult:
        assert "tools" not in schema
        view = json.loads(messages[1]["content"].split("\n", 1)[1])
        self.calls.append(view)
        out = self.script(view)
        if isinstance(out, Exception):
            raise out
        item = schema.get("properties", {}).get("findings", {}).get("items", {})
        if "action" in item.get("required", []):  # keep-action variant: default every finding to "vary"
            try:
                obj = json.loads(out)
                if isinstance(obj, dict) and isinstance(obj.get("findings"), list):
                    for f in obj["findings"]:
                        if isinstance(f, dict):
                            f.setdefault("action", "vary")
                    out = json.dumps(obj)
            except json.JSONDecodeError:
                pass
        if "verdicts" in schema.get("required", []):  # verdict-first variant: default every group to "revise"
            try:
                obj = json.loads(out)
                if isinstance(obj, dict) and "verdicts" not in obj:
                    obj["verdicts"] = [{"evidence_id": e["evidence_id"], "verdict": "revise", "reason": "SIMULATED"}
                                       for e in view.get("evidence", [])]
                    out = json.dumps(obj)
            except json.JSONDecodeError:
                pass
        return ChatResult(raw=out, prompt_tokens=None, eval_tokens=None, duration_s=0.0, done_reason="stop",
                          thinking_chars=0, simulated=True)
