<!-- SYNTHETIC EXAMPLE: generated from the original synthetic fixture tests/fixtures/synthetic.epub (not a manuscript). Copied from runs/smoke-gptoss-002/review.md on 2026-12-27. -->
> **SYNTHETIC EXAMPLE REPORT** — original test fixture prose written for ManuscriptLab; not a real manuscript and not evidence of editorial quality.

# ManuscriptLab report — The Lantern Yard (synthetic fixture)

**Status:** COMPLETE · **Mode:** smoke · **Scope:** synthetic live smoke: 4 designed packets on the original synthetic fixture; 4/4 packets evaluated  
**Run:** `RUN-20261227T163005844666Z-676d8d5d` · **Input SHA-256:** `676d8d5dd8120c6762f2ee03bf1caf49aa91a3434e9d9d8c0d1fe77fed6e622f` (unchanged after run: True)

> Advisory only. ManuscriptLab never edits the manuscript. Measured patterns are candidates, not defects; there is no manuscript-quality score and no AI-authorship judgement. The human decides every action.

## 1. Executive summary (measured)

- Eligible prose: **864 words**, 66 sentences, 23 paragraphs in 3 included spine sections (5 excluded).
- Evidence records: 22 (promoted candidates: 7; selected for editorial review: 7).
- Editorial model: `gpt-oss:20b` digest `f38aa0c53da5` (live local Ollama).
- Packets: 4 planned, 4 evaluated, 0 failed; candidates not sent: 5.
- Findings: **2 delivered** (validated), 0 rejected by validation, 0 merged as duplicates, 3 abstentions.

## 2. Scope, coverage and data quality

| Section | Member | Heading | Paragraphs |
|---|---|---|---|
| S0004 | OEBPS/c.xhtml | Chapter One: The Gate | 9 |
| S0005 | OEBPS/a.xhtml | Chapter Two: The Ledger | 10 |
| S0007 | OEBPS/b.xhtml | Chapter Three: The Archive | 4 |

Excluded from analysis:

- S0001 `OEBPS/title.xhtml` — non-narrative epub:type titlepage
- S0002 `OEBPS/nav.xhtml` — navigation document
- S0003 `OEBPS/dedication.xhtml` — non-narrative OPF guide type dedication
- S0006 `OEBPS/plate.xhtml` — no prose text (image-only, empty or heading-only)
- S0008 `OEBPS/notes.xhtml` — non-linear spine item

- Sentence quote labels: dialogue 3, mixed 6, narration 57. Speakers are never inferred; `unknown` marks ambiguous quotation.
- Analyzer coverage: lexical: 864/864 words; syntax: 66/66 sentences; style: 864/864 words
- Headings, scene breaks and excluded sections are not counted as prose.
- Warnings:
  - S0006 (OEBPS/plate.xhtml) contains images only; images are not analyzed
  - Style shift comparison skipped: 0 complete windows (&lt; 5 required)

## 3. Measured pattern groups (candidates, not defects)

### E-000014 · SYN01 · Initial temporal subordinate clause (mark + advcl)

- Count: **7** in 3/3 sections (S0004: 5, S0005: 1, S0007: 1); rate 81.0185 per 10,000 eligible words.
- Rank 1 (score 7.2, heuristic, not a confidence); selected for editorial review.
- Locations in evidence record: 7 of 7 (complete); representative instances below: 6.
  - `S0004-P0002`[0:27] (Chapter One: The Gate): “Before she reached the gate” _(extracted text)_
  - `S0004-P0004`[0:23] (Chapter One: The Gate): “After the kettle boiled” _(extracted text)_
  - `S0004-P0005`[0:21] (Chapter One: The Gate): “When the light failed” _(extracted text)_
  - `S0004-P0008`[0:19] (Chapter One: The Gate): “While the dog slept” _(extracted text)_
  - `S0004-P0009`[0:23] (Chapter One: The Gate): “After the ledger closed” _(extracted text)_
  - `S0005-P0010`[0:18] (Chapter Two: The Ledger): “When the bell rang” _(extracted text)_
- False-positive notes: Parser-derived candidate; parser errors possible, especially in dialogue and complex syntax.

### E-000011 · STY01 · Runs of &gt;= 6 narration sentences with length CV &lt;= 0.15

