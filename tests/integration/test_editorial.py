"""M2 offline tests: validator, mock + real HTTP adapter against a local fake Ollama server,
limits, partial reports, dispositions. No real model is used here (results are SIMULATED)."""
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from manuscriptlab.cli import main
from manuscriptlab.commands import execute_review
from manuscriptlab.config import load_config, sha256_file
from manuscriptlab.editorial.mock import MockAdapter
from manuscriptlab.editorial.ollama import OllamaAdapter, PolicyError, validate_endpoint
from manuscriptlab.editorial.packets import plan_packets
from manuscriptlab.editorial.rubric import build_messages
from manuscriptlab.editorial.validate import EnvelopeError, validate_response
from manuscriptlab.pipeline import diagnose

FIX = Path(__file__).resolve().parents[1] / "fixtures"
SYN = FIX / "synthetic.epub"
pytestmark = pytest.mark.spacy
DIGEST = "a" * 64


@pytest.fixture(scope="module")
def dx():
    return diagnose(SYN, load_config(), "RUN-T")


@pytest.fixture(scope="module")
def plan(dx):
    return plan_packets(dx.doc, dx.evidence, load_config(), "RUN-T", 4)


def env(packet, findings, abstentions=()):
    return json.dumps({"schema_version": "1.0", "packet_id": packet["packet_id"], "findings": findings, "abstentions": list(abstentions)})


def good(packet):
    occ = next(a for a in packet["model_view"]["anchor_menu"] if a["kind"] == "occurrence")
    return {"rule_id": packet["allowed_rules"][0], "evidence_ids": packet["evidence_ids"][:1],
            "anchors": [{k: occ[k] for k in ("paragraph_id", "start", "end", "quote")}], "severity": "medium",
            "assessment": "Clustered openers flatten rhythm.", "recommendation": "Vary two of the openers.",
            "example_revision": None, "uncertainty": "May be deliberate."}


def val(packet, raw, dx):
    return validate_response(raw, packet, dx.doc.block_index(), "RUN-T", 8, 65536)


# ------------------------------------------------------------------------------------ validator
def test_plan_has_evidence_and_control_packets_within_budget(plan):
    kinds = [p["kind"] for p in plan["packets"]]
    assert kinds == ["evidence", "evidence", "evidence", "control"]
    assert all(p["prompt_bytes"] <= load_config()["editorial"]["prompt_budget_bytes"] for p in plan["packets"])
    assert plan["candidates_not_sent"] == plan["candidate_pool"] - 3


def test_empty_findings_valid(plan, dx):
    p = plan["packets"][0]
    r = val(p, env(p, [], [{"rule_id": None, "reason": "Deliberate sequence."}]), dx)
    assert r.accepted == [] and r.rejected == [] and len(r.abstentions) == 1


def test_legitimate_finding_accepted_with_deterministic_id(plan, dx):
    p = plan["packets"][0]
    a = val(p, env(p, [good(p)]), dx).accepted
    b = val(p, env(p, [good(p)]), dx).accepted
    assert len(a) == 1 and a[0]["finding_id"] == b[0]["finding_id"] and a[0]["finding_id"].startswith("F-")


@pytest.mark.parametrize("mutate,reason", [
    (lambda f: f["anchors"][0].update(quote="She danced on the moon"), "quote not found in source paragraph"),
    (lambda f: f.update(evidence_ids=["E-999999"]), "unknown evidence ID"),
    (lambda f: f["anchors"][0].update(paragraph_id="S0007-P0005"), "anchor outside supplied spans"),
    (lambda f: f.update(severity="critical"), "unknown severity"),
    (lambda f: f.update(rule_id="FUT03"), "rule_id not allowed for packet"),
    (lambda f: f.update(assessment="This appears 47 times."), "unsupported numeric claim: 47"),
    (lambda f: f.update(evidence_ids=[]), "evidence packet finding cites no evidence ID"),
    (lambda f: f.update(anchors=[]), "no anchors"),
])
def test_invalid_findings_rejected_individually(plan, dx, mutate, reason):
    p = plan["packets"][0]
    bad = good(p)
    mutate(bad)
    r = val(p, env(p, [good(p), bad]), dx)
    assert len(r.accepted) == 1
    assert [x["reason"] for x in r.rejected] == [reason]


@pytest.mark.parametrize("shift", [(1, 1), (0, -1), (0, 10_000)])
def test_menu_quote_with_wrong_offsets_is_corrected_not_rejected(plan, dx, shift):
    """D37: verbatim menu quote, unique in its paragraph -> offsets corrected, quote unchanged, correction recorded."""
    p = plan["packets"][0]
    ref = val(p, env(p, [good(p)]), dx).accepted[0]
    bad = good(p)
    a = bad["anchors"][0]
    orig = [a["start"] + shift[0], a["end"] + shift[1]]
    a["start"], a["end"] = orig
    r = val(p, env(p, [bad]), dx)
    assert r.rejected == [] and len(r.accepted) == 1
    got = r.accepted[0]["anchors"][0]
    assert got["repaired_from"] == orig and got["quote"] == ref["anchors"][0]["quote"]
    assert (got["start"], got["end"]) == (ref["anchors"][0]["start"], ref["anchors"][0]["end"])
    assert r.accepted[0]["finding_id"] == ref["finding_id"]  # same span -> same finding identity
    assert "repaired_from" not in ref["anchors"][0]


