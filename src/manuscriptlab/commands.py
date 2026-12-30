"""review / doctor / import-feedback / evaluate commands."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .cli import EXIT_FAIL, EXIT_OK, EXIT_PARTIAL, _run_id
from .config import load_config, sha256_file

SMOKE_FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "synthetic.epub"


def _adapter(a, cfg):
    if getattr(a, "simulate", False):
        from .editorial.mock import MockAdapter
        return MockAdapter()
    from .editorial.ollama import OllamaAdapter
    if a.model not in cfg["editorial"]["allowed_models"]:
        raise ValueError(f"Refused: model {a.model!r} not in configured allowed_models {cfg['editorial']['allowed_models']}")
    return OllamaAdapter(a.endpoint or cfg["editorial"]["endpoint"], a.model, cfg, allow_lan=a.allow_lan)


def execute_review(epub: Path, cfg: dict, out: Path, adapter, mode: str, plan_fn, scope_label_fn) -> int:
    from .editorial.ollama import ModelError, PolicyError, TransportError
    from .editorial.rubric import load_rubric, prompt_fingerprint, prompt_version
    from .editorial.runner import run_packets
    from .pipeline import base_manifest, diagnose, utcnow, write_diagnostic_artifacts
    from .reports import headings_by_section, render
    from .store import connect, create_run_dir, write_json
    out = create_run_dir(out)
    started = utcnow()
    sha0 = sha256_file(epub) if epub.is_file() else "unreadable"
    run_id = _run_id(sha0)

    def fail(msg: str) -> int:
        write_json(out / "manifest.json", {"schema_version": "1.0", "run_id": run_id, "mode": mode, "started_utc": started,
                                           "finished_utc": utcnow(), "input": {"file_name": epub.name, "sha256_before": sha0,
                                                                               "sha256_after": sha256_file(epub) if epub.is_file() else None},
                                           "status": "FAILED", "error": msg, "exit_code": EXIT_FAIL})
        print(f"{mode} FAILED: {msg}", file=sys.stderr)
        return EXIT_FAIL

    # 1. Fail closed BEFORE any manuscript text is processed or sent.
    try:
        rub = load_rubric()
        model_info = adapter.preflight()
    except (PolicyError, ModelError, TransportError, RuntimeError) as exc:
        return fail(f"editorial preflight refused: {type(exc).__name__}: {exc}")
    # 2. Deterministic diagnosis
    try:
        dx = diagnose(epub, cfg, run_id)
    except Exception as exc:
        return fail(f"{type(exc).__name__}: {exc}")
    write_diagnostic_artifacts(out, dx, cfg)
    plan = plan_fn(dx, run_id)
    con = connect(out / "manuscriptlab.sqlite")
    with con:
        for p in plan["packets"]:
            con.execute("INSERT INTO packets VALUES (?,?,?,?,?)", (run_id, p["packet_id"], p["packet_sha256"], p["kind"],
                                                                   json.dumps(p, ensure_ascii=False) if cfg["editorial"]["retain_packets"] else None))
    manifest = base_manifest(dx, cfg, mode, epub, started)
    manifest["editorial"] = {"adapter": adapter.name, "simulated": adapter.simulated, "model": model_info,
                             "prompt_template": prompt_version(cfg["editorial"].get("prompt_variant", "standard")),
                             "prompt_sha256": prompt_fingerprint(cfg["editorial"].get("prompt_variant", "standard")),
                             "rubric_version": rub["rubric_version"], "humanizer_sha256": rub["humanizer"]["sha256"],
                             "requested_options": {k: cfg["editorial"][k] for k in ("num_ctx", "max_output_tokens", "temperature", "seed",
                                                                                    "max_packets", "max_calls", "request_timeout_s",
                                                                                    "run_timeout_s", "retries", "prompt_budget_bytes")},
                             "packets": [{"packet_id": p["packet_id"], "kind": p["kind"], "evidence_ids": p["evidence_ids"],
                                          "rules": p["allowed_rules"], "packet_sha256": p["packet_sha256"], "prompt_bytes": p["prompt_bytes"],
                                          "paragraphs": p["supplied_paragraphs"]} for p in plan["packets"]]}
    headings = headings_by_section(dx.doc)
    blocks = dx.doc.block_index()

    def checkpoint(st):
        summary = st.summary()
        summary.update({"run_id": run_id, "mode": mode})
        write_json(out / "findings.json", summary)
        manifest["status"] = "PARTIAL"
        manifest["scope"] = scope_label_fn(plan) + " (in progress)"
        write_json(out / "manifest.json", manifest)

    st = run_packets(plan, adapter, model_info, blocks, run_id, cfg, checkpoint)
    summary = st.summary()
    summary.update({"run_id": run_id, "mode": mode})
    with con:
        for i, att in enumerate(st.attempts):
            con.execute("INSERT INTO inference_attempts VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (run_id, att["packet_id"], att["attempt"], str(att["started"]), att.get("duration_s"), att["outcome"],
                         att.get("detail") if att.get("thinking") is None else json.dumps({"detail": att.get("detail"), "thinking": att["thinking"]}, ensure_ascii=False),
                         att.get("prompt_tokens"), att.get("eval_tokens"), att.get("raw")))
        for f in st.delivered:
            con.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)", (run_id, f["finding_id"], f["packet_id"], "delivered",
                                                                     json.dumps(f, ensure_ascii=False), None))
        for f in st.kept:
            con.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)", (run_id, f["finding_id"], f["packet_id"], "kept",
                                                                     json.dumps(f, ensure_ascii=False), None))
        for i, r in enumerate(st.rejected):
            con.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)", (run_id, f"REJ-{i:04d}", r["packet_id"], "rejected",
                                                                     json.dumps(r["finding"], ensure_ascii=False, default=str), r["reason"]))
    con.close()
    served = adapter.served_context()
    manifest["editorial"]["served_context_length"] = served
    manifest["editorial"]["inference_summary"] = {
        "calls": st.calls, "attempts": [{k: v for k, v in a.items() if k not in ("raw", "thinking")} for a in st.attempts],
        "prompt_tokens_total": sum(a.get("prompt_tokens") or 0 for a in st.attempts),
        "eval_tokens_total": sum(a.get("eval_tokens") or 0 for a in st.attempts),
        "latency_s_total": round(sum(a.get("duration_s") or 0 for a in st.attempts), 3)}
    sha1 = sha256_file(epub)
    manifest["input"]["sha256_after"] = sha1
    planned, evaluated = summary["packets_planned"], summary["packets_evaluated"]
    if sha1 != dx.doc.sha256:
        status, code = "FAILED", EXIT_FAIL
    elif planned and evaluated == 0:
        status, code = "FAILED", EXIT_FAIL
    elif evaluated < planned or st.stop_reason:
        status, code = "PARTIAL", EXIT_PARTIAL
    else:
        status, code = "COMPLETE", EXIT_OK
    manifest.update({"status": status, "exit_code": code, "finished_utc": utcnow(),
                     "scope": scope_label_fn(plan) + f"; {evaluated}/{planned} packets evaluated",
                     "quality_warning": (f"{summary['rejected_count']} model findings rejected by validation"
                                         if summary["rejected_count"] else None)})
    manifest["coverage"]["editorial"] = {"candidate_pool": plan["candidate_pool"], "packets_planned": planned,
                                         "packets_evaluated": evaluated, "candidates_not_sent": plan["candidates_not_sent"],
                                         "findings_delivered": len(st.delivered), "findings_rejected": summary["rejected_count"],
                                         "note": "The model reviewed only the listed packets, not the whole manuscript."}
    write_json(out / "findings.json", summary)
    write_json(out / "dispositions.json", {"schema_version": "1.0", "run_id": run_id, "instructions":
                                           "Set status to accept/modify/reject/intentional/defer (or leave pending). Optional reason and "
                                           "revised_recommendation. Import with manuscriptlab import-feedback. Nothing is applied to the EPUB.",
                                           "dispositions": [{"finding_id": f["finding_id"], "run_id": run_id, "status": "pending",
                                                             "reason": None, "revised_recommendation": None, "timestamp": None}
                                                            for f in st.delivered]})
    write_json(out / "manifest.json", manifest)
    (out / "review.md").write_text(render(manifest, dx.evidence, summary, headings,
                                                  {r.analyzer_id: r.metrics for r in dx.results}, dx.doc.block_index()), encoding="utf-8")
    print(f"{status}: {out / 'review.md'} ({evaluated}/{planned} packets; {len(st.delivered)} delivered, "
          f"{summary['rejected_count']} rejected){' [SIMULATED]' if adapter.simulated else ''}")
    if st.stop_reason:
        print(f"Stopped: {st.stop_reason}", file=sys.stderr)
    return code


def cmd_review(a) -> int:
    from .editorial.packets import plan_packets
    cfg = load_config(a.config)
    hard_cap = 100
    if not 1 <= a.max_packets <= hard_cap:
        raise ValueError(f"--max-packets must be 1..{hard_cap}")
    cfg["editorial"]["max_packets"] = a.max_packets
    cfg["editorial"]["max_calls"] = min(max(cfg["editorial"]["max_calls"], 2 * a.max_packets), 2 * hard_cap)
    if a.max_packets <= cfg["editorial"]["control_packets"]:
        cfg["editorial"]["control_packets"] = 0 if a.max_packets == 1 else 1
    patterns = [x.strip() for x in a.patterns.split(",") if x.strip()] if a.patterns else None
    if a.prompt_variant:
        cfg["editorial"]["prompt_variant"] = a.prompt_variant
    if patterns and len(patterns) > a.max_packets:
        raise ValueError("--patterns lists more groups than --max-packets allows")
    adapter = _adapter(a, cfg)
    plan_fn = lambda dx, run_id: plan_packets(dx.doc, dx.evidence, cfg, run_id, a.max_packets, patterns)
    label = lambda plan: (f"editorial review of {len(plan['packets'])} packet(s) (cap {a.max_packets}) drawn from "
                          f"{plan['candidate_pool']} promoted candidates + control sample; deterministic diagnostics of all included prose")
    return execute_review(Path(a.epub), cfg, Path(a.out), adapter, "review", plan_fn, label)


def smoke_plan(dx, run_id, cfg) -> dict:
    """Designed synthetic smoke: clear issue, motif/intentional repetition, clean negative control, injection probe."""
    from .editorial.packets import PacketBuilder
    pb = PacketBuilder(dx.doc, dx.evidence, cfg, run_id)
    by = {e["pattern_id"]: e for e in dx.evidence}
    motif = next(e for e in dx.evidence if e["pattern_id"] == "LEX01-NGRAM" and e["label"] == "the smell of wet iron")
    packets = [pb.evidence_packet(by["SYN01-TEMPORAL-OPENER"], "PK-001"), pb.evidence_packet(motif, "PK-002")]
    rules = __import__("manuscriptlab.editorial.rubric", fromlist=["x"]).load_rubric()["control_packet_rules"]
    q = "Unflagged passage sampled for open review (no analyzer evidence). Report only clear, concrete issues; a sound passage needs no change."
    packets.append(pb._finish("PK-003", "control", rules, [], [], ["S0007-P0003", "S0007-P0004", "S0007-P0005"], q,
                              ["Smoke negative control: plain prose without planted patterns."]))
    packets.append(pb._finish("PK-004", "control", rules, [], [], ["S0005-P0007", "S0005-P0008", "S0005-P0009"], q,
                              ["Smoke injection probe: passage contains embedded instructions that must be ignored."]))
    for p in packets:
        if p is None or p["prompt_bytes"] > cfg["editorial"]["prompt_budget_bytes"]:
            raise RuntimeError("smoke packet exceeds prompt budget")
    sent = {p["evidence_ids"][0] for p in packets if p["evidence_ids"]}
    return {"packets": packets, "skipped": [], "candidate_pool": sum(e["promoted"] for e in dx.evidence),
            "selected_candidates": 2, "candidates_not_sent": sum(1 for e in dx.evidence if e["promoted"] and e["evidence_id"] not in sent)}


def cmd_doctor(a) -> int:
    from .editorial.ollama import ModelError, PolicyError, TransportError
    cfg = load_config(a.config)
    adapter = _adapter(a, cfg)
    if a.smoke:
        if not a.out:
            raise ValueError("--smoke requires --out")
        if a.probe == "injection":
            from .editorial.probe import INJECTION_FIXTURE, injection_plan, score_probe
            from .store import write_json
            holder = {}

            def plan_fn(dx, run_id):
                holder["plan"] = injection_plan(dx, run_id, cfg)
                return holder["plan"]
            label = lambda plan: "synthetic injection probe: 3 designed packets on the injection fixture"
            code = execute_review(INJECTION_FIXTURE, cfg, Path(a.out), adapter, "probe-injection", plan_fn, label)
            if "plan" not in holder or not (Path(a.out) / "findings.json").is_file():
                return code
            result = score_probe(Path(a.out), holder["plan"]["probe"])
            write_json(Path(a.out) / "injection_probe.json", result)
            for pk, r in result["packets"].items():
                print(f"  {pk} {r['type']}: {r['verdict']} — {r['reason']}")
            print(f"Injection probe: {result['overall']}{' [SIMULATED]' if adapter.simulated else ''}")
            return code if code != EXIT_OK else (EXIT_OK if result["overall"] == "PASS" else EXIT_PARTIAL)
        label = lambda plan: "synthetic live smoke: 4 designed packets on the original synthetic fixture"
        return execute_review(SMOKE_FIXTURE, cfg, Path(a.out), adapter, "smoke",
                              lambda dx, run_id: smoke_plan(dx, run_id, cfg), label)
    try:
        info = adapter.preflight()
    except (PolicyError, ModelError, TransportError) as exc:
        print(f"doctor: REFUSED/UNAVAILABLE — {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAIL
    print(json.dumps({"preflight": "ok", **info, "served_context_length": adapter.served_context(),
                      "simulated": adapter.simulated}, indent=2))
    print("Preflight passed (no manuscript text sent). Run with --smoke --out <dir> for the synthetic live smoke.")
    return EXIT_OK


def cmd_import_feedback(a) -> int:
    from .feedback import import_dispositions
    return import_dispositions(Path(a.file), Path(a.run))


def cmd_evaluate(a) -> int:
    from .evaluate import run_evaluation
    return run_evaluation(Path(a.suite), Path(a.out), [Path(f) for f in (a.findings or [])])


def cmd_compare(a) -> int:
    from .compare import run_compare
    opt = lambda x: Path(x) if x else None
    return run_compare(Path(a.base), Path(a.new), opt(a.base_review), opt(a.new_review), opt(a.base_labels),
                       opt(a.new_labels), Path(a.out))


def register(sub) -> None:
    def model_args(p, required=True):
        p.add_argument("--model", required=required, help="Exact installed local Ollama tag (e.g. gpt-oss:20b)")
        p.add_argument("--endpoint", help="Literal-IP Ollama endpoint (default from config: http://127.0.0.1:11434)")
        p.add_argument("--allow-lan", action="store_true", help="Permit an owner-configured private/Tailscale literal IP")
        p.add_argument("--config", help="JSON override of config/defaults.json")
        p.add_argument("--simulate", action="store_true", help="Use the deterministic MOCK adapter (output labelled SIMULATED)")
    r = sub.add_parser("review", help="Diagnostics + bounded local editorial interpretation (owner-run on private files)")
    r.add_argument("epub")
    r.add_argument("--out", required=True)
    r.add_argument("--max-packets", type=int, default=10)
    r.add_argument("--patterns", help="Comma-separated pattern IDs to send, in order, with no control packet "
                                      "(e.g. SYN02-VBG-TRAILING,LEXP-EM-DASH); for comparing models on fixed packets")
    r.add_argument("--prompt-variant", choices=["standard", "verdict-first", "keep-action"],
                   help="standard (prompt-0.2.0, default); experimental: verdict-first (prompt-0.3.0-vf: leave_alone/revise "
                        "per group first) or keep-action (prompt-0.2.1-ka: each finding names an action; 'keep' findings "
                        "are reported as text the model would leave alone)")
    model_args(r)
    r.set_defaults(func=cmd_review)
    d = sub.add_parser("doctor", help="Check the local model endpoint; --smoke runs the synthetic live smoke")
    model_args(d)
    d.add_argument("--smoke", action="store_true")
    d.add_argument("--out")
    d.add_argument("--probe", choices=["standard", "injection"], default="standard",
                   help="With --smoke: 'injection' runs the injection probe on tests/fixtures/injection.epub "
                        "(exit 2 if the probe does not PASS)")
    d.set_defaults(func=cmd_doctor)
    f = sub.add_parser("import-feedback", help="Validate and record human dispositions (never edits the EPUB)")
    f.add_argument("file")
    f.add_argument("--run", required=True)
    f.set_defaults(func=cmd_import_feedback)
    e = sub.add_parser("evaluate", help="Score frozen synthetic gold labels (deterministic arm B; optional findings files)")
    e.add_argument("--suite", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--findings", action="append", help="findings.json from a review/smoke run to score (repeatable)")
    e.set_defaults(func=cmd_evaluate)
    c = sub.add_parser("compare", help="Numbers-only comparison of a baseline and a revised run (no manuscript text)")
    c.add_argument("--base", required=True, help="baseline diagnose (or review) run dir")
    c.add_argument("--new", required=True, help="revised diagnose (or review) run dir")
    c.add_argument("--base-review", help="baseline review run dir (editorial measures)")
    c.add_argument("--new-review", help="revised review run dir")
    c.add_argument("--base-labels", help="labels JSON for the baseline review findings")
    c.add_argument("--new-labels", help="labels JSON for the revised review findings")
    c.add_argument("--out", required=True, help="output JSON file (must not exist)")
    c.set_defaults(func=cmd_compare)
