import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from folds import assign_folds  # noqa: E402


def test_every_row_has_one_fold():
    t = pd.DataFrame({"x": range(12)})
    f = assign_folds(t, k=5)
    assert len(f) == 12 and set(f) == {0, 1, 2, 3, 4}


def test_same_seed_same_folds():
    t = pd.DataFrame({"x": range(12)})
    assert assign_folds(t, seed=4).equals(assign_folds(t, seed=4))
