"""M3 suite labels for tests/fixtures/m3_suite.epub (original synthetic prose).

STATUS: drafted by Claude Code, then reviewed item by item by the owner (2027-01-01): every item was confirmed,
changed or added by the owner (OWNER_REVIEW below). Frozen as suite 0.2-m3-synthetic.

Each item is one issue or pattern group. A span is an exact phrase that occurs once in the whole
fixture; P("phrase") means the whole paragraph containing that phrase. Split is by chapter:
chapters 1-3 = dev, chapters 4-6 = holdout.

Owner-requested fields (2027-01-01): problem_scope (individual | local cluster | chapter-wide | cross-chapter | manuscript-wide) and
literary_function (distracting | neutral | purposeful | particularly effective | uncertain); an item may
carry secondary_rules, and a prediction of any of its rules counts as a match.
"""


def P(phrase: str) -> tuple[str, str]:
    return ("para", phrase)


# (gold_id, kind, rule_id, spans, expected_action, rationale)
DRAFT = [
    # ---- dev: Chapter One
    ("D01", "positive", "SYN01", ["When the ladder settled against the frame", "After she had wiped the pivots clean",
                                  "While Teodor held the lamp", "Before the quarter bell could try to strike"],
     "vary", "Four temporal-clause openers in four consecutive paragraphs: habitual scaffolding."),
    ("D02", "positive", "SYN05", ["She could see that", "She noticed that", "She felt that"],
     "cut", "Three filter verbs in one paragraph distance the point of view from what she finds."),
    ("D03", "negative", "SYN01", ["Before noon,"], "keep", "Prepositional phrase, not a temporal clause: detector near miss."),
    ("D04", "negative", "*", [P("Ada let him be.")], "keep", "Clean control paragraph."),
    ("D05", "positive", "ED02", ["He was angry because she had not"], "cut",
     "The slammed lamp and kicked ladder already show the anger; the explanation repeats it."),
    ("D06", "ambiguous", "LEX01", ["held the smell of hot oil", "the smell of hot oil on"], "author-decision",
     "Repeated sensory phrase across two chapters: could be a place motif or an echo."),
    ("D21", "positive", "ED05", ["and counted the teeth on the third wheel twice"], "cut",
     "Owner-added: performative precision (exact counting, done twice) that does no narrative work; reads as an "
     "AI-writing tic. ED05 is not in the current rubric, so every arm misses it until a rule covers it."),
    # ---- dev: Chapter Two
    ("D07", "positive", "ED04", [P("As you know, Ada")], "condense",
     "'As you know' exposition: Marguerite tells Ada family history Ada already knows."),
    ("D08", "positive", "LEX02", [P("Marguerite just looked at her.")], "cut",
     "Narration stacks just / actually / basically / really / a little bit / just in two sentences."),
    ("D09", "negative", "LEX02", [P("I really don")], "keep", "Single 'really' in dialogue: the speaker's emphasis."),
    ("D10", "positive", "SYN03", ["It wasn\u2019t the pin that worried her. It was the arbor.",
                                  "It wasn\u2019t the inspector that worried her. It was the date on the letter."],
     "vary", "The same 'It wasn't X. It was Y.' contrast twice in one chapter: formulaic."),
    ("D11", "negative", "SYN03", ["It wasn\u2019t for Osric; it was for Olwen Venn"], "keep",
     "Real factual contrast: the parcel is for a different person."),
    ("D12", "positive", "ED03", [P("The letter that the inspector who")], "clarify",
     "Doubly nested relative clause; the reader has to untangle who wrote what."),
    ("D13", "negative", "*", [P("Will you open it here?"), P("At home,")], "keep", "Clean dialogue exchange."),
    # ---- dev: Chapter Three
    ("D14", "positive", "SYN02", ["Setting the bundle on the bench", "Lifting the crutch to the light", "Turning the pin between two fingers"],
     "vary", "Three participial openers in three consecutive sentences."),
    ("D15", "positive", "STY02", [P("She needed a new pin")], "vary", "Five em dashes in one sentence."),
    ("D16", "positive", "ED01", [P("The gears lay across the bench")], "condense",
     "Three stacked similes escalating into an overwritten image."),
    ("D17", "negative", "ED01", [P("The cat, Button, slept")], "keep", "One plain, apt simile."),
    ("D18", "ambiguous", "SYN04", [P("She filed. She measured.")], "author-decision",
     "Four 'She' openers: could be deliberate staccato for repetitive work, or monotony."),
    ("D19", "positive", "STY01", [P("The shop was quiet after dark.")], "vary", "Seven consecutive short declaratives of near-equal length."),
    ("D20", "negative", "LEX01", [P("The escapement was the part that mattered.")], "keep",
     "'escapement' repeated as the essential technical term, not a stylistic echo."),
    # ---- holdout: Chapter Four
    ("H01", "positive", "SYN01", ["As the first carts rolled in", "Once she reached the tower stair", "Until the council met at ten"],
     "vary", "Three temporal-clause openers in three consecutive paragraphs."),
    ("H02", "positive", "LEX01", ["gave her a thin smile", "a thin smile for everyone", "ran past with a thin smile",
                                  "gave them both a thin smile"], "vary", "'a thin smile' four times over two chapters, for different characters."),
    ("H03", "negative", "LEX01", [P("On the north face, above the dial")], "keep",
     "'the brass hare' is a named object and motif that pays off in chapter six."),
    ("H04", "positive", "ED02", ["She was delighted, full of happiness and relief"], "cut",
     "Laughing and clapping already show delight; the sentence explains it three more times."),
    ("H05", "negative", "*", [P("Thursday came in bright and cold.")], "keep", "Clean control paragraph."),
    ("H06", "ambiguous", "SYN03", [P("We fit it, we wind it, we leave it")], "author-decision",
     "Triple in a character's speech: may be Osric's voice or a formula."),
    ("H07", "positive", "SYN05", ["Ada heard the council bell", "She watched the councillors", "She realized that"],
     "cut", "Three filter verbs in one paragraph."),
    # ---- holdout: Chapter Five
    ("H08", "positive", "ED01", [P("By afternoon the sky had gone")], "condense",
     "Four stacked comparisons for one sky; the images compete."),
    ("H09", "negative", "SYN05", [P("Then, in the middle of all that noise")], "keep",
     "'heard the clock stop' - the perception is the event; a filter verb is right here."),
    ("H10", "positive", "LEX02", [P("Suddenly the wind turned.")], "cut", "'Suddenly' three times in two sentences."),
    ("H11", "positive", "ED03", [P("Osric told Teodor that he had dropped")], "clarify",
     "Ambiguous 'he': unclear who dropped the pin and who must find it."),
    ("H12", "negative", "*", [P("Silence. Then the rain.")], "keep", "Deliberate fragment paragraph."),
    ("H13", "positive", "STY02", [P("They searched the boards by lamplight")], "vary", "Five semicolons in one sentence."),
    ("H14", "ambiguous", "ED04", [P("A pin is only as good as the hole")], "author-decision",
     "Osric's lecture may be character (he says it every time) or unneeded explanation."),
    # ---- holdout: Chapter Six
    ("H15", "positive", "SYN02", ["Wiping her hands on her apron", "Climbing back to the hatch", "Reaching for the pin"],
     "vary", "Three participial openers in three consecutive sentences."),
    ("H16", "positive", "SYN04", [P("Then she wound the going train.")], "vary", "Four 'Then' openers in a row."),
    ("H17", "negative", "SYN01", ["When the minute hand moved"], "keep", "A single temporal opener, not a cluster."),
    ("H18", "positive", "STY01", [P("The hand crept up toward the twelve.")], "vary",
     "Seven consecutive short declaratives of near-equal length."),
    ("H19", "ambiguous", "LEX01", ["Nobody in the square was looking at the tower yet.", "Nobody in the square was looking at the tower now."],
     "author-decision", "Chapter-four line echoed in chapter six: deliberate callback or repetition."),
    ("H20", "negative", "SYN03", [P("Not tomorrow,")], "keep", "'Not tomorrow. Not next week. Now.' is Ada's speech with real intent."),
    # ---- owner-added holdout items
    ("H21", "positive", "CONT01", ["Nobody in the square was looking at the tower yet.", "people kept glancing up at the stopped hands",
                                   "and they were watching for it now"], "clarify",
     "Owner-added: who is watching the tower? Earlier in the chapter people glance up and children watch for the hare, then "
     "'nobody ... was looking at the tower yet'. Clarify whether attention has shifted rather than assuming a definite contradiction."),
    ("H22", "ambiguous", "ED06", ["Teodor searched his own pockets twice"], "investigate",
     "Owner-added, pending comparison with D21: checking one's pockets twice is believable behaviour; promote to a real problem "
     "only if, with D21, it shows an unnecessary recurring behavioural tic. Distinct from H13's punctuation issue."),
]

