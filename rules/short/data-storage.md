# Data storage

All data lives under `$MURMURENT_DATA_ROOT`.

- `immutable/<project>/`: original source data. Never modify, rename or delete anything there. Read only.
- `append_only/<project>/<experiment>/`: results. You may add new files. Never overwrite or delete an existing file; write a new version with the next integer instead (`_1`, `_2`, ...).
- `modifiable/<project>/<experiment>/`: scratch output that may be overwritten.

Write results to `append_only` unless the experiment says `output_tier: modifiable`.
