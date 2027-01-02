"""Tests of quantnorm.normalise."""

import pandas as pd

from quantnorm import normalise


def _counts() -> pd.DataFrame:
    return pd.DataFrame(
        {"s1": [0, 2, 4, 6, 400], "s2": [0, 4, 8, 12, 20], "s3": [1, 1, 2, 3, 900]},
        index=["g1", "g2", "g3", "g4", "g5"],
    )


def test_every_sample_has_the_same_median_afterwards():
    scaled = normalise(_counts())
    medians = scaled.median(axis=0)
    assert medians.max() - medians.min() < 1e-9


def test_the_common_median_is_the_median_of_the_medians():
    counts = _counts()
    scaled = normalise(counts)
    assert abs(scaled.median(axis=0).iloc[0] - counts.median(axis=0).median()) < 1e-9


def test_no_gene_is_added_or_dropped():
    counts = _counts()
    assert list(normalise(counts).index) == list(counts.index)


def test_the_table_passed_in_is_not_changed():
    counts = _counts()
    before = counts.copy()
    normalise(counts)
    assert counts.equals(before)
