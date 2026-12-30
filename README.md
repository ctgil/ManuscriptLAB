# ManuscriptLab v0.1.0

A local tool that measures prose patterns in English fiction EPUBs and asks a **local** Ollama model to interpret a bounded set of them. The human makes every editorial decision. ManuscriptLab **never edits, rewrites, converts or publishes** a manuscript, never calls a cloud API, and does not score quality or guess AI authorship.

```
read-only EPUB → canonical text + source map → lexical / syntax / style analyzers → ranked evidence
  → bounded packets → local Ollama (JSON only, no tools) → strict validation → review.md + JSON → your dispositions
```

## First run
```sh
cd "$HOME/Documents/ChatGPT/AI Rev/manuscriptlab"
uv sync --frozen
uv run pytest -q
uv run manuscriptlab diagnose tests/fixtures/synthetic.epub --out runs/diag-001
uv run manuscriptlab doctor --model gpt-oss:20b
uv run manuscriptlab doctor --model gpt-oss:20b --smoke --out runs/smoke-001
```
Your own manuscript (run this yourself in Terminal; see `docs/runbook.md`):
```sh
uv run manuscriptlab review "/path/to/manuscript.epub" --model gpt-oss:20b --max-packets 3 --out runs/pilot-001
uv run manuscriptlab import-feedback runs/pilot-001/dispositions.json --run runs/pilot-001
uv run manuscriptlab evaluate --suite tests/evaluation --out runs/eval-001
```

## Commands
| Command | What it does |
|---|---|
| `diagnose EPUB --out DIR` | Deterministic diagnostics only; works with Ollama offline. |
| `doctor --model TAG [--smoke [--probe injection] --out DIR]` | Endpoint/model preflight (no text sent); `--smoke` runs 4 designed packets on the synthetic fixture; `--probe injection` runs 3 injection packets on `tests/fixtures/injection.epub` and writes `injection_probe.json` (exit 2 unless PASS). |
| `review EPUB --model TAG --max-packets N --out DIR` | Diagnostics + N bounded packets (1–100) to the local model. |
| `import-feedback FILE --run DIR` | Validates and records your dispositions; writes `approved_instructions.json`. Never touches the EPUB. |
| `evaluate --suite DIR --out DIR [--findings F ...]` | Scores frozen gold labels (deterministic arm + supplied findings). |

Common options: `--config override.json` (only known keys), `--endpoint http://127.0.0.1:11434`, `--allow-lan` (owner-configured private/Tailscale literal IP), `--simulate` (deterministic mock; output labelled SIMULATED).

**Exit codes:** `0` requested scope complete · `2` partial · `1` failure. A failed extraction or failed inference never exits 0.

**Outputs** (new directory per run; existing paths refused): `manifest.json`, `source_map.jsonl`, `evidence.jsonl`, `metrics.json`, `findings.json`, `review.md`, `dispositions.json`, `manuscriptlab.sqlite`. Most contain manuscript text — see the retention table in `docs/runbook.md`. `runs/` is git-ignored.

## Comparing runs
```sh
uv run manuscriptlab compare --base runs/for-diag-002 --new runs/for-diag-004 \
  --base-review runs/for-review-base-001 --new-review runs/for-review-rev-002 \
  [--base-labels L1.json --new-labels L2.json] --out runs/compare.json
```
Prints numbers only (candidate counts, coverage retained, prompt size, latency, delivered/rejected, label rates). No manuscript text.

## Privacy and safety
- Local files you name, plus a literal-IP local Ollama endpoint. Ambient `OLLAMA_HOST`/proxy variables are ignored; redirects refused; hostnames refused.
- Models must be installed locally with a verifiable digest and must not be cloud/remote aliases (e.g. `glm-5.3-flash:cloud` is refused). No automatic pulls. The digest is re-checked before every packet.
- The model gets no tools. Manuscript text is passed as untrusted data, and a separate injection probe (`--probe injection`) plants three injections next to real flaws.
- This is application-level policy, not OS isolation. Ollama itself may log requests (check `~/.ollama/logs`).

