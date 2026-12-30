# Editorial taxonomy and detector map (v0.1 + quality iteration 1)

Durable rule IDs. Detectors produce **candidates**, not defects. "Promoted" = may be sent to the editorial model.
Machine-readable sources: `rules/fiction_rubric.json` (questions, exclusions, allowed actions, Humanizer mapping) and `rules/patterns.json` (regex rule matcher).

| Rule | Candidate issue | Detector(s) in v0.1 | Promoted | Scope |
|---|---|---|---|---|
| LEX01 | Repeated distinctive phrase | `LEX01-NGRAM` surface n-grams (n 2–5, count ≥ 3, content-word rule, nested suppression); **`LEX01-FAMILY`**: n-grams whose occurrences overlap (≥ 50 % of the smaller one's occurrences) are merged into one family with merged spans; members stay as unpromoted `LEX01-NGRAM` records with their original counts; **`LEX01-LOCAL-ECHO`**: same content lemma ≥ 3 times within 5 sentences of one section (narration; names, light words, speech verbs excluded); `LEX01-LEMMA` lemma variants (audit only) | NGRAM (non-family), FAMILY, LOCAL-ECHO yes | manuscript / passage |
| LEX02 | Filler / intensifiers / generic transitions | `LEXP-INTENSIFIER`, `LEXP-FILLER`, `LEXP-TRANSITION` (regex) | yes (≥ 3 hits) | sentence |
| LEX03 | Limited vocabulary variation | MATTR, 100-token windows, stride 1, all eligible words | no (descriptive) | manuscript/section |
| SYN01 | Repeated temporal openings | `SYN01-TEMPORAL-OPENER`: advcl with `mark` ∈ {before, after, when, while, as, once, until, since, whenever} or WRB advmod `when`, subtree starting the sentence (also "as soon as …"); **`SYN01-TEMPORAL-TRAILING`** (same clause after the main clause; measured, not promoted); **`SYN01-ANTICIPATORY`**: before/until + had/'d (+ even/barely/…) + past form, "barely/hardly … before/when", "no sooner … than", "by the time … had/'d" (variants counted); `LEXP-SUB-OPENER` regex cross-check | OPENER, ANTICIPATORY yes; TRAILING, regex no | manuscript |
| SYN02 | Participial scaffolding | `SYN02-PARTICIPIAL` (umbrella, v0.1 definition, measured only): VBG/VBN advcl without mark/subject/aux, comma-separated; families: **`SYN02-VBG-INITIAL`**, **`SYN02-VBG-TRAILING`**, **`SYN02-VBN`**, **`SYN02-PERFECT`** ("Having finished …"), **`SYN02-ADJ-INITIAL`** ("Tired, cold, and hungry, …") | families yes | manuscript |
| SYN03 | Formulaic contrast / triples | `SYN03-NEG-CONTRAST` (neg/`n’t` + later `but`); `SYN03-TRIPLE` umbrella (≥ 3 conjuncts with and/or; measured only) split into **`SYN03-TRIPLE-ACTIONS`** (all verb conjuncts; ranked ×0.5), **`SYN03-TRIPLE-LIST`** (nominal/mixed), **`SYN03-TRIPLE-RHETORICAL`** (short adjective/adverb conjuncts ≤ 3 words); `LEXP-NOT-BUT` regex (audit), `LEXP-NOT-IT-WAS` | yes (≥ 3) | manuscript |
| SYN04 | Repeated sentence openings | `SYN04-OPENER-BURST:<word>`: same first word in ≥ 3 of 5 consecutive narration/mixed sentences in a section; pronoun / article / name openers ranked down (×0.3–0.4) | yes | section |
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

## Quality iteration 1 additions (2026-12-27)

**Ranking categories** (`rules/lexical_categories.json`, `ranking.category_weights`): ordinary phrases are ranked down, never deleted.
`dialogue_tag` (speech verb + pronoun/name, ×0.3), `character_name` (×0.3), `grammatical_common` (content words only light verbs,
relational nouns or light adverbs, ×0.35), `story_term` (1–2 noun content words, or a configured `lexical.story_terms` entry, ×0.5),
`pronoun_opener` ×0.3, `article_opener` ×0.4, `name_opener` ×0.3, `sequential_actions` ×0.5, `sparse_scattered` ×0.3 (a rule in `ranking.sparse_rules`, default LEX02, below `ranking.sparse_max_rate` 0.5 per 1,000 words with no local cluster; D51). With `ranking.select_downweighted: false`
(default) down-ranked records stay promoted and listed but do not take per-rule review slots. Names the tagger misses can be
added in a private config override (`lexical.character_names`).

**Per-record measurements:** `section_density` (occurrences per 1,000 eligible words per chapter; peaks ≥ 2× overall) and
`local_clusters` (rolling windows of `clustering.sentence_window` sentences / `paragraph_window` paragraphs, ≥ `min_occurrences`).

**Packets (prompt-0.2.0; the experimental keep-action variant prompt-0.2.1-ka adds a required finding `action`, D53–D54):** excerpts of complete sentences (matching sentence ± 1 adjacent sentence in the same section; short
paragraphs ≤ 80 words whole), occurrences labelled `concentrated` / `possibly_intentional` / `typical`; anchors must lie inside
`supplied_spans`.

**Report:** prose profile (sentence-length distribution, by-label lengths, dialogue/narration shares, MATTR overall and per chapter,
per-chapter table), family members, densities, local clusters, and each instance shown inside its full sentence.
