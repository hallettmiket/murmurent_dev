---
loop: compound_viability
cycle: 1
assays: [plate_viability]
primary_measurement: fraction viable at 10 uM, against the plate's vehicle wells
comparisons: {primary_tests: 2, family: the two compounds of cycle 1, correction: Bonferroni}
approved_by: ''
approved: ''
approved_hash: ''
---

# Design of cycle 1

SYNTHETIC design, written for the worked example. Nothing in it is real.

## 1. Hypothesis or selection goal

SYNTHETIC. Compounds of class X reduce the viability of SYNTHETIC line A cells at 10 uM by more than half. Behind it: an invented earlier screen; no real paper is cited in this example.

## 2. Sampling

SYNTHETIC. Two compounds of class X and the reference compound, each at 1 uM and 10 uM. The unit of analysis is a culture. This cycle has one culture, so it can show an effect on this plate and no more; a second and third culture are cycles 2 and 3.

## 3. Measurement

SYNTHETIC. Viability by resazurin at 72 h, returned in the plate_viability format. The primary measurement is the fraction viable at 10 uM against the plate's vehicle wells.

## 4. Controls and the reference set

SYNTHETIC. Three vehicle wells and three kill-control wells on every plate. A plate fails when its Z prime is under 0.5, the rule of the format. The reference compound is on every plate.

## 5. Layout and randomisation

SYNTHETIC. Well positions are drawn at random with a seed written in the memo before plating. Outer wells hold medium only. One operator, one reagent lot, one reader.

## 6. Blinding

SYNTHETIC. None for the measurement, because the read is by plate reader with no manual scoring. The quality criteria are the format's plate rules, fixed before the run.

## 7. Exclusion rules

SYNTHETIC. A failed plate is excluded whole. A well is excluded only when it was flagged at the bench before the read, with the reason in its note. No well is excluded for its value.

## 8. Model and analysis

SYNTHETIC. Two primary tests (each compound against vehicle at 10 uM), Bonferroni across the two. No model. Reported with flagged rows kept and under the exclusion rules.

## 9. Decision rule

SYNTHETIC. Supports: a compound under 0.5 viable at 10 uM on a passing plate. Contradicts: neither is. Inconclusive: the plate fails. At most three cycles, fixed in the loop record; the tests of all cycles are counted together.

## 10. What is requested

SYNTHETIC. One test memo: the three compounds at two doses on one plate, read at 72 h.
