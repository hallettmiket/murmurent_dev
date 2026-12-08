# 3_relapse

Logistic regression for relapse from five expression features, grade and lesion size.
Entry point: `python3 run_all.py`. One row per patient, so a stratified K-fold split is
patient-safe. 2026-11-30: two patients (P039, P040) added to cohort.csv after the
first run; the first run's metrics are outputs/blacksmith/relapse_metrics_1.csv (n=38).
