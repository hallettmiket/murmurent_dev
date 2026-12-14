"""Relapse classifier: logistic regression, 5-fold stratified CV, writes the metrics table."""
from pathlib import Path

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "outputs" / "blacksmith" / "relapse_metrics_1.csv"

cohort = pd.read_csv(HERE / "cohort.csv")
X = cohort.drop(columns=["patient_id", "relapse"])
y = cohort["relapse"]

model = make_pipeline(StandardScaler(), LogisticRegression())
cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=0)
auc = cross_val_score(model, X, y, cv=cv, scoring="roc_auc")

OUT.parent.mkdir(parents=True, exist_ok=True)
pd.DataFrame({"fold": range(1, 6), "auc": auc.round(3)}).to_csv(OUT, index=False)
print(f"n={len(y)} AUC {auc.mean():.3f} +/- {auc.std():.3f} -> {OUT}")