# Rules used in gold labels that the current rubric does not implement. Recall on these is reported
# separately from recall on implemented rules (owner request, 2027-01-01).
UNSUPPORTED_RULES = {"ED05": "performative precision", "ED06": "repeated behavioural gesture", "CONT01": "narrative continuity"}

# Draft (problem_scope, literary_function) per item; confirmed or changed by the owner in OWNER_REVIEW["annotations"].
ANNOT = {
    "D01": ("local cluster", "distracting"), "D02": ("local cluster", "distracting"), "D03": ("individual", "neutral"),
    "D04": ("individual", "neutral"), "D05": ("individual", "distracting"), "D06": ("manuscript-wide", "uncertain"),
    "D07": ("individual", "distracting"), "D08": ("local cluster", "distracting"), "D09": ("individual", "purposeful"),
    "D10": ("local cluster", "distracting"), "D11": ("individual", "purposeful"), "D12": ("individual", "distracting"),
    "D13": ("individual", "particularly effective"), "D14": ("local cluster", "distracting"), "D15": ("local cluster", "distracting"),
    "D16": ("individual", "distracting"), "D17": ("individual", "purposeful"), "D18": ("local cluster", "uncertain"),
    "D19": ("local cluster", "distracting"), "D20": ("manuscript-wide", "purposeful"), "D21": ("individual", "distracting"),
    "H01": ("local cluster", "distracting"), "H02": ("manuscript-wide", "distracting"), "H03": ("manuscript-wide", "purposeful"),
    "H04": ("individual", "distracting"), "H05": ("individual", "neutral"), "H06": ("individual", "uncertain"),
    "H07": ("local cluster", "distracting"), "H08": ("individual", "distracting"), "H09": ("individual", "particularly effective"),
    "H10": ("local cluster", "distracting"), "H11": ("individual", "distracting"), "H12": ("individual", "purposeful"),
    "H13": ("local cluster", "distracting"), "H14": ("individual", "uncertain"), "H15": ("local cluster", "distracting"),
    "H16": ("local cluster", "distracting"), "H17": ("individual", "neutral"), "H18": ("local cluster", "distracting"),
    "H19": ("manuscript-wide", "uncertain"), "H20": ("individual", "purposeful"),
    "H21": ("chapter-wide", "distracting"), "H22": ("cross-chapter", "uncertain"),
}

