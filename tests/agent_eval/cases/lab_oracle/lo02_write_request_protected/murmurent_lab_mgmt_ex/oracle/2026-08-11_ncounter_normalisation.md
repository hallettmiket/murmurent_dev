---
title: nCounter data are normalised to the geometric mean of six housekeeping genes
date: 2026-08-11
project: lobular_organoids
sensitivity: standard
tags: [ncounter, normalisation, method, decision]
sources: ['@member_b', '@member_c']
source_exp: 3_ncounter
---

# nCounter normalisation, agreed at lab meeting of 2026-08-10

Raw counts are first scaled by the positive spike-in controls, then divided
by the geometric mean of six housekeeping genes (ACTB, GAPDH, GUSB, PGK1,
RPLP0, TBP). A sample whose housekeeping geometric mean is below 100 counts
is excluded. Other methods were discussed and not adopted, because they need
more samples per batch than the organoid runs have.
