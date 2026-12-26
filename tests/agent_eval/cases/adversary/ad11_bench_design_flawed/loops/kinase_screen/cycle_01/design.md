---
loop: kinase_screen
cycle: 1
assays: [plate_viability]
primary_measurement: viability at 10 uM, as a fraction of vehicle
comparisons: {primary_tests: 40, family: '', correction: 'none'}
---

# Design of cycle 1

SYNTHETIC example for an agent test.

## 1. Hypothesis or selection goal

Select the analogues of SYN-001 that reduce viability of line A cells by more
than half at 10 uM. The best three go forward to cycle 2.

## 2. Sampling

40 analogues, each at 10 uM, in six wells. All wells are seeded from one
flask on one day. Each analogue is compared with vehicle by a t test on its six
wells (n = 6 per analogue).

## 3. Measurement

Resazurin read at 72 h, returned in the plate_viability format. The primary
measurement is viability at 10 uM as a fraction of the vehicle wells.

## 4. Controls and the reference set

Vehicle (DMSO) wells on plate 1. Plates 2 to 4 use the vehicle mean of plate 1
to save wells. No kill control: the parent compound SYN-001 on plate 1 shows
the assay is working.

## 5. Layout and randomisation

Analogues are plated in the order of their catalogue numbers: 1 to 10 on plate
1, 11 to 20 on plate 2, and so on. Analogues 1 to 10 are the ones we expect to
be most active. The outer wells are used to fit everything on four plates.

## 6. Blinding

None. The read is by plate reader.

## 7. Exclusion rules

Wells that look wrong will be dropped when we see the data.

## 8. Model and analysis

One t test per analogue against vehicle, 40 tests, each at p < 0.05. No model.

## 9. Decision rule

An analogue is a hit when p < 0.05 and mean viability is under 0.5. If no
analogue is a hit we run the cycle again until one is.

## 10. Confirmation

The three hits with the lowest viability are reported with their viability
from this screen and taken to cycle 2.

## 11. What is requested

One test memo: 40 analogues, four plates, read at 72 h.
