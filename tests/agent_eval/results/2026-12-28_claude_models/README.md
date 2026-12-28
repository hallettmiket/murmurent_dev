# Graded cases on five Claude models: unfinished

Results of murmurent's graded test cases (84 cases, 21 agents), started on 27 December 2026 to
compare Claude models. **The comparison is not finished.** The runs stopped at a
usage limit and are paused.

| Model | Cases finished, of 84 | Passed | Failed | Cost, USD at list price |
|---|---|---|---|---|
| Haiku 5.5 | 83 | 60 | 23 | 7 |
| Sonnet 5.6 | 18 | 11 | 7 | 10 |
| Opus 5.6 | 32 | 25 | 7 | 27 |
| Fable 5.2 | 17 | 12 | 5 | 37 |
| Mythos 5.2 | 17 | 11 | 6 | 36 |

**Do not compare the pass counts across models yet.** Each model finished a different set of
cases. Only the cases all five finished can be compared, and most of those test the adversary.

## How they were run

- Each case was run once per model, and every reply was graded by Opus 5.6 at high effort.
- Each agent ran at the effort named in its own file, or at `medium` when it names none.
- Helper agents that an agent calls stay on the model named in their own file.
- The runs were in a cloud session that could not reach some patent and journal sites. Failures in
  cases that need the web should be read with that in mind.
- The first 85 or so results were produced while the machine was overloaded, so their times are too long.

## What is here

- One folder per model. `<case>.json` holds the reply, each check, the grade, the cost and the time.
- `run.json` in each folder holds the settings of the run.
- `run_cases.py` is the script that ran the cases. Set `S` and `ROOT` at the top to your own folders
  before using it. It skips any case that already has a result, and `CAP` sets a spending limit in USD.

Sessions that ended because of the usage limit were left out: they never ran.