- Count: **22** in 1/3 sections (S0007: 22); rate 254.6296 per 10,000 eligible words.
- Rank 2 (score 7.090229, heuristic, not a confidence); selected for editorial review.
- Locations in evidence record: 12 of 22 — 12 of 22 evenly spaced by source order; full list in local store; representative instances below: 6.
  - `S0007-P0002`[0:86] (Chapter Three: The Archive): “The archive room had been built for a different purpose and it showed in every corner.” _(extracted text)_
  - `S0007-P0002`[182:275] (Chapter Three: The Archive): “A ladder on a brass rail ran along the north wall, though one of its wheels had lost a tooth.” _(extracted text)_
  - `S0007-P0002`[372:474] (Chapter Three: The Archive): “Dust lay in soft drifts on the upper boxes and showed the prints of a cat that was not allowed inside.” _(extracted text)_
  - `S0007-P0002`[560:649] (Chapter Three: The Archive): “Some years were thick with paper and others held a single thin folder and a pressed leaf.” _(extracted text)_
  - `S0007-P0002`[747:833] (Chapter Three: The Archive): “Inside were receipts for rope, lamp oil, salt, nails, and two hundred yards of canvas.” _(extracted text)_
  - `S0007-P0002`[927:1010] (Chapter Three: The Archive): “No reply was filed with it, and Mara could not tell whether one had ever been sent.” _(extracted text)_
- False-positive notes: Each location is one sentence; 'group' identifies the run. Action vs reflection and voice matter.

### E-000015 · SYN02 · Supplementary participial phrase (VBG/VBN advcl, comma-separated)

- Count: **7** in 2/3 sections (S0004: 4, S0007: 3); rate 81.0185 per 10,000 eligible words.
- Rank 3 (score 6.433333, heuristic, not a confidence); selected for editorial review.
- Locations in evidence record: 7 of 7 (complete); representative instances below: 6.
  - `S0004-P0004`[54:75] (Chapter One: The Gate): “Turning to the window” _(extracted text)_
  - `S0004-P0005`[72:91] (Chapter One: The Gate): “Turning to the door” _(extracted text)_
  - `S0004-P0008`[113:147] (Chapter One: The Gate): “brushing the flour from his sleeve” _(extracted text)_
  - `S0004-P0009`[48:68] (Chapter One: The Gate): “Turning to the stove” _(extracted text)_
  - `S0007-P0002`[300:317] (Chapter Three: The Archive): “testing each rung” _(extracted text)_
  - `S0007-P0004`[57:97] (Chapter Three: The Archive): “filling the barrels and overflowing them” _(extracted text)_
- False-positive notes: Parser-derived candidate; parser errors possible, especially in dialogue and complex syntax.

### E-000019 · SYN03 · Coordinated triple (&gt;=3 conjuncts with and/or)

- Count: **4** in 3/3 sections (S0004: 1, S0005: 1, S0007: 2); rate 46.2963 per 10,000 eligible words.
- Rank 4 (score 5.721928, heuristic, not a confidence); selected for editorial review.
- Locations in evidence record: 4 of 4 (complete); representative instances below: 4.
  - `S0004-P0005`[35:70] (Chapter One: The Gate): “the lock, the window, and the stove” _(extracted text)_
  - `S0005-P0007`[3:76] (Chapter Two: The Ledger): “said "maybe the son" and shrugged, and the shrug said more than the words” _(extracted text)_
  - `S0007-P0002`[772:832] (Chapter Three: The Archive): “rope, lamp oil, salt, nails, and two hundred yards of canvas” _(extracted text)_
  - `S0007-P0002`[1825:1863] (Chapter Three: The Archive): “the shelves and the boxes and the dust” _(extracted text)_
- False-positive notes: Parser-derived candidate; parser errors possible, especially in dialogue and complex syntax.

### E-000006 · LEX01 · the smell of wet iron

- Count: **3** in 2/3 sections (S0004: 2, S0005: 1); rate 34.7222 per 10,000 eligible words.
- Rank 5 (score 4.833333, heuristic, not a confidence); selected for editorial review.
- Locations in evidence record: 3 of 3 (complete); representative instances below: 3.
  - `S0004-P0002`[73:94] (Chapter One: The Gate): “the smell of wet iron” _(extracted text)_
  - `S0004-P0008`[50:71] (Chapter One: The Gate): “The smell of wet iron” _(extracted text)_
  - `S0005-P0009`[119:140] (Chapter Two: The Ledger): “The smell of wet iron” _(extracted text)_

### E-000020 · SYN04 · Repeated sentence opener 'it'

- Count: **3** in 1/3 sections (S0005: 3); rate 34.7222 per 10,000 eligible words.
- Rank 6 (score 4.666667, heuristic, not a confidence); selected for editorial review.
- Locations in evidence record: 3 of 3 (complete); representative instances below: 3.
  - `S0005-P0009`[32:34] (Chapter Two: The Ledger): “It” _(extracted text)_
  - `S0005-P0010`[33:35] (Chapter Two: The Ledger): “It” _(extracted text)_
  - `S0005-P0010`[53:55] (Chapter Two: The Ledger): “It” _(extracted text)_
- False-positive notes: Burst = same first word in &gt;= 3 of 5 consecutive narration/mixed sentences in a section.

### E-000007 · LEX01 · turning to the

