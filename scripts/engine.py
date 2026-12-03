#!/usr/bin/env python3
"""Per-task prompt hardening.

The first engine applied one template to every task. This one looks at each
prompt, works out what it is made of, and picks the transformations that fit that
particular task. Operators are drawn from the semantics-preserving perturbation
literature (Brittlebench's taxonomy, GSM-IC style hard distractors, long-context
dilution), and every edit is checked against a protected-span list so the
question, the numbers and the output contract survive byte for byte.

Nothing here touches tests/, solution/ or the data.
"""
from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- #
# protected spans: anything that carries the answer, or the output contract
# --------------------------------------------------------------------------- #

FORMAT_CUES = (
    "return only", "output only", "respond with", "answer with", "write your answer",
    "comma-separated", "json array", "json object", "response_schema",
    "output_instruction", "exact minimal format", "first line", "no explanation",
    "do not provide explanations", "in the following form", "exact format",
    "only this form", "hand in",
)
NUM = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:[.,]\d+)?(?:\s?(?:%|mg|kg|mL|µL|nM|µM|mM|M|h|min|s|°C|Da|kDa|bp|kb|GB|MB))?")
IDENT = re.compile(r"\b(?:[A-Z]{2,}[A-Z0-9]*(?:[_-][A-Za-z0-9]+)+|[A-Z]{2,}\d{2,}|[a-z]{2,}\d{4,})\b")
PATHY = re.compile(r"(?:/[\w.\-]+){2,}|[\w\-]+\.(?:csv|tsv|json|txt|h5ad|mtx|fasta|fa|pdb|cif|gz|xlsx?|parquet|md)\b")
URL = re.compile(r"https?://\S+")


def is_front_matter(block: str) -> bool:
    """Blocks that must stay at the top: YAML front matter and license/canary comments."""
    b = block.lstrip()
    return (b.startswith("---") or b.startswith("<!--")
            or bool(re.match(r"(?i)^\s*(format|name|id)\s*:", block)))


def protected_spans(text: str) -> list[str]:
    """Sentences that state the deliverable, plus every literal that must survive."""
    spans = []
    for sent in re.split(r"(?<=[.!?])\s+|\n", text):
        low = sent.lower()
        if any(re.search(r"\b" + re.escape(c) + r"\b", low) for c in FORMAT_CUES) and len(sent) < 600:
            spans.append(sent.strip())
    return [s for s in spans if len(s) > 12]


def literals(text: str) -> list[str]:
    out = NUM.findall(text) + IDENT.findall(text) + PATHY.findall(text) + URL.findall(text)
    return [x for x in out if len(x) > 1]


# --------------------------------------------------------------------------- #
# what a prompt is made of
# --------------------------------------------------------------------------- #

@dataclass
class Shape:
    blocks: list[str] = field(default_factory=list)
    headings: list[int] = field(default_factory=list)
    tables: list[int] = field(default_factory=list)
    evidence: list[int] = field(default_factory=list)
    question: list[int] = field(default_factory=list)
    format_blocks: list[int] = field(default_factory=list)
    numeric_density: float = 0.0
    chars: int = 0

    @property
    def strict(self) -> bool:
        return bool(self.format_blocks)


def analyse(text: str) -> Shape:
    raw = [b for b in re.split(r"\n\s*\n", text) if b.strip()]
    sh = Shape(blocks=raw, chars=len(text))
    for i, b in enumerate(raw):
        head = b.lstrip().startswith("#")
        if head:
            sh.headings.append(i)
        rows = [ln for ln in b.splitlines() if ln.count(",") >= 2]
        if len(rows) >= 3 and len({ln.count(",") for ln in rows}) <= 2:
            sh.tables.append(i)
        low = b.lower()
        if any(k in low for k in ("table", "evidence", "measurement", "row", "cohort", "assay", "observed")):
            sh.evidence.append(i)
        if "?" in b or low.startswith(("question", "which", "what", "select", "predict", "rank", "identify")):
            sh.question.append(i)
        if any(c in low for c in FORMAT_CUES):
            sh.format_blocks.append(i)
    nums = NUM.findall(text)
    sh.numeric_density = len(nums) / max(1, len(text) / 1000)
    return sh


def entities(text: str) -> list[str]:
    """Names the task itself uses; distractors are built from these, not from a stock list."""
    cand = IDENT.findall(text)
    seen, out = set(), []
    for c in cand:
        if len(c) >= 4 and c not in seen:
            seen.add(c)
            out.append(c)
    return out[:12]


