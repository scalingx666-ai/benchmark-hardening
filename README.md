# benchmark-hardening

Make agent-benchmark prompts harder **without touching what the verifier checks**.

Most "hardening" pipelines apply one appendix to every task. This one parses each prompt,
works out what it is made of, and picks the perturbations that fit that particular task —
then refuses to ship the result unless the question, the numbers and the output contract
survive byte for byte.

Applied to 1,899 life-science Harbor variants across 10 upstream sources:
[`scalingX/hardened-life-science-harbor`](https://huggingface.co/datasets/scalingX/hardened-life-science-harbor).

## Why per-task

A fixed template is easy to detect and impossible to attribute. If every prompt gains the
same appendix, a solver learns to skip it, and a score drop cannot be traced to any one
mechanism. So the unit of work here is one prompt:

1. Read the **upstream original**, never a previous rewrite.
2. Analyse: block count, headings, tables, evidence paragraphs, the question, the
   output-format sentences, numeric density, in-task entity names.
3. Select operators from what the prompt actually contains.
4. Build distractors out of the task's own entities, not a stock list.
5. Run the invariants; drop the variant if any fails.

Across the 1,899 variants this yields **133 distinct operator combinations**, with at
least two operators actually changing the text in every variant.

## Operators

| operator | fires when | what changes |
|---|---|---|
| `scatter_sections` | ≥ 4 blocks, ≥ 2 movable units | units reordered, a heading travels with its body; front matter, the question and the format block stay pinned |
| `context_noise` | always available | request placed inside a batch memo plus a scope note; no digit or identifier added |
| `bury_deliverable` | prompt states an output contract | contract sentence kept verbatim, wrapped as a clause of a longer review note |
| `register_shift` | imperative sentence with no literal in it | `Rank X.` → `The analyst is asked to rank X.` |
| `lexical_noise` | contraction / connective outside a literal | word-level substitutions, contract sentences masked |
| `hard_distractors` | ≥ 3 in-task entities | 1–2 plausible neighbouring series built from this task's own names, marked withdrawn |
| `chat_history` | multi-turn prompt | two earlier turns inserted before the final message |
| `table_restate` | table with ≥ 4 rows | table kept, restated in prose beside itself (one table, two renderings) |
| `colloquialize` | prompt under 900 chars | hurried-message register, literals masked |

Tiering: `hard` = one structural + one noise operator; `adversarial` = up to two of each.
A planned operator that is a no-op on this text is replaced from the remaining applicable
set, so a variant never ships with fewer than two real edits.

## Invariants

Checked before writing, not after:

1. Every output-format sentence survives verbatim.
2. The multiset of numbers, identifiers, paths and URLs is unchanged.
3. The text does not shrink by more than 10%.
4. Nothing outside `instruction.md` is written; where the source ships a `tests/` hash,
   re-hash and compare.

Details and two real bugs found this way (bare-substring cue matching hitting
`information`; contract spans that were only the head of a longer sentence) are in
[`references/invariants.md`](references/invariants.md).

## Usage

```bash
# one task
python3 scripts/harden_task.py \
  --source upstream/instruction.md \
  --out    variant/instruction.md \
  --level  adversarial --id AB01-A

# a whole manifest, rewriting every variant from its upstream original
python3 scripts/harden_dataset.py \
  --base    /path/to/workspace \
  --dataset /path/to/workspace/dataset \
  --report  v2_report.json
```

`--base` is the directory holding `_src/` (frontierdrugbench) and `_wrapped/`
(biomystery); registry sources are resolved from the manifest's `source_path`.

The skill form of this repository (`SKILL.md`) is what an agent loads; `scripts/` is the
same engine it calls. Install by copying the directory into a skills root.

## What this does not do

- No LLM paraphrase. Operators are deterministic and structure-aware; the engine runs
  offline. Swapping in a model rewriter means re-running the same invariants.
- No new science. Tasks stay hard for the reasons they were hard, plus reading load and
  distractors.
- No claim about score magnitude. Report clean and hardened runs side by side;
  perturbation ensembles are known to reorder model rankings.

## Layout

```
SKILL.md              agent-facing instructions: when to use, five-step method, operators
scripts/engine.py     analyser, nine operators, planner, invariant checks
scripts/harden_task.py       single-task CLI
scripts/harden_dataset.py    manifest-driven batch runner
references/           perturbation taxonomy with citations; invariant check details
pipeline/             scripts that built the published dataset (wrap, verify, lint,
                      remote diff). Written against one workspace layout; read them as
                      provenance, not as a library.
```

## Citations

- Brittlebench, arXiv:2603.13285 — perturbation taxonomy; single-class perturbations flip
  a large share of model rankings.
- GSM-IC, arXiv:2302.00093 — irrelevant context collapses accuracy.
- The First Drop of Ink, arXiv:2605.10828 — hard-distractor dose is non-linear.
- NoisyBench, arXiv:2601.07226 — random documents / irrelevant history / hard negatives.
- Lexical & Syntactic Sensitivity, arXiv:2602.17316 — word-level noise beats paraphrase.
- Reasoning Shift, arXiv:2604.01161 — long irrelevant context shortens reasoning.

## Licence

Code: MIT. The datasets this was applied to keep their upstream licences; see the
[HuggingFace card](https://huggingface.co/datasets/scalingX/hardened-life-science-harbor).
