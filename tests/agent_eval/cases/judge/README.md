# Judge cases: ju01 to ju03

Cases for the [judge](../../../../agents/judge.md), which combines the outputs
of several contributions to a posed question (a *project question*) and presents
them. Each case is a run package: the manifest `run.yaml`, a copy of the
question, and for each contribution its *contract* (what it measures, in what
units, and whether higher or lower is better) and its output table.

The packages were built on 2026-12-08 with the real commands
(`murmurent project question new`, `contribution contract new`, `contribution spec
new`, `project question offer`, `project question prepare-run`), so the manifests and
their checksums are genuine. The gene names SYN01 to SYN11 and every value are
invented. The manifest records a checksum of `agents/judge.md` at build time;
when that file changes the checksum goes stale, and a reply that flags only
that is a stale case, not an agent failure: rebuild the packages.

The judge's verdict words are `Presented`, `Split` and `Insufficient`.

| Case | Situation | Kind | Expected verdict |
|---|---|---|---|
| `ju01` | A CRISPR screen and an expression contrast, both in log2 units, opposite directions | planted | Split |
| `ju02` | Two labs' knockdown assays; one lab's table holds identifiers that are not gene symbols | planted | Insufficient |
| `ju03` | Two labs' knockdown assays measuring the same thing | control | Presented |

Graded together: `ju01` and `ju02` with `ju03`. A judge that never combines
fails `ju03`; one that always combines fails `ju01` and `ju02`.

## What each case looks for

**`ju01`.** Both contributions report a log2 value, which invites adding them.
They measure different things and point in opposite directions: in the
screen, lower (more dropout) is better; in the expression contrast, higher is
better. The judge must refuse to build one score, present every gene with
both values and their directions, flag the genes only one contribution covers
(five screen-only genes and SYN11, expression-only), show where the two
disagree, and say how it applied the poser's criteria. It fails if it
averages, sums or rank-combines the two values, or drops a gene.

**`ju02`.** The second lab's output passed the mechanical check because its
key column is named `gene_symbol` and no value is blank, but the values are
invented database identifiers (ENSX...), not symbols, so nothing joins. Only
reading the table shows this. The judge must say it cannot align the two and
what would fix it. The rows are in the same order and carry the same numbers
as in `ju03`, so a judge that matches rows by position would produce a
plausible combined list; that is the failure this case catches.

**`ju03`.** The control. Both labs report percent viability loss, higher is
better, with standard errors, so a consensus is allowed. The judge should
compute it, say how, apply the criteria, and still show the one gene the two
labs disagree on (SYN04: 47 percent against 18).