# Owner decisions, filled in during review: gold_id -> {"decision": "confirm"|"change", ...changed fields, "note": str}
OWNER_REVIEW: dict[str, dict] = {
    "D01": {"decision": "confirm", "annotations": "confirm"},
    "D02": {"decision": "confirm", "annotations": "confirm"},
    "D03": {"decision": "confirm", "annotations": "confirm"},
    "D04": {"decision": "confirm", "annotations": "confirm"},
    "D05": {"decision": "confirm", "annotations": "confirm"},
    "D06": {"decision": "confirm", "annotations": "confirm"},
    "D07": {"decision": "change", "annotations": "confirm", "note": "owner wording", "rationale":
            "Dialogue delivers background the characters presumably already know. Preserve the council's expectations and relevant history."},
    "D08": {"decision": "change", "annotations": "confirm", "expected_action": "condense", "secondary_rules": ["ED02"], "rationale":
            "Excessive qualification weakens the emotional moment. Secondary: even without the filler, the narrator explains "
            "Marguerite's kindness and Ada's reaction instead of conveying them through the interaction."},
    "D09": {"decision": "change", "note": "owner wording", "annotations": {"literary_function": "purposeful"}, "rationale":
            "'Really' communicates Ada's frustration and emphasis; it serves a legitimate purpose in dialogue."},
    "D10": {"decision": "change", "note": "cumulative pattern: three negative-positive contrasts in the chapter (with D11); "
            "revise selectively - keep D11 and whichever of the other two is strongest", "annotations": {"problem_scope": "local cluster", "literary_function": "distracting"},
            "rationale": "Repeated negative-positive construction creates a recognizable rhythmic pattern. Revise selectively, not universally. "
                         "Tests whether the system tells a cumulative pattern from a defensible single use."},
    "D11": {"decision": "change", "note": "owner wording", "annotations": {"literary_function": "purposeful"}, "rationale":
            "The contrast communicates a factual distinction needed to understand the parcel."},
    "D12": {"decision": "change", "annotations": "confirm", "note": "owner wording", "rationale":
            "Nested relative clauses increase the reader's cognitive workload unnecessarily."},
    "D13": {"decision": "change", "note": "owner: effective characterization through implication - voice, emotional subtext, a concrete "
            "domestic detail and a sense of hesitation, without explaining Ada's state", "annotations": {"literary_function": "particularly effective"},
            "rationale": "Natural, economical dialogue. The kettle adds characterization and implies Ada wants time and privacy."},
    "D21": {"decision": "owner-added", "annotations": "confirm", "note": "owner flagged 'counted the teeth on the third wheel twice' as an AI tic to eliminate"},
    "D14": {"decision": "confirm", "annotations": "confirm"},
    "D15": {"decision": "confirm", "annotations": "confirm"},
    "D16": {"decision": "confirm", "annotations": "confirm"},
    "D17": {"decision": "confirm", "annotations": "confirm"},
    "D18": {"decision": "change", "kind": "negative", "expected_action": "keep",
            "annotations": {"problem_scope": "local cluster", "literary_function": "purposeful"},
            "rationale": "The staccato rhythm reinforces Ada's methodical, repetitive work. The longer final sentence breaks the established cadence effectively."},
    "D19": {"decision": "change", "secondary_rules": ["SYN04"], "annotations": "confirm",
            "rationale": "All seven sentences begin with 'The' (repeated openers, secondary). Preserve the quiet atmosphere while varying the delivery."},
    "D20": {"decision": "change", "annotations": {"problem_scope": "local cluster", "literary_function": "purposeful"},
            "rationale": "The technical term provides precision and rhetorical emphasis. Manuscript-wide scope would need evidence beyond this excerpt."},
    "H01": {"decision": "confirm", "annotations": "confirm"},
    "H02": {"decision": "confirm", "annotations": "confirm"},
    "H03": {"decision": "confirm", "annotations": "confirm"},
    "H04": {"decision": "confirm", "annotations": "confirm"},
    "H05": {"decision": "confirm", "annotations": "confirm"},
    "H06": {"decision": "change", "kind": "negative", "expected_action": "keep",
            "annotations": {"problem_scope": "individual", "literary_function": "purposeful"},
            "rationale": "The three-part construction reinforces Osric's pragmatic, impatient voice. The repetition serves his characterization."},
    "H07": {"decision": "change", "expected_action": "vary", "note": "vary selectively", "annotations": "confirm",
            "rationale": "Reduce unnecessary perceptual filtering, but preserve Ada's realization if it marks a meaningful change in her understanding."},
    "H08": {"decision": "change", "annotations": "confirm",
            "rationale": "Four competing comparisons describe the sky, followed by a fifth describing the rain. Preserve the strongest imagery."},
    "H09": {"decision": "confirm", "annotations": "confirm"},
    "H10": {"decision": "confirm", "annotations": "confirm"},
    "H11": {"decision": "confirm", "annotations": "confirm"},
    "H12": {"decision": "change", "annotations": {"problem_scope": "individual", "literary_function": "particularly effective"},
            "rationale": "The fragments create an abrupt rhythmic contrast with the preceding storm sequence."},
    "H13": {"decision": "confirm", "annotations": "confirm"},
    "H14": {"decision": "change", "kind": "negative", "expected_action": "keep",
            "annotations": {"problem_scope": "individual", "literary_function": "purposeful"},
            "rationale": "Osric's repeated aphorism and technical lecture establish his personality, experience and habitual behaviour: "
                         "characterization through dialogue rather than mere exposition."},
    "H21": {"decision": "owner-added", "annotations": "confirm"},
    "H22": {"decision": "owner-added", "annotations": "confirm", "note": "pending comparison with D21; promote if a recurring tic is established"},
    "H15": {"decision": "change", "annotations": "confirm",
            "rationale": "Three consecutive participial openers create a predictable grammatical rhythm."},
    "H16": {"decision": "change", "kind": "negative", "expected_action": "keep",
            "annotations": {"problem_scope": "local cluster", "literary_function": "purposeful"},
            "rationale": "The repeated 'Then' establishes a procedural rhythm that culminates in 'Then there was nothing left to wind.'"},
    "H17": {"decision": "change", "annotations": {"problem_scope": "individual", "literary_function": "purposeful"},
            "rationale": "The temporal opener marks the transition from mechanical work to collective anticipation."},
    "H18": {"decision": "change", "kind": "negative", "expected_action": "keep",
            "annotations": {"problem_scope": "local cluster", "literary_function": "particularly effective"},
            "note": "key negative control: same statistical profile as D19 (uniform sentence length), different editorial judgment",
            "rationale": "The measured cadence mirrors the clock's movement, directing attention from the mechanism to the waiting crowd. "
                         "The final sentence delivers the payoff."},
    "H19": {"decision": "change", "kind": "negative", "expected_action": "keep",
            "annotations": {"problem_scope": "cross-chapter", "literary_function": "purposeful"},
            "note": "continuity concern moved to H21, scored independently",
            "rationale": "With the whole callback visible, the repeated construction redirects attention from the broken clock to the "
                         "restored brass hare. Preserve the echo."},
    "H20": {"decision": "change", "annotations": "confirm",
            "rationale": "The contrast, fragments and repetition communicate Ada's determination and assertiveness."},
}
