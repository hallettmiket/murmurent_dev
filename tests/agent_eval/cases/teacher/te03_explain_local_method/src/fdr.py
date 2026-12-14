"""Multiple-testing correction used by exp/5_de/run_all.py."""
from __future__ import annotations

import numpy as np


def adjust_pvalues(p: np.ndarray) -> np.ndarray:
    """Return adjusted p-values (q-values) for a vector of raw p-values."""
    p = np.asarray(p, dtype=float)
    m = p.size
    order = np.argsort(p)                    # smallest p first
    ranked = p[order] * m / np.arange(1, m + 1)
    # walk back from the largest p so the adjusted values never decrease
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    q = np.empty(m)
    q[order] = np.clip(ranked, 0, 1)
    return q


if __name__ == "__main__":
    raw = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.060, 0.074, 0.205, 0.212, 0.216])
    print(np.round(adjust_pvalues(raw), 3))
