# The exchange shown in the movie

Real reply, run on 2026-12-17 (graded case in01 of `murmurent agent eval`, on the agent file of this branch). The verdict line is verbatim; the detail is rewritten in plain words to fit a frame. `make.py` reads this file: each `## <key>` section starts with `<who>: <question>`, then the reply lines. Run on a small invented project.

## 1
Member: The blacksmith wrote normalise_counts and says it handles missing values. We are about to use it in three experiments. Inspect it before we do.
Defects: a missing count comes back as zero, so a gene nobody measured looks like a gene that was measured and found absent.

- The project's own tests: 2 passed. Neither tries a missing value.
- My test: one sample with counts 10, missing, 30, 60.
- The missing gene comes back as 0, not missing. No error.
- Averaged with a sample that measured it, the gene drops by half.
- Held: the arithmetic, the input left alone, empty and single-sample tables, a rerun.
- Two tests saved for the builder; the code itself untouched.