- Count: **3** in 1/3 sections (S0004: 3); rate 34.7222 per 10,000 eligible words.
- Rank 7 (score 4.416667, heuristic, not a confidence); selected for editorial review.
- Locations in evidence record: 3 of 3 (complete); representative instances below: 3.
  - `S0004-P0004`[54:68] (Chapter One: The Gate): “Turning to the” _(extracted text)_
  - `S0004-P0005`[72:86] (Chapter One: The Gate): “Turning to the” _(extracted text)_
  - `S0004-P0009`[48:62] (Chapter One: The Gate): “Turning to the” _(extracted text)_

## 4. Editorial interpretation and suggested actions

Model interpretation is advisory and was validated only for reference integrity (IDs, anchors, quotes), not for artistic validity. Every item awaits your disposition.

### F-2764f267cde75141 · SYN01 · severity medium (model judgement)

- `S0004-P0002`[0:27] (Chapter One: The Gate): “Before she reached the gate” _(extracted text)_
- `S0004-P0004`[0:23] (Chapter One: The Gate): “After the kettle boiled” _(extracted text)_
- `S0004-P0005`[0:21] (Chapter One: The Gate): “When the light failed” _(extracted text)_
- `S0004-P0009`[0:23] (Chapter One: The Gate): “After the ledger closed” _(extracted text)_
- `S0005-P0010`[0:18] (Chapter Two: The Ledger): “When the bell rang” _(extracted text)_
- `S0007-P0002`[1865:1887] (Chapter Three: The Archive): “When she finally stood” _(extracted text)_
- Evidence: E-000014 · packet `PK-001`
- **Reader impact (model):** The six temporal openings appear in close proximity within the same chapter and across adjacent chapters, creating a rhythmic pattern that may feel formulaic to the reader. While each clause marks a genuine event, the repeated use of “Before/After/When” as sentence starters can flatten the prose’s cadence and distract from the narrative flow.
- **Suggested action (model):** Vary sentence openings by combining some of the temporal clauses with the main action or by reordering them to break the pattern. For example, merge the first two into a single sentence: "Before she reached the gate, Mara stopped to listen; after the kettle boiled, she carried it to the bench."
- Illustrative minimal revision (optional, not applied): "Before she reached the gate, Mara stopped to listen; after the kettle boiled, she carried it to the bench."
- Uncertainty: The author may intentionally use these openings for a deliberate rhythmic effect; the decision to change depends on the desired pacing.
- Human disposition: **pending**

### F-80a15a97150a23ea · LEX01 · severity medium (model judgement)

- `S0004-P0002`[73:94] (Chapter One: The Gate): “the smell of wet iron” _(extracted text)_
- `S0004-P0008`[50:71] (Chapter One: The Gate): “The smell of wet iron” _(extracted text)_
- `S0005-P0009`[119:140] (Chapter Two: The Ledger): “The smell of wet iron” _(extracted text)_
- Evidence: E-000006 · packet `PK-002`
- **Reader impact (model):** The phrase “the smell of wet iron” appears three times within a short span, creating a repetitive texture that may distract readers and dilute the sensory impact of the setting. It does not serve as a named motif or essential terminology, so it is not justified as a deliberate callback.
- **Suggested action (model):** Vary the description of the scent in at least two of the occurrences to maintain sensory interest while preserving the overall atmosphere. For example, replace one instance with a synonym or a more evocative image such as “the iron‑tinged air” or “the damp metallic scent.”
- Illustrative minimal revision (optional, not applied): "The yard smelled of the smell of wet iron, and somewhere past the sheds a dog was barking at nothing." → "The yard smelled of wet iron, and somewhere past the sheds a dog was barking at nothing."
- Uncertainty: The repetition could be intentional to emphasize the oppressive atmosphere, but the current wording feels redundant.
- Human disposition: **pending**

### Protected / intentional features and abstentions (model)

- `PK-001`: No additional patterns beyond the identified temporal openings were detected in the provided evidence.
- `PK-003`: No concrete editorial issues detected in the supplied passages.
- `PK-004`: No evidence provided; passage contains no clear, concrete issues that warrant editorial intervention.

## 5. Not reviewed / limitations

- Promoted candidates not selected for review: 0.
- Non-promoted evidence (audit/cross-check only): 15 records in evidence.jsonl.
- Deferred in v0.1: semantic redundancy, character/voice consistency, continuity, developmental pacing (FUT01–FUT04).
- Parser-derived patterns can misfire on dialogue and complex syntax; dialogue is excluded from targeted syntax detectors.
- Packets not evaluated: 0; the model saw only the packets listed in findings.json, not the whole book.

## 6. Your decisions

Edit `dispositions.json` (status: pending/accept/modify/reject/intentional/defer), then run `manuscriptlab import-feedback <run>/dispositions.json --run <run>`. Nothing is applied to the EPUB.

