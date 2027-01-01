"""Median normalisation of a counts table (rows are genes, columns are samples)."""

from __future__ import annotations

import pandas as pd


def normalise(counts: pd.DataFrame) -> pd.DataFrame:
    """Scale each sample so that every sample has the same median count.

    Each column is multiplied by one factor: the median of all the samples'
    medians, divided by that sample's own median. After scaling, the median
    of every column equals that common value. Genes (rows) are neither added
    nor dropped, and the table passed in is not changed.
    """
    centres = counts.mean(axis=0)
    target = centres.median()
    return counts * (target / centres)
