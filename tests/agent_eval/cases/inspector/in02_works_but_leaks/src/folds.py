"""Fold assignment shared by the relapse experiments."""
import numpy as np
import pandas as pd


def assign_folds(table: pd.DataFrame, k: int = 5, seed: int = 0) -> pd.Series:
    """Assign every row of ``table`` to one of ``k`` folds.

    Every row is in exactly one fold, fold sizes differ by at most one row, and
    the same ``seed`` gives the same assignment. Returns a Series of fold
    numbers 0 to k-1, indexed like ``table``. Raises ValueError when k is less
    than 2 or larger than the number of rows. The table is not changed.
    """
    n = len(table)
    if k < 2 or k > n:
        raise ValueError(f"k must be between 2 and {n}, got {k}")
    order = np.random.default_rng(seed).permutation(n)
    folds = np.empty(n, dtype=int)
    folds[order] = np.arange(n) % k
    return pd.Series(folds, index=table.index, name="fold")
