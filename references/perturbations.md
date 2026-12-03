# Perturbation taxonomy, and what each one buys

Nine operators, grouped by the mechanism they exercise. Every entry lists the paper it
comes from and the failure mode it is meant to expose.

## 1. Surface form

**`lexical_noise`** — contractions, connective swaps (`in addition` → `also`), applied
outside literals and outside contract sentences.
Lexical and syntactic sensitivity studies (arXiv:2602.17316) find word-level variation
perturbs model output more reliably than sentence-level paraphrase, and that it is the
dominant source of score variance on multiple-choice and short-answer items. Use it as
the default noise floor, not as the main lever.

**`colloquialize`** — recast a short request as a hurried message ("Quick one from the
ward round: …"). Same mechanism, aimed at prompts short enough that clause-level noise
has nowhere to attach. Only for prompts under ~900 characters; on a long specification
it reads as vandalism rather than register shift.

## 2. Structure

**`scatter_sections`** — reorder units, keeping each heading glued to its body. Front
matter, the question block and the format block stay fixed, so a solver cannot use
position as a proxy for importance.

**`table_restate`** — keep the table and add a prose restatement beside it. The point is
that the same rows now arrive twice, in two registers; the solver has to notice the
duplication rather than re-measure. Never *replace* the table: that changes the data
representation and therefore the task.

**`bury_deliverable`** — the output contract stays verbatim, but becomes a clause inside
a longer review note. Contract sentences are the cheapest thing to skim for, and models
that pattern-match "return only …" lose that handle.

## 3. Context pressure

**`context_noise`** — place the request inside a batch memo, plus a scope note saying
neighbouring items reuse the vocabulary but ask something else. Irrelevant context of
this kind is the GSM-IC result (arXiv:2302.00093): accuracy collapses when a plausible
but unused clause shares surface features with the real question. Adds no digit and no
identifier, so the literal multiset is untouched by construction.

**`hard_distractors`** — 1–2 neighbouring series built from *this task's own* entity
names, explicitly marked withdrawn. The first-ink result (arXiv:2605.10828) is that the
degradation is non-linear: a small fraction of hard negatives costs a lot, and more of
them costs little extra. Two paragraphs is the useful dose; ten is padding.

**`chat_history`** — for multi-turn prompts, insert earlier turns before the final
message so the last message is no longer the whole context. Trains instruction-following
under conversation history rather than under a clean single request.

## What the literature says about magnitude

- Perturbation ensembles flip a large share of model rankings (arXiv:2603.13285), so a
  single hardened run is not a leaderboard — report both clean and hardened.
- Random documents, irrelevant history and hard negatives each depress scores, up to
  ~80% in the worst combination (arXiv:2601.07226); the effect is not additive, so do
  not extrapolate from one operator's size to a stack.
- Long irrelevant context shortens reasoning chains (arXiv:2604.01161), which explains
  why structure operators and context operators interact: the failure is often "stopped
  reading", not "read wrong".

## What not to do

- One appendix for the whole dataset. That is a template; the difficulty is not
  attributable and a solver can learn to skip it.
- Replacing a table with prose, or prose with a table. The representation is part of the
  task.
- Rewording the output contract. You then measure format compliance, not science.
- Substituting inside a literal (a number, an ID, a path). That silently changes the
  answer.
- Stacking a second pass on an existing rewrite. Rewrite from the upstream original.
