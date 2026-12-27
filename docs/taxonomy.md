# Editorial taxonomy and detector map (v0.1)

Durable rule IDs. Detectors produce **candidates**, not defects. "Promoted" = may be sent to the editorial model.
Machine-readable sources: `rules/fiction_rubric.json` (questions, exclusions, allowed actions, Humanizer mapping) and `rules/patterns.json` (regex rule matcher).

| Rule | Candidate issue | Detector(s) in v0.1 | Promoted | Scope |
|---|---|---|---|---|
| LEX01 | Repeated distinctive phrase | `LEX01-NGRAM` surface n-grams (n 2–5, count ≥ 3, content-word rule, nested suppression); `LEX01-LEMMA` lemma variants (audit only) | NGRAM yes | manuscript |
| LEX02 | Filler / intensifiers / generic transitions | `LEXP-INTENSIFIER`, `LEXP-FILLER`, `LEXP-TRANSITION` (regex) | yes (≥ 3 hits) | sentence |
| LEX03 | Limited vocabulary variation | MATTR, 100-token windows, stride 1, all eligible words | no (descriptive) | manuscript/section |
| SYN01 | Repeated temporal openings | `SYN01-TEMPORAL-OPENER`: advcl with `mark` ∈ {before, after, when, while, as, once, until, since, whenever} or WRB advmod `when`, subtree starting the sentence (also "as soon as …"); `LEXP-SUB-OPENER` regex cross-check | dependency yes; regex no | manuscript |
| SYN02 | Participial scaffolding | `SYN02-PARTICIPIAL`: VBG/VBN advcl without mark/subject/aux, comma-separated (initial or trailing); nested participials reported separately | yes | manuscript |
| SYN03 | Formulaic contrast / triples | `SYN03-NEG-CONTRAST` (neg/`n’t` + later `but`), `SYN03-TRIPLE` (≥ 3 conjuncts with and/or); `LEXP-NOT-BUT` regex (audit), `LEXP-NOT-IT-WAS` cross-sentence regex | yes (≥ 3) | manuscript |
| SYN04 | Repeated sentence openings | `SYN04-OPENER-BURST:<word>`: same first word in ≥ 3 of 5 consecutive narration/mixed sentences in a section | yes | section |
| SYN05 | Filter verbs | `SYN05-FILTER`: filter lemma with ccomp/xcomp and pronoun/proper-noun subject; `LEXP-FILTER-LEX` regex (audit) | dependency yes (≥ 3) | sentence |
| STY01 | Monotonous rhythm | `STY01-MONOTONY`: ≥ 6 consecutive narration sentences, same section, length CV ≤ 0.15 | yes | passage |
| STY02 | Punctuation habit | `LEXP-EM-DASH` (≥ 5 hits); punctuation rates in metrics | yes | manuscript |
| STY03 | Style shift | rolling windows (1,000 words, stride 500), robust z ≥ 3.5 vs own median; needs ≥ 5 complete windows | no (descriptive) | window |
| ED01 | Figurative overwriting | `LEXP-AS-IF`, `LEXP-LIKE-SIMILE`; control packets | yes (≥ 3) | sentence |
| ED02 | Overexplaining emotion | `LEXP-HESITATION`; control packets | yes (≥ 3) | paragraph |
| ED03 | Awkwardness / ambiguity | control packets only (model) | — | sentence |
| ED04 | Exposition / dialogue weakness | control packets only (model) | — | paragraph |
| FUT01–04 | Semantic redundancy, voice consistency, continuity, pacing | **deferred** (see backlog in SPEC §11) | — | — |

Severity (model judgement, not probability): low = minor style preference; medium = material recurring readability or voice issue; high = clear consequential confusion or meaning error supported by evidence.

## Humanizer mapping
Pinned `rules/humanizer/SKILL.md` (v2.5.1 Hermes port of blader/humanizer, SHA-256 `887d5e34…62b04`, MIT, © 2025 Siqi Chen). It is diagnostic reference data, not an agent and not a style policy. Mapped sections: 3 (LEX02, SYN02), 7 (LEX02), 9 (SYN03), 10 (SYN03), 11 (LEX01, LEX03), 14 (STY02), 23–24 (LEX02), 30 (ED01), 31 (STY01, ED03), 32 (ED03), 33 (SYN04, SYN01). Omitted sections and reasons are listed in `rules/fiction_rubric.json` (`omitted_sections`). Rewrite/tool instructions in the skill are overridden by the diagnostic-only system policy. Excerpts are capped at 2,400 characters per packet.

## Definitions
- **Eligible prose:** paragraph blocks in included spine sections; headings and scene breaks excluded.
- **Word:** spaCy token with ≥ 1 alphanumeric character (contractions split by the tokenizer).
- **Rates:** per 10,000 eligible words (evidence) or per 1,000 words (style punctuation); denominators always stated.
- **Dispersion (v0.1):** affected sections / eligible sections plus per-section counts. Not a sophisticated dispersion score.
- **Dependency fingerprint v1:** root POS + linear-order dependency labels of the root's children (punctuation omitted); lexicalized variant replaces mark/advmod/neg/cc labels with `label:lemma`.