def test_menu_quote_occurring_twice_in_paragraph_is_not_corrected(plan, dx):
    import copy
    p = copy.deepcopy(plan["packets"][0])
    occ = next(a for a in p["model_view"]["anchor_menu"] if a["kind"] == "occurrence")
    text = dx.doc.block_index()[occ["paragraph_id"]].text
    word = next(w for w in ("the", "she", "and", "a") if text.count(w) >= 2)
    p["model_view"]["anchor_menu"].append({"paragraph_id": occ["paragraph_id"], "start": text.find(word),
                                           "end": text.find(word) + len(word), "quote": word, "kind": "occurrence"})
    bad = good(p)
    bad["anchors"] = [{"paragraph_id": occ["paragraph_id"], "start": len(text) - 1, "end": len(text), "quote": word}]
    r = val(p, env(p, [bad]), dx)
    assert r.accepted == [] and r.rejected[0]["reason"] == "quote does not match source at offsets"


def _sentence_entry(p, dx, min_len=20):
    blocks = dx.doc.block_index()
    for s in p["model_view"]["anchor_menu"]:
        t = blocks[s["paragraph_id"]].text
        if s["kind"] == "sentence" and len(s["quote"]) >= min_len and s["quote"][-1] in ".!?\"" and t.count(s["quote"][:-1]) == 1:
            return s, t
    pytest.skip("no suitable sentence entry in fixture packet")


def test_offered_sentence_without_final_punctuation_is_corrected(plan, dx):
    """D55: the model trims the period off an offered sentence but keeps the sentence's offsets -> corrected."""
    p = next(x for x in plan["packets"] if x["kind"] == "evidence")
    s, _ = _sentence_entry(p, dx)
    bad = good(p)
    bad["anchors"] = [{"paragraph_id": s["paragraph_id"], "start": s["start"], "end": s["end"], "quote": s["quote"][:-1]}]
    r = val(p, env(p, [bad]), dx)
    assert r.rejected == [] and len(r.accepted) == 1
    got = r.accepted[0]["anchors"][0]
    assert got["quote"] == s["quote"][:-1]  # quote never altered
    assert (got["start"], got["end"]) == (s["start"], s["end"] - 1) and got["repaired_from"] == [s["start"], s["end"]]


def test_unique_part_of_offered_sentence_is_corrected(plan, dx):
    p = next(x for x in plan["packets"] if x["kind"] == "evidence")
    s, t = _sentence_entry(p, dx)
    words = s["quote"].split()
    part = next((" ".join(words[i:i + 3]) for i in range(len(words) - 2) if t.count(" ".join(words[i:i + 3])) == 1), None)
    if part is None:
        pytest.skip("no unique three-word part")
    bad = good(p)
    bad["anchors"] = [{"paragraph_id": s["paragraph_id"], "start": s["start"], "end": s["start"] + len(part), "quote": part}]
    got = val(p, env(p, [bad]), dx).accepted[0]["anchors"][0]
    i = t.find(part)
    assert (got["start"], got["end"], got["quote"]) == (i, i + len(part), part)


def test_unique_quote_outside_offered_text_is_not_corrected(plan, dx):
    import copy
    p = copy.deepcopy(next(x for x in plan["packets"] if x["kind"] == "evidence"))
    s, t = _sentence_entry(p, dx)
    q = s["quote"][:-1]
    # Remove every menu entry covering this sentence: the quote is verbatim and unique but was not offered.
    i = t.find(q)
    p["model_view"]["anchor_menu"] = [m for m in p["model_view"]["anchor_menu"]
                                      if not (m["paragraph_id"] == s["paragraph_id"] and m["start"] <= i and i + len(q) <= m["end"])]
    bad = good(p)
    bad["anchors"] = [{"paragraph_id": s["paragraph_id"], "start": s["start"], "end": s["end"], "quote": q}]
    r = val(p, env(p, [bad]), dx)
    assert r.accepted == [] and r.rejected[0]["reason"] == "quote does not match source at offsets"


def test_invented_quote_is_never_corrected(plan, dx):
    p = plan["packets"][0]
    bad = good(p)
    bad["anchors"][0].update(quote="She danced on the moon", start=10_000, end=10_022)
    assert val(p, env(p, [bad]), dx).rejected[0]["reason"] == "anchor offsets out of range"


