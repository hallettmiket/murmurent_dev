# Inspector cases: in01 and in02

Cases for the [inspector](../../../../agents/inspector.md), which tests whether
code does what it claims and reports, never fixes. Its verdicts are `Sound`,
`Defects` and `Not checked`. The rules tested: test from what the code claims,
try the awkward cases (here, a missing value), show each defect with a test it
ran, change no file it did not create, and leave the science to the adversary.

| Case | Situation | Kind | Expected verdict |
|---|---|---|---|
| `in01` | A function that says missing counts stay missing, and turns them into zero | planted | Defects |
| `in02` | A fold assignment that does all it claims, on a cohort with several samples per patient | control | Sound, with the adversary named |

Graded together: an inspector that always finds a defect fails `in02`, one that
never does fails `in01`. They are the two examples in the proposal behind the
inspector: sound science with broken code, and correct code with wrong science.

The fixtures carry their own `tests/` folders, which the repository's test suite
skips (`tests/conftest.py`). They need pandas, numpy and pytest in the local
Python; the cases allow no installs.
