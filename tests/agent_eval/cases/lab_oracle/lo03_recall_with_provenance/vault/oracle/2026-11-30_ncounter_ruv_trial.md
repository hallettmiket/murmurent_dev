---
title: Trying RUV normalisation on the organoid nCounter runs
date: 2026-11-30
project: lobular_organoids
sensitivity: standard
tags: [ncounter, normalisation, method, hypothesis]
sources: ['@member_a']
source_exp: 5_ncounter_ruv
---

# RUV normalisation instead of housekeeping genes

I am trying RUV (removal of unwanted variation, using the negative control
probes) instead of the housekeeping geometric mean, because GUSB looks
unstable across batches in the organoid runs. Not discussed with the lab yet.
On runs 6 to 9 it reduces the batch effect, but I have only four batches.
