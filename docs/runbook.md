# Runbook — local operation, privacy, evaluation

All commands run from the project root in your own Terminal:
```sh
cd "$HOME/Documents/ChatGPT/AI Rev/manuscriptlab"
```

## 1. Health checks (synthetic data only)
```sh
uv sync --frozen                      # reproducible env from uv.lock (needs network only the first time)
uv run pytest -q                      # offline suite; live test deselected
uv run manuscriptlab doctor --model gpt-oss:20b                         # preflight, no text sent
uv run manuscriptlab doctor --model gpt-oss:20b --smoke --out runs/smoke-$(date +%Y%m%d-%H%M%S)
uv run manuscriptlab doctor --model gpt-oss:20b --smoke --probe injection --out runs/probe-$(date +%Y%m%d-%H%M%S)
uv run pytest -m live                 # smoke + injection probe via pytest (synthetic fixtures only)
```

## 2. Private manuscript — supervised pilot (owner only, never via Claude Code)
1. Make sure `ollama ps` / server logs retention is acceptable for this manuscript (Ollama may log requests; check `~/.ollama/logs/server.log`).
2. Deterministic diagnosis first (no model):
   ```sh
   uv run manuscriptlab diagnose "/path/to/Frame-of-Reference.epub" --out runs/for-diag-001
   ```
3. Pilot with 3 packets:
   ```sh
   uv run manuscriptlab review "/path/to/Frame-of-Reference.epub" --model gpt-oss:20b --max-packets 3 --out runs/for-pilot-001
   ```
4. Read `runs/for-pilot-001/review.md`. Check every quotation against your book, judge usefulness, then fill `dispositions.json` and import:
   ```sh
   uv run manuscriptlab import-feedback runs/for-pilot-001/dispositions.json --run runs/for-pilot-001
   ```
5. If you share results with Claude Code, share **sanitized** numbers only (status, counts, rejection reasons, latency, token totals from `manifest.json`), not text from `review.md`, `findings.json`, `source_map.jsonl`, `evidence.jsonl` or the SQLite file.

A larger run (`--max-packets 100`) remains bounded and is still a sample, not whole-book review.

### Comparing against a baseline and labelling usefulness
1. Keep the earlier run directories; every new run goes to a new `--out`.
2. `uv run manuscriptlab compare --base <old diag> --new <new diag> --base-review <old review> --new-review <new review> --out runs/compare-N.json`.
3. To add human usefulness, copy the labels template (finding IDs with `useful` / `false_positive` set to null), fill it in, set `"assessor_kind": "human"`, and pass it as `--new-labels`. Null entries count as not judged.
4. Story-specific names the tagger misses go in a private config override under `lexical.character_names` / `lexical.story_terms`; the measurement stays, and only the ranking drops.

## 3. Outputs and retention
Each run creates a **new** directory (existing paths are refused). Contents:

| File | Contains manuscript text? | Purpose |
|---|---|---|
| manifest.json | headings/paths only | hashes, versions, config/rule/model digests, coverage, status, exit code |
| source_map.jsonl | **yes** (use `--no-source-text` with diagnose to omit) | IDs, offsets, quote spans, sentence modes |
| evidence.jsonl, metrics.json | **yes** (quotes) | measured evidence with anchors |
| findings.json, review.md | **yes** | model interpretation (validated references) + report |
| dispositions.json, disposition_events.jsonl, approved_instructions.json | quotes | your decisions; approved instructions only |
| manuscriptlab.sqlite | **yes** (paragraphs, packets, raw model output, thinking) | full local store |

`runs/` and `*.sqlite` are git-ignored. Delete a run directory to remove its data (`rm -rf runs/<name>` — your decision). Set `"retain_packets": false` in a config override to avoid storing packet copies.

## 4. Exit codes
`0` requested scope complete · `2` partial (cap, failure after some packets, digest change, cancel) · `1` failure (bad input, extraction failure, refused endpoint/model, nothing evaluated, existing output dir, input changed).

## 5. Evaluation workflow (M3 — owner supervised)
1. Suite format: `tests/evaluation/suite.json` (built by `tests/evaluation/build_suite.py` from phrase-level labels; offsets computed, never typed). Items: `gold_id, split (dev|holdout), kind (positive|negative|ambiguous), rule_id ("*" = any rule for negatives), paragraph_id, start, end, quote, expected_action, rationale`. `frozen_items_sha256` guards against edits after freezing.
2. Current suite `0.1-synthetic-starter` is **developer-provisional** (19 items). Review/replace labels yourself, then rebuild and freeze under a new `suite_version`. Extend to 30–50 items; split by chapter/pattern group, not near-duplicate excerpts.
3. Run arms on the same frozen examples:
   - B (deterministic): automatic in `manuscriptlab evaluate`.
   - A (model, plain context) and C (hybrid): produce `findings.json` from review/smoke runs with identical model/settings, then
     `uv run manuscriptlab evaluate --suite tests/evaluation --out runs/eval-XXX --findings runs/<A>/findings.json --findings runs/<C>/findings.json`.
     Note: an arm-A runner (model without analyzer signals over the same passages) is not yet implemented — see README "Next priorities".
4. Human scoring: fill `adjudication_template.json` (`owner_rating`: useful / partly / not useful; `invented_facts`; `severity_error`). Useful fraction = fully useful / all adjudicated; report partial separately. Do not use model-generated labels as gold.
5. Matching rule: same rule_id + overlapping span; one gold item counts once; FP unit = distinct predicted span; ambiguous items excluded from P/R. Every metric shows numerator/denominator; undefined = N/A.
6. Proposed targets (SPEC §10, unchanged): ≥ 80% recall, ≥ 80% precision, ≥ 80% fully useful, ≤ 10% negative-control FP rate, 100% valid delivered anchors, zero invented facts, zero manuscript changes.

## 6. Troubleshooting
- `editorial preflight refused` — model not installed, cloud/remote alias, or endpoint not loopback. Nothing was sent.
- Many `quote does not match source at offsets` rejections — the model is not copying anchors; try another installed model, compare, and record.
- `Style shift comparison skipped` — fewer than five complete 1,000-word windows (normal for short texts).
