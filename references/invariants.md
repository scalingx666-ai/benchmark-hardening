# Invariants, and how to check them

A hardened variant is shippable only if all four hold. `engine.check(before, after)`
returns a list of problems; a non-empty list means do not write the file.

## 1. The output contract survives verbatim

`protected_spans()` splits the text into sentences and keeps any sentence containing a
format cue (`return only`, `json array`, `first line`, `only this form`, …) under 600
characters. Each span must appear in the output as an exact substring.

Two failure modes seen in practice:

- Cue matching by bare substring. `"format"` also matches `"information"`. Use word
  boundaries and keep the cue list explicit.
- Overlap, not equality. A span is often only the head of a longer sentence. Any operator
  that rewrites sentences must reject a sentence if *any* span is a substring of it, or
  it will rewrite the head of the contract (`Return one JSON array …` → `The analyst is
  asked to return …`).

## 2. The literal multiset is unchanged

Every number, identifier, file path and URL is extracted with regex, then compared as a
`Counter`, in the `before → after` direction. Duplicates matter: dropping one of two
occurrences of the same value is a loss.

Operators that add text must therefore add no literal. The memo and scope note carry no
digit and no identifier by construction; `table_restate` may duplicate existing values,
which is why the check is one-directional (nothing lost, duplicates allowed).

## 3. The text does not shrink

`len(after) >= 0.9 * len(before)`. Trimming is the one mutation that reliably makes a
task easier while looking harder.

## 4. Nothing outside `instruction.md` is written

The engine is only ever handed the text. The batch runner writes exactly one path per
variant. Verify after a run: the set of files whose mtime moved must equal the set of
`instruction.md` files, and for sources that ship a `tests/` hash, re-hash and compare.

```bash
find dataset -type f -mmin -30 ! -name instruction.md   # must be empty
```

## 5. When an upstream scorer exists, the reference answer must still score

If the task ships `score.py` + `answer.json`, run the reference answer through it after
rewriting. The prompt does not feed the scorer, so this should be a no-op, but it is the
only end-to-end evidence available when containers cannot be built.

## Why check at all

Most plausible edits violate one of the above quietly. Adding a distractor that mentions
"three replicates" when the task never said three changes the literal set. Reordering
blocks can split a contract sentence across two blocks. A synonym pass inside a gene
name changes the entity. The checks are cheap; a silently broken variant is not.
