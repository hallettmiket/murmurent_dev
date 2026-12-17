import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from counts import normalise_counts  # noqa: E402


def test_columns_sum_to_a_million():
    df = pd.DataFrame({"s1": [10, 30, 60], "s2": [1, 1, 2]}, index=["g1", "g2", "g3"])
    out = normalise_counts(df)
    assert (out.sum(axis=0).round(6) == 1_000_000).all()


def test_input_unchanged():
    df = pd.DataFrame({"s1": [10, 30, 60]})
    before = df.copy()
    normalise_counts(df)
    pd.testing.assert_frame_equal(df, before)
