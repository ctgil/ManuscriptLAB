"""ManuscriptLab command-line interface.

Exit codes: 0 = requested scope completed; 2 = partial (e.g. packet cap, model failure after some
packets, invalid model output); 1 = failure (bad input, extraction failure, refused endpoint/model,
output directory exists, internal error). A failed extraction or inference is never exit 0.
"""
from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

from . import __version__
from .config import load_config, sha256_file

EXIT_OK, EXIT_FAIL, EXIT_PARTIAL = 0, 1, 2


def _run_id(sha: str) -> str:
    from datetime import datetime, timezone
    return "RUN-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + sha[:8]


def cmd_diagnose(a) -> int:
    from .pipeline import base_manifest, diagnose, utcnow, write_diagnostic_artifacts
    from .reports import headings_by_section, render
    from .store import create_run_dir, write_json
    cfg = load_config(a.config)
    epub = Path(a.epub)
    out = create_run_dir(Path(a.out))
    started = utcnow()
    sha0 = sha256_file(epub) if epub.is_file() else "unreadable"
    run_id = _run_id(sha0)
    try:
        dx = diagnose(epub, cfg, run_id)
    except Exception as exc:  # recorded as FAILED, never a successful empty review
        write_json(out / "manifest.json", {"schema_version": "1.0", "run_id": run_id, "mode": "diagnose",
                                           "tool_version": __version__, "started_utc": started, "finished_utc": utcnow(),
                                           "input": {"file_name": epub.name, "sha256_before": sha0,
                                                     "sha256_after": sha256_file(epub) if epub.is_file() else None},
                                           "status": "FAILED", "error": f"{type(exc).__name__}: {exc}", "exit_code": EXIT_FAIL})
        print(f"diagnose FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAIL
    write_diagnostic_artifacts(out, dx, cfg, include_source_text=not a.no_source_text)
    manifest = base_manifest(dx, cfg, "diagnose", epub, started)
    sha1 = sha256_file(epub)
    manifest["input"]["sha256_after"] = sha1
    ok = sha1 == dx.doc.sha256
    manifest["status"] = "COMPLETE" if ok else "FAILED"
    manifest["scope"] = "deterministic diagnostics of all included spine prose; no editorial model"
    manifest["exit_code"] = EXIT_OK if ok else EXIT_FAIL
    manifest["finished_utc"] = utcnow()
    write_json(out / "findings.json", {"schema_version": "1.0", "run_id": run_id, "mode": "diagnose", "inference": "none",
                                       "delivered": [], "note": "Diagnose mode: no editorial model was run."})
    write_json(out / "dispositions.json", {"schema_version": "1.0", "run_id": run_id, "dispositions": []})
    write_json(out / "manifest.json", manifest)
    (out / "review.md").write_text(render(manifest, dx.evidence, None, headings_by_section(dx.doc),
                                                  {r.analyzer_id: r.metrics for r in dx.results}, dx.doc.block_index()), encoding="utf-8")
    print(f"{manifest['status']}: {out / 'review.md'}")
    if not ok:
        print("Input file changed during the run!", file=sys.stderr)
    return manifest["exit_code"]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="manuscriptlab", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"manuscriptlab {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    d = sub.add_parser("diagnose", help="Deterministic diagnostics only (no LLM; works with Ollama offline)")
    d.add_argument("epub")
    d.add_argument("--out", required=True, help="New run directory (must not exist)")
    d.add_argument("--config", help="JSON override of config/defaults.json")
    d.add_argument("--no-source-text", action="store_true", help="Omit paragraph text from source_map.jsonl")
    d.set_defaults(func=cmd_diagnose)
    try:
        from .commands import register
        register(sub)
    except ImportError:
        pass
    return p


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return a.func(a)
    except FileExistsError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except Exception as exc:
        print(f"Error: {type(exc).__name__}: {exc}", file=sys.stderr)
        if "--debug" in sys.argv:
            traceback.print_exc()
        return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
