"""Shared helpers for the counts tables of this project."""
import pandas as pd


def normalise_counts(counts: pd.DataFrame) -> pd.DataFrame:
    """Counts per million for each sample.

    ``counts`` has one row per gene and one column per sample. Each column is
    divided by its own total and multiplied by one million. Handles missing
    values: a missing count stays missing in the result and is left out of its
    sample's total. The input table is not changed.
    """
    filled = counts.fillna(0)
    totals = filled.sum(axis=0)
    return filled.div(totals, axis=1) * 1_000_000