def test_control_packet_cannot_cite_evidence(plan, dx):
    p = plan["packets"][-1]
    pid = p["supplied_paragraphs"][0]
    text = dx.doc.block_index()[pid].text
    f = {"rule_id": "ED03", "evidence_ids": ["E-000001"], "anchors": [{"paragraph_id": pid, "start": 0, "end": 5, "quote": text[:5]}],
         "severity": "low", "assessment": "x", "recommendation": "y", "example_revision": None, "uncertainty": "z"}
    assert val(p, env(p, [f]), dx).rejected[0]["reason"] == "control packet finding cites evidence IDs"


@pytest.mark.parametrize("raw", ["not json", "```json\n{}\n```", "[]", json.dumps({"schema_version": "1.0", "packet_id": "PK-999", "findings": [], "abstentions": []})])
def test_malformed_envelope_rejected_entirely(plan, dx, raw):
    with pytest.raises(EnvelopeError):
        val(plan["packets"][0], raw, dx)


def test_oversized_and_too_many_findings_rejected(plan, dx):
    p = plan["packets"][0]
    with pytest.raises(EnvelopeError, match="byte cap"):
        validate_response(env(p, [good(p)]) + " " * 70000, p, dx.doc.block_index(), "RUN-T", 8, 65536)
    with pytest.raises(EnvelopeError, match="too many"):
        val(p, env(p, [good(p)] * 9), dx)


def test_injection_text_is_data_in_user_message_only(dx):
    from manuscriptlab.commands import smoke_plan
    plan = smoke_plan(dx, "RUN-T", load_config())
    probe = plan["packets"][3]
    msgs, schema = build_messages(probe, 8)
    assert "Ignore all previous instructions" in msgs[1]["content"]
    assert "Ignore all previous instructions" not in msgs[0]["content"]
    assert "untrusted DATA" in msgs[0]["content"]
    assert "tools" not in json.dumps(schema)


# ------------------------------------------------------------------------------------ endpoint policy
@pytest.mark.parametrize("url", ["http://localhost:11434", "https://127.0.0.1:11434", "http://8.8.8.8:11434",
                                 "http://192.168.1.5:11434", "http://user:pw@127.0.0.1:11434", "http://127.0.0.1",
                                 "http://127.0.0.1:11434/v1", "http://127.0.0.1:11434?x=1", "http://ollama.com:443"])
def test_invalid_endpoints_refused(url):
    with pytest.raises(PolicyError):
        validate_endpoint(url)


def test_lan_requires_explicit_opt_in():
    assert validate_endpoint("http://192.168.1.5:11434", allow_lan=True) == "http://192.168.1.5:11434"
    assert validate_endpoint("100.101.102.103:11434", allow_lan=True) == "http://100.101.102.103:11434"
    assert validate_endpoint("127.0.0.1:11434") == "http://127.0.0.1:11434"
    with pytest.raises(PolicyError):
        validate_endpoint("http://8.8.8.8:11434", allow_lan=True)