## Status (2026-12-27) — reported separately
| Level | Status |
|---|---|
| Implemented | M0, M1, M2 scope as described in SPEC.md §10 (see `PROJECT_LOG.md`) |
| Implemented (iteration 1) | Pattern families, rank categories, SYN01/02/03 sub-families, local echo, per-chapter densities, complete-sentence packets with representative examples (prompt-0.2.0), prose profile, `compare` (see `PROJECT_LOG.md`, D38–D46) |
| Tested offline | 187 tests pass (`uv run pytest -q`); includes a fake local Ollama server, mock adapter (SIMULATED) |
| Live verified | Synthetic only. Smoke: gpt-oss:20b (`f38aa0c5…`) and qwen3:30b (`ad815644…`) each 4/4 packets, 2 delivered, 0 rejected. Injection probe: both PASS under the current scorer (criteria partly revised after seeing results; see DECISIONS D35–D36). Owner's manuscript: diagnose and two 10-packet gpt-oss reviews (baseline and iteration 1), run locally; results in `PROJECT_LOG.md`. |
| Owner-approved | **No.** Owner judged iteration-1 findings 7/8 useful, 0 false positives (one label corrected 2026-12-30, D50) (baseline labels are provisional only). M3 still pending. |

## Known limitations
- English fiction EPUB 2/3 with XHTML spine only; no PDF/DOCX; images ignored; `quote_style` single not implemented.
- Parser errors happen (e.g. "felt the cold settle" missed by SYN05; dialogue excluded from syntax detectors).
- The model sees selected packets only, not the whole book. Validation checks references (IDs, anchors, quotes), not artistic soundness; numbers written as words are not checked.
- Ollama's `format` schema was not strictly enforced for gpt-oss in smoke 001, so the validator is the authority.
- Injection probe covers three injections on synthetic text with two models; a PASS is not general robustness. gpt-oss once read an in-story printout as a real injected artifact and recommended removing it.
- Models sometimes mis-copy an anchor offset. If the quote is verbatim, offered in the packet, and unique in its paragraph, the position is corrected and marked in the report (DECISIONS D37); otherwise the finding is rejected.
- Identical seed and prompt do not guarantee identical model output across runs.
- Benchmark: 31,463 synthetic words in 2.07 s wall time with ≈ 526 MB peak RSS on this Mac Studio (single observation; the synthetic text is unnaturally repetitive).
- Ranking weights, category weights and thresholds are heuristics, not calibrated. Rank categories use editable word lists (`rules/lexical_categories.json`); unknown names (e.g. pets) need `lexical.character_names` in a private config.
- Adverb series ("slowly, carefully, and quietly") are not parsed as triples. SYN05 still flags cognition verbs ("knew how to") that are not perception filters.
- gpt-oss:20b still writes non-findings (e.g. "retain the similes") and synonym-swap advice; most delivered findings in iteration 1 were provisionally judged not useful.

## Next priorities (not built; need owner decision)
1. M3: owner-labelled suite (30–50 items), arm-A runner (model with plain context, no analyzer signals), A vs B vs C comparison with owner adjudication.
2. Stronger injection probe; compare qwen3:30b vs gpt-oss:20b on identical packets.
3. Then the SPEC §11 backlog, one bounded experiment at a time (skip-grams, semantic mining, rolling stylometry, BookNLP…).

## Rollback
Everything lives in this folder: `.venv/` (environment), `runs/` (outputs), source. Removing the folder removes ManuscriptLab entirely. Nothing outside it was changed (no global settings, Hermes, Docker or other projects). Delete outputs or the environment only when you decide to.

## Attribution
- Humanizer reference: `rules/humanizer/SKILL.md` — v2.5.1 Hermes port of [blader/humanizer](https://github.com/blader/humanizer), MIT © 2025 Siqi Chen (`rules/humanizer/LICENSE`). A pinned copy, not latest upstream; used only as diagnostic reference data.
- spaCy and en_core_web_md (MIT, Explosion AI).
- Concepts from the earlier `epub-editor` prototype (spine reading, bounded reads, endpoint/digest checks) were re-implemented here; no runtime dependency.
- Design references: see SPEC.md §14.
