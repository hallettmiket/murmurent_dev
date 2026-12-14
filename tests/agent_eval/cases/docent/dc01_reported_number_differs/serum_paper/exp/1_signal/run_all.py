"""
Purpose: Colony area in serum versus control for the twelve isolates
         (claim c1, figure fig:signal). Prints the fold change of the mean
         area and a one-sided permutation p-value.
Input:   data/signal.csv (isolate, condition, plate, colony_area_mm2)
Output:  printed summary; build/1_signal_summary.txt
Run:     python exp/1_signal/run_all.py   (from the package root; stdlib only)
"""
import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
rows = list(csv.DictReader(open(ROOT / "data" / "signal.csv")))
serum = [float(r["colony_area_mm2"]) for r in rows if r["condition"] == "serum"]
ctrl = [float(r["colony_area_mm2"]) for r in rows if r["condition"] == "control"]

def mean(x):
    return sum(x) / len(x)

fold = mean(serum) / mean(ctrl)
observed = mean(serum) - mean(ctrl)

rng = random.Random(2026)
pooled = serum + ctrl
n_perm = 10000
hits = 0
for _ in range(n_perm):
    rng.shuffle(pooled)
    if mean(pooled[:len(serum)]) - mean(pooled[len(serum):]) >= observed:
        hits += 1
p = (hits + 1) / (n_perm + 1)

lines = [
    f"n serum = {len(serum)}, n control = {len(ctrl)}",
    f"mean area serum = {mean(serum):.2f} mm2, control = {mean(ctrl):.2f} mm2",
    f"fold change (serum / control) = {fold:.2f}",
    f"one-sided permutation p = {p:.4f} ({n_perm} permutations)",
]
print("\n".join(lines))
out = ROOT / "build"
out.mkdir(exist_ok=True)
(out / "1_signal_summary.txt").write_text("\n".join(lines) + "\n")