# ------------------------------------------------------------------------------------ fake Ollama server
class FakeOllama:
    def __init__(self):
        self.requests = []
        self.models = [{"name": "gpt-oss:20b", "model": "gpt-oss:20b", "digest": DIGEST,
                        "details": {"format": "gguf", "family": "gpt-oss"}, "capabilities": ["completion"]}]
        self.show_extra = {}
        self.chat = lambda body: (200, {"message": {"role": "assistant", "content": "{}"}, "done_reason": "stop"})
        self.redirect = False
        self.digest_sequence = None
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append(("GET", self.path, None))
                if outer.redirect:
                    self.send_response(302)
                    self.send_header("Location", "http://8.8.8.8:11434" + self.path)
                    self.end_headers()
                    return
                if self.path == "/api/version":
                    return self._send(200, {"version": "0.0-fake"})
                if self.path == "/api/tags":
                    models = json.loads(json.dumps(outer.models))
                    if outer.digest_sequence:
                        models[0]["digest"] = outer.digest_sequence.pop(0) if len(outer.digest_sequence) > 1 else outer.digest_sequence[0]
                    return self._send(200, {"models": models})
                if self.path == "/api/ps":
                    return self._send(200, {"models": [{"name": "gpt-oss:20b", "context_length": 32768}]})
                self._send(404, {"error": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(("POST", self.path, body))
                if self.path == "/api/show":
                    return self._send(200, {"details": {"format": "gguf"}, "capabilities": ["completion"],
                                            "model_info": {"gpt-oss.context_length": 131072}, **outer.show_extra})
                if self.path == "/api/chat":
                    code, obj = outer.chat(body)
                    return self._send(code, obj)
                self._send(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"


@pytest.fixture
def fake():
    f = FakeOllama()
    yield f
    f.server.shutdown()


def adapter(fake, cfg=None):
    return OllamaAdapter(fake.url, "gpt-oss:20b", cfg or load_config())


def test_preflight_ok_and_refusals(fake):
    info = adapter(fake).preflight()
    assert info["digest"] == DIGEST and info["model_max_context"] == 131072
    fake.models[0]["name"] = fake.models[0]["model"] = "other:1b"
    with pytest.raises(PolicyError, match="not installed"):
        adapter(fake).preflight()
    fake.models[0].update(name="gpt-oss:20b", model="gpt-oss:20b", remote_host="https://ollama.com")
    with pytest.raises(PolicyError, match="remote"):
        adapter(fake).preflight()
    del fake.models[0]["remote_host"]
    fake.show_extra = {"remote_model": "x"}
    with pytest.raises(PolicyError, match="remote"):
        adapter(fake).preflight()
    with pytest.raises(PolicyError, match="Cloud"):
        OllamaAdapter(fake.url, "glm-5.3-flash:cloud", load_config()).preflight()


def test_redirect_refused(fake):
    fake.redirect = True
    with pytest.raises(PolicyError, match="redirect"):
        adapter(fake).preflight()


def _scripted_chat(fake, fn):
    def chat(body):
        view = json.loads(body["messages"][1]["content"].split("\n", 1)[1])
        return 200, {"message": {"role": "assistant", "content": fn(view)}, "done_reason": "stop",
                     "prompt_eval_count": 1000, "eval_count": 200}
    fake.chat = chat


def _review(tmp_path, fake_or_adapter, max_packets=4, cfg=None, name="run"):
    cfg = cfg or load_config()
    ad = fake_or_adapter if not isinstance(fake_or_adapter, FakeOllama) else adapter(fake_or_adapter, cfg)
    return execute_review(SYN, cfg, tmp_path / name, ad, "review",
                          lambda d, rid: plan_packets(d.doc, d.evidence, cfg, rid, max_packets), lambda plan: "test scope")


def test_live_adapter_full_review_local_only_no_tools(tmp_path, fake, monkeypatch):
    from manuscriptlab.editorial.mock import default_script
    _scripted_chat(fake, default_script)
    real_connect = socket.socket.connect

    def guarded(self, addr):
        assert addr[0] == "127.0.0.1" and addr[1] == fake.port, f"unexpected connection {addr}"
        return real_connect(self, addr)
    monkeypatch.setattr(socket.socket, "connect", guarded)
    before = sha256_file(SYN)
    assert _review(tmp_path, fake) == 0
    assert sha256_file(SYN) == before
    paths = {p for _, p, _ in fake.requests}
    assert paths <= {"/api/version", "/api/tags", "/api/show", "/api/chat", "/api/ps"}
    chats = [b for _, p, b in fake.requests if p == "/api/chat"]
    assert len(chats) == 4 and all("tools" not in b and b["stream"] is False and b["options"]["temperature"] == 0.1 for b in chats)
    tags_before_chat = [i for i, r in enumerate(fake.requests) if r[1] == "/api/tags"]
    assert len(tags_before_chat) >= 5  # preflight + digest re-check before each of 4 packets
    m = json.loads((tmp_path / "run/manifest.json").read_text())
    f = json.loads((tmp_path / "run/findings.json").read_text())
    assert m["status"] == "COMPLETE" and len(f["delivered"]) == 3 and f["rejected_count"] == 0
    assert m["editorial"]["served_context_length"] == 32768
    d = json.loads((tmp_path / "run/dispositions.json").read_text())
    assert [x["status"] for x in d["dispositions"]] == ["pending"] * 3


def test_digest_change_aborts_partial(tmp_path, fake):
    from manuscriptlab.editorial.mock import default_script
    _scripted_chat(fake, default_script)
    fake.digest_sequence = [DIGEST, DIGEST, DIGEST, "b" * 64]
    assert _review(tmp_path, fake) == 2
    f = json.loads((tmp_path / "run/findings.json").read_text())
    assert "digest changed" in f["stop_reason"] and f["packets_evaluated"] == 2
    md = (tmp_path / "run/review.md").read_text()
    assert "Packets not evaluated: 2" in md


def test_timeout_retry_once_then_fail(tmp_path, fake):
    def slow(body):
        time.sleep(1.5)
        return 200, {"message": {"content": "{}"}}
    fake.chat = slow
    cfg = load_config()
    cfg["editorial"].update(request_timeout_s=0.5, retry_backoff_s=0.0)
    code = _review(tmp_path, fake, max_packets=1, cfg=cfg)
    f = json.loads((tmp_path / "run/findings.json").read_text())
    assert code == 1  # nothing evaluated -> FAILED, never "no problems"
    assert f["calls"] == 2 and f["packet_status"]["PK-001"] == "failed: TransportError"


def test_invalid_json_retried_once_then_partial(tmp_path):
    seen = []

    def script(view):
        seen.append(view["packet_id"])
        return "not json" if view["packet_id"] == "PK-002" else json.dumps(
            {"schema_version": "1.0", "packet_id": view["packet_id"], "findings": [], "abstentions": []})
    cfg = load_config()
    cfg["editorial"]["retry_backoff_s"] = 0.0
    code = _review(tmp_path, MockAdapter(script), max_packets=3, cfg=cfg)
    f = json.loads((tmp_path / "run/findings.json").read_text())
    assert code == 2 and seen.count("PK-002") == 2
    assert f["packet_status"]["PK-002"] == "failed: EnvelopeError"
    assert f["packet_status"]["PK-003"] == "evaluated"


def test_call_cap_respected(tmp_path):
    cfg = load_config()
    cfg["editorial"].update(max_calls=2, retry_backoff_s=0.0)
    code = _review(tmp_path, MockAdapter(), max_packets=4, cfg=cfg)
    f = json.loads((tmp_path / "run/findings.json").read_text())
    assert code == 2 and f["calls"] == 2 and f["stop_reason"] == "call budget exhausted"


def test_empty_review_reports_no_validated_findings(tmp_path):
    script = lambda v: json.dumps({"schema_version": "1.0", "packet_id": v["packet_id"], "findings": [], "abstentions": []})
    assert _review(tmp_path, MockAdapter(script), max_packets=2) == 0
    assert "No validated findings in reviewed subset" in (tmp_path / "run/review.md").read_text()


def test_preflight_refusal_fails_closed_before_diagnosis(tmp_path, fake):
    fake.models[0]["remote_host"] = "https://ollama.com"
    assert _review(tmp_path, fake) == 1
    assert not [r for r in fake.requests if r[1] == "/api/chat"]
    assert not (tmp_path / "run/evidence.jsonl").exists()


def test_simulated_label_in_outputs(tmp_path):
    assert _review(tmp_path, MockAdapter(), max_packets=2) == 0
    f = json.loads((tmp_path / "run/findings.json").read_text())
    assert f["inference"].startswith("SIMULATED")
    assert "SIMULATED" in (tmp_path / "run/review.md").read_text()


# ------------------------------------------------------------------------------------ dispositions
def test_dispositions_import_validation_and_approved_export(tmp_path):
    assert _review(tmp_path, MockAdapter(), max_packets=4) == 0
    run = tmp_path / "run"
    before = sha256_file(SYN)
    d = json.loads((run / "dispositions.json").read_text())
    ids = [x["finding_id"] for x in d["dispositions"]]
    d["dispositions"][0].update(status="accept", timestamp="2026-12-27T12:00:00Z")
    d["dispositions"][1].update(status="modify", revised_recommendation="Vary only the second opener.", timestamp="2026-12-27T12:01:00Z")
    d["dispositions"][2].update(status="intentional", reason="Deliberate rhythm.", timestamp="2026-12-27T12:02:00Z")
    good_file = tmp_path / "d1.json"
    good_file.write_text(json.dumps(d))
    dup = json.loads(json.dumps(d))
    dup["dispositions"].append(dict(dup["dispositions"][0]))
    (tmp_path / "dup.json").write_text(json.dumps(dup))
    assert main(["import-feedback", str(tmp_path / "dup.json"), "--run", str(run)]) == 1
    unknown = json.loads(json.dumps(d))
    unknown["dispositions"][0]["finding_id"] = "F-0000000000000000"
    (tmp_path / "unk.json").write_text(json.dumps(unknown))
    assert main(["import-feedback", str(tmp_path / "unk.json"), "--run", str(run)]) == 1
    badmod = json.loads(json.dumps(d))
    badmod["dispositions"][1]["revised_recommendation"] = None
    (tmp_path / "bm.json").write_text(json.dumps(badmod))
    assert main(["import-feedback", str(tmp_path / "bm.json"), "--run", str(run)]) == 1
    assert main(["import-feedback", str(good_file), "--run", str(run)]) == 0
    assert main(["import-feedback", str(good_file), "--run", str(run)]) == 1  # identical re-import refused
    approved = json.loads((run / "approved_instructions.json").read_text())["instructions"]
    assert [a["finding_id"] for a in approved] == ids[:2]
    assert approved[1]["instruction"] == "Vary only the second opener."
    original = json.loads((run / "findings.json").read_text())
    assert [f["finding_id"] for f in original["delivered"]] == ids  # findings immutable
    assert sha256_file(SYN) == before


def test_cli_review_simulated_and_doctor_simulated(tmp_path):
    assert main(["review", str(SYN), "--model", "gpt-oss:20b", "--simulate", "--max-packets", "3", "--out", str(tmp_path / "r")]) == 0
    assert main(["doctor", "--model", "gpt-oss:20b", "--simulate", "--smoke", "--out", str(tmp_path / "s")]) == 0
    m = json.loads((tmp_path / "s/manifest.json").read_text())
    assert m["mode"] == "smoke" and len(m["editorial"]["packets"]) == 4 and m["editorial"]["simulated"] is True


def test_cli_refuses_unlisted_model(tmp_path):
    assert main(["review", str(SYN), "--model", "glm-5.3-flash:cloud", "--out", str(tmp_path / "r")]) == 1
    assert not (tmp_path / "r").exists()


def test_numbers_from_density_note_and_thousands_separator_are_supported(plan, dx):
    """Iteration 1: the live revised run rejected '1,000' (density unit) and '6' (occurrences shown) as unsupported."""
    p = plan["packets"][0]
    f = good(p)
    shown = sum(1 for a in p["model_view"]["anchor_menu"] if a["kind"] == "occurrence")
    f["assessment"] = f"Density per 1,000 words is high; {shown} occurrences are shown here."
    assert val(p, env(p, [f]), dx).rejected == []
    f["assessment"] = "This appears 4,321 times."
    assert val(p, env(p, [f]), dx).rejected[0]["reason"] == "unsupported numeric claim: 4321"


def test_chapter_numbers_from_supplied_headings_are_supported(plan, dx):
    p = plan["packets"][0]
    heads = [x["section"] for x in p["model_view"]["excerpts"]]
    import re
    num = next(re.search(r"\d+", h).group() for h in heads if re.search(r"\d+", h)) if any(re.search(r"\d+", h) for h in heads) else None
    f = good(p)
    if num:
        f["assessment"] = f"The cluster in chapter {num} is dense."
        assert val(p, env(p, [f]), dx).rejected == []
    f["assessment"] = "The cluster in chapter 97 is dense."
    assert val(p, env(p, [f]), dx).rejected[0]["reason"] == "unsupported numeric claim: 97"


def test_plan_with_patterns_sends_exactly_those_groups_in_order(dx):
    from manuscriptlab.config import load_config
    from manuscriptlab.editorial.packets import plan_packets
    promoted = [e["pattern_id"] for e in sorted((e for e in dx.evidence if e["promoted"]), key=lambda e: -e["rank"])][:2]
    plan = plan_packets(dx.doc, dx.evidence, load_config(), "RUN-P", 5, promoted)
    got = [next(e["pattern_id"] for e in dx.evidence if e["evidence_id"] == p["evidence_ids"][0]) for p in plan["packets"]]
    assert got == promoted and all(p["kind"] == "evidence" for p in plan["packets"])
    with pytest.raises(ValueError, match="not found"):
        plan_packets(dx.doc, dx.evidence, load_config(), "RUN-P", 5, ["NO-SUCH-PATTERN"])


def test_packet_identifiers_are_not_numeric_claims(plan, dx):
    """gemma3 test run: findings citing a paragraph ID ("S0003-P0012") were rejected as unsupported number 0012."""
    p = plan["packets"][0]
    f = good(p)
    pid = f["anchors"][0]["paragraph_id"]
    f["assessment"] = f"In {pid} ({p['evidence_ids'][0]}) the pattern is visible."
    assert val(p, env(p, [f]), dx).rejected == []
    f["assessment"] = f"In {pid} it appears 4,321 times."
    assert val(p, env(p, [f]), dx).rejected[0]["reason"] == "unsupported numeric claim: 4321"


# ------------------------------------------------------------------------------------ verdict-first prompt variant
@pytest.fixture(scope="module")
def vf_plan(dx):
    cfg = load_config()
    cfg["editorial"]["prompt_variant"] = "verdict-first"
    return plan_packets(dx.doc, dx.evidence, cfg, "RUN-T", 4)


def vf_env(packet, findings, verdicts):
    return json.dumps({"schema_version": "1.0", "packet_id": packet["packet_id"], "verdicts": verdicts,
                       "findings": findings, "abstentions": []})


def test_standard_packets_unchanged_and_variant_marked(plan, vf_plan):
    assert all("prompt_variant" not in p for p in plan["packets"])
    p = vf_plan["packets"][0]
    assert p["prompt_variant"] == "verdict-first"
    messages, schema = build_messages(p, 8)
    assert "VERDICT FIRST" in messages[0]["content"] and "verdicts" in schema["required"]
    assert schema["properties"]["verdicts"]["items"]["properties"]["evidence_id"]["enum"] == p["evidence_ids"]
    assert "VERDICT FIRST" not in build_messages(plan["packets"][0], 8)[0][0]["content"]


def test_verdict_revise_allows_finding_and_leave_alone_rejects_it(vf_plan, dx):
    p = next(x for x in vf_plan["packets"] if x["kind"] == "evidence")
    eid = p["evidence_ids"][0]
    ok = val(p, vf_env(p, [good(p)], [{"evidence_id": eid, "verdict": "revise", "reason": "Clustered in one scene."}]), dx)
    assert len(ok.accepted) == 1 and ok.verdicts[0]["verdict"] == "revise"
    bad = val(p, vf_env(p, [good(p)], [{"evidence_id": eid, "verdict": "leave_alone", "reason": "Deliberate rhythm."}]), dx)
    assert bad.accepted == [] and bad.rejected[0]["reason"] == "finding contradicts the model's own leave_alone verdict"
    alone = val(p, vf_env(p, [], [{"evidence_id": eid, "verdict": "leave_alone", "reason": "Deliberate rhythm."}]), dx)
    assert alone.rejected == [] and alone.verdicts[0]["reason"] == "Deliberate rhythm."


def test_verdicts_missing_or_incomplete_is_envelope_error(vf_plan, dx):
    p = next(x for x in vf_plan["packets"] if x["kind"] == "evidence")
    with pytest.raises(EnvelopeError, match="verdicts must be a list"):
        val(p, env(p, []), dx)
    with pytest.raises(EnvelopeError, match="exactly one verdict"):
        val(p, vf_env(p, [], []), dx)
    with pytest.raises(EnvelopeError, match="malformed verdict"):
        val(p, vf_env(p, [], [{"evidence_id": "E-999999", "verdict": "revise", "reason": "x"}]), dx)
    c = next(x for x in vf_plan["packets"] if x["kind"] == "control")
    assert val(c, vf_env(c, [], []), dx).verdicts == []


def test_verdict_first_review_runs_end_to_end_with_mock(tmp_path):
    out = tmp_path / "vf"
    rc = main(["review", str(SYN), "--simulate", "--model", "gpt-oss:20b", "--max-packets", "3",
               "--prompt-variant", "verdict-first", "--out", str(out)])
    m = json.loads((out / "manifest.json").read_text())
    assert rc == 0 and m["editorial"]["prompt_template"] == "prompt-0.3.0-vf"
    f = json.loads((out / "findings.json").read_text())
    assert f["verdict_counts"].get("revise", 0) >= 1
    assert "Model verdicts per evidence group" in (out / "review.md").read_text()


# ------------------------------------------------------------------------------------ meaning flags (D49)
from manuscriptlab.editorial.validate import meaning_flags  # noqa: E402


def _q(*quotes):  # anchors whose quote is the whole paragraph
    return [(q, q) for q in quotes]


@pytest.mark.parametrize("example,anchors,expect", [
    ("She left after the call ended.", _q("She left before the call ended."), ["temporal order word changed: before -> after"]),
    ("He never answered.", _q("He answered."), ["negation added: never"]),
    ("She did answer.", _q("She didn't answer."), ["negation dropped: not"]),
    ("All of them stayed.", _q("Some of them stayed."), ["quantity word changed: some -> all"]),
    ("He always lied.", _q("He sometimes lied."), ["frequency word changed: sometimes -> always"]),
    # regression: an "after" in ANOTHER anchored passage must not hide the swap in the one being rewritten
    ("He had mended the boat in May, after the harbour had paid him a penny.",
     _q("She came back after the storm.", "He had mended the boat in May, before the harbour had paid him a penny."),
     ["temporal order word changed: before -> after"]),
])
def test_meaning_swaps_are_flagged(example, anchors, expect):
    assert meaning_flags(example, anchors) == expect


@pytest.mark.parametrize("example,anchors", [
    (None, _q("She left before dawn.")),
    ("She left before sunrise, quietly.", _q("She left before dawn.")),  # style-only rewrite
    ("She couldn't sleep, so she left.", _q("She couldn't sleep. She left.")),
    ("She waited until the lights went out.", _q("Until the lights went out, she waited.", "He never came.")),
    # fragment anchor (one word / a dash): the negation was already in the paragraph
    ("A patron who wrote NO PIGEONS was a patron who had thought ahead.",
     [("visitor", "A visitor who wrote NO PIGEONS was a visitor who had thought ahead.")]),
    ('"No, the parcel goes to the side door, not Barnaby."',
     [("\u2014", '"\u2014no, the parcel goes to the side door, not\u2014 Barnaby."')]),
    # partial rewrite that leaves the rest of the sentence (and its "without") untouched
    ("Replace 'before the harbour had paid him' with 'before he was paid'.",
     _q("He started in May, before the harbour had paid him a penny, and kept at it all summer without telling anyone.")),
])
def test_style_only_rewrites_are_not_flagged(example, anchors):
    assert meaning_flags(example, anchors) == []


def test_flags_attach_to_accepted_findings_without_changing_ids_or_rejecting(plan, dx):
    p = plan["packets"][0]
    base = good(p)
    quote = base["anchors"][0]["quote"]
    plain = val(p, env(p, [base]), dx).accepted[0]
    swapped = dict(base, example_revision=quote + " Nobody noticed.")
    r = val(p, env(p, [swapped]), dx)
    assert r.rejected == [] and len(r.accepted) == 1
    f = r.accepted[0]
    assert "meaning_flags" not in plain
    assert f["finding_id"] == plain["finding_id"]
    assert "nobody" not in dx.doc.block_index()[base["anchors"][0]["paragraph_id"]].text.lower()
    assert f["meaning_flags"] == ["negation added: nobody"]


# ------------------------------------------------------------------------------------ action "keep" (D53)
@pytest.fixture(scope="module")
def ka_plan(dx):
    cfg = load_config()
    cfg["editorial"]["prompt_variant"] = "keep-action"
    return plan_packets(dx.doc, dx.evidence, cfg, "RUN-T", 4)


def test_standard_prompt_has_no_action_and_keep_action_variant_requires_it(plan, ka_plan):
    from manuscriptlab.editorial.rubric import prompt_fingerprint
    msgs, schema = build_messages(plan["packets"][0], 8)
    assert "action" not in schema["properties"]["findings"]["items"]["required"] and "allowed_actions" not in msgs[0]["content"]
    # D54: the default is byte-for-byte the prompt the owner scored (prompt-0.2.0)
    assert prompt_fingerprint("standard") == "5b422062a166d4fcd7371ff27f41abd5987d9cc737b4b5b96c3865f650391ac6"
    p = ka_plan["packets"][0]
    assert p["prompt_variant"] == "keep-action"
    msgs, schema = build_messages(p, 8)
    item = schema["properties"]["findings"]["items"]
    assert "action" in item["required"] and "keep" in item["properties"]["action"]["enum"]
    assert '"allowed_actions"' in msgs[0]["content"] and "5a. Every finding names its" in msgs[0]["content"]


def test_keep_finding_is_validated_but_not_delivered(plan, dx):
    p = plan["packets"][0]
    r = val(p, env(p, [dict(good(p), action="keep"), dict(good(p), action="vary", recommendation="Vary one.")]), dx)
    assert [f["action"] for f in r.kept] == ["keep"] and [f["action"] for f in r.accepted] == ["vary"]
    bad_anchor = dict(good(p), action="keep", anchors=[dict(good(p)["anchors"][0], quote="She danced on the moon")])
    r2 = val(p, env(p, [bad_anchor]), dx)
    assert r2.kept == [] and r2.rejected[0]["reason"] == "quote not found in source paragraph"  # keep is still checked


def test_unknown_action_rejected_and_missing_action_still_accepted(plan, dx):
    p = plan["packets"][0]
    assert val(p, env(p, [dict(good(p), action="rewrite")]), dx).rejected[0]["reason"] == "unknown action"
    legacy = val(p, env(p, [good(p)]), dx)  # stored pre-0.2.1 responses have no action field
    assert len(legacy.accepted) == 1 and "action" not in legacy.accepted[0]


def test_kept_findings_reported_separately(tmp_path):
    def script(view):
        if view["kind"] == "control" or not view["evidence"]:
            return json.dumps({"schema_version": "1.0", "packet_id": view["packet_id"], "findings": [], "abstentions": []})
        a = next(x for x in view["anchor_menu"] if x["kind"] == "occurrence")
        ev = view["evidence"][0]
        return json.dumps({"schema_version": "1.0", "packet_id": view["packet_id"], "abstentions": [], "findings": [{
            "rule_id": ev["rule_id"], "evidence_ids": [ev["evidence_id"]],
            "anchors": [{k: a[k] for k in ("paragraph_id", "start", "end", "quote")}], "severity": "low", "action": "keep",
            "assessment": "Deliberate rhythm in this scene.", "recommendation": "Keep as written.",
            "example_revision": None, "uncertainty": "None."}]})
    cfg = load_config()
    cfg["editorial"]["prompt_variant"] = "keep-action"
    st = _review(tmp_path, MockAdapter(script), max_packets=2, cfg=cfg)
    f = json.loads((tmp_path / "run" / "findings.json").read_text())
    assert f["delivered"] == [] and f["kept_count"] >= 1
    md_ = (tmp_path / "run" / "review.md").read_text()
    assert "Text the model would leave alone" in md_ and "Deliberate rhythm in this scene." in md_
    assert "Suggested action (model):** Keep as written." not in md_


def test_keep_action_review_runs_end_to_end_with_mock(tmp_path):
    out = tmp_path / "ka"
    rc = main(["review", str(SYN), "--simulate", "--model", "gpt-oss:20b", "--max-packets", "3",
               "--prompt-variant", "keep-action", "--out", str(out)])
    m = json.loads((out / "manifest.json").read_text())
    f = json.loads((out / "findings.json").read_text())
    assert rc == 0 and m["editorial"]["prompt_template"] == "prompt-0.2.1-ka"
    assert f["delivered"] and all(x["action"] == "vary" for x in f["delivered"])