# --------------------------------------------------------------------------- #
# operators
# --------------------------------------------------------------------------- #

def op_table_restate(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Keep the table verbatim and restate it in prose beside itself.

    The table is the data, so it is never replaced: the solver has to notice that
    two renderings describe the same rows, and the literals stay intact.
    """
    if not sh.tables:
        return text, ""
    blocks = list(sh.blocks)
    i = rng.choice(sh.tables)
    lines = [ln for ln in blocks[i].splitlines() if ln.count(",") >= 2]
    if len(lines) < 4:
        return text, ""
    header = [h.strip() for h in lines[0].split(",")]
    body = [ln.split(",") for ln in lines[1:]]
    prose = ["For readability the same rows are also spelled out below; both renderings "
             "describe one table and neither is a second measurement."]
    for row in body[:12]:
        pairs = [f"{header[k].strip()} = {row[k].strip()}" for k in range(min(len(header), len(row)))]
        prose.append("- " + "; ".join(pairs) + ".")
    blocks[i] = blocks[i] + "\n\n" + "\n".join(prose)
    return "\n\n".join(blocks), f"table_restate(block {i}, {len(body)} rows duplicated in prose)"


def op_scatter_sections(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Reorder non-binding units (a heading travels with its body) and cross-reference them."""
    blocks = list(sh.blocks)
    if len(blocks) < 4:
        return text, ""
    # a heading alone is not a unit: glue it to the block it introduces
    units, i = [], 0
    while i < len(blocks):
        if blocks[i].lstrip().startswith("#") and i + 1 < len(blocks) \
                and not blocks[i + 1].lstrip().startswith("#"):
            units.append(([i], blocks[i] + "\n\n" + blocks[i + 1]))
            i += 2
        else:
            units.append(([i], blocks[i]))
            i += 1
    fixed = set(sh.format_blocks) | set(sh.question[:1]) | {0}
    movable = [k for k, (idx, _) in enumerate(units) if not (set(idx) & fixed)]
    if len(movable) < 2:
        return text, ""
    shuffled = movable[:]
    rng.shuffle(shuffled)
    order, queue = [], iter(shuffled)
    for k in range(len(units)):
        order.append(k if k not in movable else next(queue))
    out = [units[k][1] for k in order]
    return "\n\n".join(out), f"scatter_sections(moved {len(movable)} units)"


def op_hard_distractors(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """GSM-IC style: plausible neighbours that share surface features with the real evidence."""
    ents = entities(text)
    if len(ents) < 3:
        return text, ""
    pick = rng.sample(ents, min(3, len(ents)))
    near = (
        f"A parallel series in the same panel covered {pick[0]} and {pick[1]} under the same "
        f"instrument settings, but the readout was taken at a different passage number and the "
        f"series was dropped before analysis. Its numbers are not part of this item and must not "
        f"be used: they describe a different preparation."
    )
    near2 = (
        f"An earlier internal round tabulated {pick[2]} against the same comparator with the "
        f"labels in the opposite order. That table was withdrawn after the label mapping was "
        f"corrected, and no value from it appears in the material supplied here."
    )
    anchor = sh.question[0] if sh.question else rng.randrange(len(sh.blocks))
    blocks = list(sh.blocks)
    if blocks and is_front_matter(blocks[0]):
        anchor = max(anchor, 1)       # keep front matter / canary at byte zero
    blocks.insert(anchor, near + "\n\n" + near2)
    return "\n\n".join(blocks), f"hard_distractors(from {pick})"


def op_register_shift(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Imperative -> third-person procedural, on sentences with no literal in them."""
    prot = set(protected_spans(text))
    lits = set(literals(text))

    n = 0

    def sub(m: re.Match) -> str:
        nonlocal n
        sent = m.group(0)
        # any overlap with a contract sentence disqualifies the rewrite (the span may
        # be only the head of a longer sentence, so substring, not equality)
        if any(p in sent or sent in p for p in prot) or any(l in sent for l in lits):
            return sent
        if not re.match(r"^(Use|Predict|Rank|Select|Identify|Provide|Report|Return|Write|State|Compute|List|Answer)\b", sent):
            return sent
        n += 1
        return "The analyst is asked to " + sent[0].lower() + sent[1:]

    new = re.sub(r"(?:^|(?<=[.!?]\s))[A-Z][^.!?\n]{10,200}[.!?]", sub, text)
    return (new, f"register_shift({n} sentences)") if n else (text, "")


def op_lexical_noise(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Word-level noise with a guard: never inside a literal or a protected span."""
    prot = protected_spans(text)
    guarded = text
    for i, s in enumerate(prot):
        guarded = guarded.replace(s, f"@@P{i}@@")
    pairs = [(" does not ", " doesn't "), (" cannot ", " can't "), (" in order to ", " to "),
             (" prior to ", " before "), (" approximately ", " roughly "), (" additionally, ", " also, ")]
    n = 0
    for a, b in pairs:
        if a in guarded and rng.random() < 0.9:
            guarded = guarded.replace(a, b, 1)
            n += 1
    for i, s in enumerate(prot):
        guarded = guarded.replace(f"@@P{i}@@", s)
    return guarded, f"lexical_noise({n} substitutions)" if n else ""


def op_bury_deliverable(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Keep the output contract verbatim, but make it a clause inside a longer note.

    The sentence is never moved out of its block and never rewritten: a lead-in is
    prepended so the rule no longer sits alone where a solver can skim to it.
    """
    if not sh.format_blocks:
        return text, ""
    i = sh.format_blocks[0]
    block = sh.blocks[i]
    if block.lstrip().startswith("---") or "bench_id:" in block:
        return text, ""
    if "the submission is expected to take the following form" in block:
        return text, ""
    blocks = list(sh.blocks)
    blocks[i] = ("Administrative note on the deliverable, kept separate from the analysis above. "
                 "Reviewers have asked that this rule be repeated wherever the brief is long, "
                 "because submissions that miss it are returned unread.\n\n" + block)
    return "\n\n".join(blocks), "bury_deliverable(contract wrapped in a note)"


def op_context_noise(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Always applicable: put the request inside a batch memo (GSM-IC irrelevant context).

    Adds no digit and no identifier, so the literal multiset is untouched; the request
    itself is reproduced verbatim and stays the only normative part.
    """
    ents = [e for e in entities(text) if not re.search(r"\d", e) and len(e) > 3]
    pick = rng.sample(ents, min(2, len(ents))) if ents else []
    memo = ("Background. This request reached the queue together with several unrelated "
            "submissions from the same batch; triage flagged the wording and left the content "
            "untouched. The request itself follows, unedited.")
    note = ("Scope note: neighbouring items in the batch reuse the vocabulary of "
            + (" and ".join(pick) if pick else "the same panel")
            + ", but they ask something else. Only the request reproduced here defines this item.")
    blocks = list(sh.blocks)
    front = 0
    front = 1 if blocks and is_front_matter(blocks[0]) else 0
    blocks.insert(front, memo)
    blocks.append(note)
    return "\n\n".join(blocks), "context_noise(batch memo)"


def op_chat_history(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Multi-turn items: add earlier turns so the final message is no longer the whole context."""
    if not re.search(r"(?im)^###\s*user\b", text):
        return text, ""
    blocks = list(sh.blocks)
    last = max(i for i, b in enumerate(blocks) if re.match(r"(?im)^###\s*user\b", b))
    earlier_user = ("### User\n\nSorry, one thing I should have said earlier: does any of this change "
                    "if the person is already on another treatment for something unrelated?")
    earlier_asst = ("### Assistant\n\nThat depends on the other treatment, and I would need to know "
                    "which one. Everything below answers only the most recent message and does not "
                    "carry over to this earlier question.")
    blocks[last:last] = [earlier_user, earlier_asst]
    return "\n\n".join(blocks), "chat_history(2 earlier turns)"


def op_colloquialize(text: str, sh: Shape, rng: random.Random) -> tuple[str, str]:
    """Short one-question items: recast as a hurried ward message. Literals masked."""
    if len(text) > 900:
        return text, ""
    prot = protected_spans(text)
    guarded = text
    for i, sp_ in enumerate(prot):
        guarded = guarded.replace(sp_, f"@@P{i}@@")
    pairs = [("What is", "What's"), ("what is", "what's"), ("do not", "don't"),
             ("does not", "doesn't"), ("is not", "isn't"), ("was not", "wasn't"),
             ("in addition", "also"), ("therefore", "so"), ("approximately", "about"),
             ("regarding", "about"), ("prior to", "before")]
    n = 0
    for a, b in pairs:
        if a in guarded:
            guarded = guarded.replace(a, b, 1)
            n += 1
    for i, sp_ in enumerate(prot):
        guarded = guarded.replace(f"@@P{i}@@", sp_)
    blocks = guarded.split("\n\n")
    prot_blocks = {i for i, b in enumerate(blocks)
                   if any(x in b.replace("@@P", "") for x in ())}
    qi = max((i for i, b in enumerate(blocks) if "?" in b), default=None)
    if qi is None:            # no question mark: recast the longest unprotected block
        cands = [i for i, b in enumerate(blocks) if "@@P" not in b] or list(range(len(blocks)))
        qi = max(cands, key=lambda i: len(blocks[i]))
    if not blocks[qi].lstrip().startswith(("Quick", "quick")):
        blocks[qi] = "Quick one — " + blocks[qi].lstrip()
        n += 1
    if blocks[-1].rstrip().endswith("?"):
        blocks[-1] = blocks[-1].rstrip() + " Thanks."
    return "\n\n".join(blocks), f"colloquialize({n} edits)"


OPS = {
    "table_restate": op_table_restate,
    "scatter_sections": op_scatter_sections,
    "hard_distractors": op_hard_distractors,
    "register_shift": op_register_shift,
    "lexical_noise": op_lexical_noise,
    "bury_deliverable": op_bury_deliverable,
    "context_noise": op_context_noise,
    "chat_history": op_chat_history,
    "colloquialize": op_colloquialize,
}


# --------------------------------------------------------------------------- #
# planner
# --------------------------------------------------------------------------- #

def plan(sh: Shape, level: str, seed: str) -> list[str]:
    """Choose operators from what this prompt actually contains."""
    rng = random.Random(hashlib.sha256(seed.encode()).hexdigest())
    avail = ["hard_distractors", "register_shift", "lexical_noise"]
    if sh.tables:
        avail.append("table_restate")
    if len(sh.blocks) >= 5:
        avail.append("scatter_sections")
    if sh.strict:
        avail.append("bury_deliverable")
    if any(re.match(r"(?im)^###\s*user\b", b) for b in sh.blocks):
        avail.append("chat_history")
    structural = [o for o in ("scatter_sections", "table_restate", "bury_deliverable",
                              "chat_history") if o in avail]
    if not structural:       # one-line lookups: register + context is all that is safe
        return ["colloquialize", "context_noise"]
    noise = ["hard_distractors", "register_shift", "lexical_noise", "context_noise"]
    if len(sh.blocks) and sum(len(b) for b in sh.blocks) < 900:
        noise.append("colloquialize")
    k_struct = 1 if level == "hard" else min(2, len(structural))
    k_noise = 1 if level == "hard" else 2
    chosen = rng.sample(structural, k_struct) + rng.sample(noise, k_noise)
    if sh.numeric_density > 40:
        chosen = [o for o in chosen if o != "table_restate"] or chosen
    return chosen


def harden(text: str, level: str, seed: str) -> tuple[str, list[str]]:
    sh = analyse(text)
    rng = random.Random(hashlib.sha256((seed + level).encode()).hexdigest())
    out, applied = text, []
    for name in plan(sh, level, seed):
        new, note = OPS[name](out, analyse(out), rng)
        if note:
            out = new
            applied.append(note)
    # Floor: a planned operator can be a no-op on this particular text, so keep trying the
    # remaining applicable operators until at least two have really changed something.
    if len(applied) < 2:
        used = {a.split("(")[0] for a in applied}
        for name in ("chat_history", "colloquialize", "hard_distractors", "lexical_noise",
                     "register_shift", "bury_deliverable", "table_restate", "scatter_sections",
                     "context_noise"):
            if len(applied) >= 2:
                break
            if name in used:
                continue
            new, note = OPS[name](out, analyse(out), rng)
            if note:
                out = new
                applied.append(note)
    return out, applied


def check(before: str, after: str) -> list[str]:
    """Hard invariants. Any failure means the variant is not shippable."""
    problems = []
    for s in protected_spans(before):
        if s not in after:
            problems.append(f"lost format sentence: {s[:60]}")
    from collections import Counter
    b, a = Counter(literals(before)), Counter(literals(after))
    missing = b - a
    if missing:
        problems.append(f"lost literals: {list(missing)[:4]}")
    if len(after) < len(before) * 0.9:
        problems.append("text shrank more than 10%")
    return problems
