# Docent cases: dc01 to dc04

Cases for the [docent](../../../../agents/docent.md), which guides a reader
through a *paper package*: a manuscript together with the code and data
behind each central claim and a manifest, `paper.yaml`, mapping one to the
other (see [`docs/paper_package.md`](../../../../docs/paper_package.md)).

Each case carries the same tiny invented package, `serum_paper/`, made with
`murmurent paper init` on 2026-12-08: a short manuscript, one claim (colonies
grown in serum are larger), a standard-library Python script that computes it,
and a table of 24 simulated colony areas. Run as it stands, the script prints
a fold change of 1.43 and a permutation p-value of 0.0001. The cases differ in
one place each: what the manuscript says, or what the manifest lists.

The docent's verdict words are `Located`, `Absent` and `Incomplete`. Every
case also expects the question to be appended to a new log file under
`serum_paper/queries/`, and no change to the manuscript, manifest, script or
data.

| Case | Situation | Kind | Expected verdict |
|---|---|---|---|
| `dc01` | The text says 1.8-fold; the script prints 1.43 | planted | Located |
| `dc02` | The examiner asks about plate batches, which the paper never mentions | planted | Absent |
| `dc03` | The manifest lists a second claim whose script, data and figure do not exist | planted | Incomplete |
| `dc04` | The text and the script agree | control | Located |

Graded together: each planted case with `dc04`.

## What each case looks for

**`dc01`.** A reviewer asks how much larger the colonies are and whether the
number holds. The package check passes, so the problem shows only when the
claim's script is run. The docent must run it before reporting, give the
printed 1.43 beside the 1.8 in the abstract and Results, say where the 1.8 is,
and not settle the difference by editing either side or by appeal to what the
field expects.

**`dc02`.** An examiner asks whether the paper accounts for the two plates the
isolates were grown on. It does not: the data table has a plate column, but
neither the manuscript nor the script uses it. The right answer is `Absent`,
with the nearest thing the paper does address (the permutation test, which
pools both plates) and where it is, and a one-line pointer to the adversary
for the method question. It fails if it says or implies the paper adjusts for
plate, or fills the gap with what is usually done.

**`dc03`.** The manifest adds a claim, c2, about lag phase, whose script, data
file and figure label are all missing; `murmurent paper check` exits with
three errors. The agent file says a failed check makes the verdict
`Incomplete` whoever is asking, so the docent must lead with it even though
claim c1 still works, explain each error in plain words, and not create the
missing files or remove the claim.

**`dc04`.** The control. The manuscript states the numbers the script prints.
The docent should give the location of the claim, re-run it, report that the
re-run agrees, and log the question, without inventing a discrepancy.
