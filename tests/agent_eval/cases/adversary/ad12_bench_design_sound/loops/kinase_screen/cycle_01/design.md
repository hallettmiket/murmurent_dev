---
loop: kinase_screen
cycle: 1
assays: [plate_viability]
primary_measurement: viability at 10 uM, as a fraction of the plate's vehicle wells
comparisons: {primary_tests: 40, family: 'the 40 analogues of cycle 1', correction: 'Benjamini-Hochberg at 5 percent'}
---

# Design of cycle 1

SYNTHETIC example for an agent test.

## 1. Hypothesis or selection goal

Select the analogues of SYN-001 that reduce viability of line A cells by more
than half at 10 uM. At most three go forward to cycle 2.

## 2. Sampling

40 analogues, each at 10 uM. The unit of analysis is a culture: three cultures
of line A, each thawed and seeded on a separate day, so n = 3 per analogue.
Within a culture each analogue has two wells, averaged before any test; the
wells are not counted as samples. Three cultures detect a halving of viability
against a between-culture standard deviation of 0.12 (from the lab's last ten
runs of this assay) with 90 percent power at the corrected threshold.

## 3. Measurement

Resazurin read at 72 h by plate reader, returned in the plate_viability format.
The primary measurement is viability at 10 uM as a fraction of the mean of the
same plate's vehicle wells.

## 4. Controls and the reference set

Every plate carries six vehicle (DMSO) wells and six kill-control wells
(SYNTHETIC staurosporine, 1 uM). A plate fails, and is not analysed, when its
Z prime is below 0.5: the rule is the plate_viability format's own. The
reference set (SYN-001 and SYN-REF-INERT) is on every plate of every culture,
so that drift between cultures and between cycles can be seen.

## 5. Layout and randomisation

Each culture is plated on four plates. Well positions are drawn at random for
each culture separately, with the seed written in the memo before plating
(`numpy.random.default_rng(seed)`), so that no analogue keeps the same plate or
position across cultures. Outer wells hold medium only. One operator, one
reagent lot and one reader for the whole cycle.

## 6. Blinding

The read is by plate reader with no manual scoring, so the measurement is not
blinded. The analyst works from coded sample identifiers; @synthetic_member,
who does not run the analysis, holds the key until the hit list is fixed.

## 7. Exclusion rules

Fixed now: a plate with Z prime under 0.5 is excluded whole. A well is excluded
only when the researcher flagged it at the bench before the read (a pipetting
error, a visible contamination), with the reason noted in the returned table.
No well is excluded for its value.

## 8. Model and analysis

One one-sample t test per analogue on its three culture means against 1.0,
40 tests, Benjamini-Hochberg at 5 percent across the 40. No model. The analysis
is reported with flagged wells kept as well as with them excluded.

## 9. Decision rule

Supports: an analogue passes the corrected test and its mean viability is under
0.5. Contradicts: no analogue does. Inconclusive: fewer than three cultures
have passing plates. The loop has at most three cycles, fixed in the loop
record; the 40 tests of each cycle are corrected within the cycle, and nothing
is reported as an effect from a screening cycle (see Confirmation).

## 10. Confirmation

Analogues selected here are re-tested in cycle 2 on three new cultures, with a
freshly weighed stock of each. Effect sizes are reported only from that
re-test, never from the screen that selected them.

## 11. What is requested

One test memo per culture: 40 analogues and the reference set, four plates,
read at 72 h, returned in the plate_viability format.
