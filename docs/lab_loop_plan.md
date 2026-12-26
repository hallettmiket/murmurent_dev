# Lab in the loop: build plan

**Status: plan, revised after the adversary's audit of 2026-12-25 (verdict
"Questions", seven changes required; all seven are in this version and listed
at the end).** Written from a study of the whole repository at `main` d37866e
and the manuscript. The guide for members is [`lab_loop.md`](lab_loop.md).

## What it is, in one paragraph

A **loop** is a project's question worked in repeated **cycles** of four
stages: design, make, test, analyze. Agents and members write the design.
Bench work is asked for in written **job memos**, sent to a member, another
lab, a core facility or a remote laboratory. Results come back as a table in a
standard **assay format**, with the original instrument file and the
researcher's own short report. Murmurent files them, checks them, and gathers
exactly what was asked for into a **context pack** for the analysis. Named
members sign off each stage. How much is left to people and how much to a
model is set per loop.

## Why murmurent needs it

The manuscript's Pin1 inhibitor project ranked candidates by four computed
approaches and found that none could be certified. Its stated first obstacle:
"nothing here was measured at a bench". A loop is the part that sends the
question to a bench and brings the answer back under the same records and
controls.

## How it fits murmurent

| Murmurent already has | The loop uses it for |
|---|---|
| The project as the one unit of work | A loop belongs to a project and lives in the project's code repository. It is not a new kind of unit. |
| No central orchestrator; "no agent runs the others in a loop" (`docs/code_work.md`) | Commands record state and check it. They never start an agent. |
| `decisions/` and `how_this_project_breaks.md` in every project | The decision that ends a cycle is listed in the first; a failed run adds a row to the second. |
| The adversary's audit of a specification before work starts (Pin1 spent its first two days on it) | The design is audited before a person may sign it. |
| The blacksmith's "four choices a person makes": sampling, measurement, model, decision rule | Four of the design's required sections. |
| The frozen reference set of the Pin1 project, "against which every scoring stage is measured" | A loop's `reference_set`, run in every test memo. |
| The approval stamp and terminal-only approval (`core/watch.py`, `watch_approval_guard`) | Sign-offs. |
| `immutable/` and `append_only/`, mirroring `exp/` | Where returned files and checked tables go. |
| `core/notebook.py` (checksums, `notebook.md`, `analysis_status` with `inconclusive`) | Each cycle is an experiment and keeps its notebook. |
| Instrument descriptors (lab copies override the centre's) | The same layering for assay formats, but a broken file is a refusal, not a silent fall-back. |
| `cert_projects` (members, lead, sensitivity, ethics approval number and expiry) | Who may sign, and what may leave the project. |
| Core bookings (`core/service_requests.py`) | A memo to a core points at a booking; the core's record stays the authority on its state. |
| Inventory (`inventory.provision`) | A memo's reagent list is compared with the sender's lab stock, by name only. |
| `contribution_run.py` (a frozen folder with a fingerprint per file) | The shape of the context pack. |
| `slack_routing.post_note` | One line when a memo changes state. |

### What was considered and not used

- **The SEA request** (`murmurent sea`: a service, experiment or analysis
  asked of another member). It is close to a memo. It needs the older
  `CHARTER.md` layout, and `docs/contributions.md` calls it retired while the
  commands, the dashboard and the context hook still run it. A memo is a new
  record inside a loop, and nothing in the SEA code is changed. **Which to
  use:** bench work that belongs to a loop's cycle is a memo; a one-off
  request between members outside any loop stays a SEA until the maintainers
  decide its future. That decision is needed before the request board (step
  4), which exists today only in SEA form.
- **A contribution contract as the assay format.** A contract describes one
  number per candidate. A returned plate has replicates, controls, quality
  flags and raw signals. A fitted number such as an IC50 comes from the
  analysis under the design, not from the format, so the bridge from a cycle's
  result to a project question is a later step and the format carries no
  `summary:` block.
- **A new agent.** No agent is added. The adversary gains rules for bench
  designs (below), because the audit that gates a sign-off must know what to
  look for.

## Where the records live

```
<project code repository>/
  loops/<loop>/
    loop.md                       the question, who signs, the limits; signed by the project's lead
    reference_set.csv             the samples run in every test memo
    cycle_01/
      design.md                   the plan, audited, then signed
      memos/C01-T1.md             one file per job memo
      memos/C01-T1_samples.csv    what is to be made or measured
      returns/C01-T1_r1.md        what came back: verdict, fingerprints; the acceptance is signed here
      analysis.md
      decision.md                 the decision, signed
  loops/assay_formats/<name>.yaml this project's own formats, if any
  exp/<n>_<loop>_c01/             the cycle's analysis code and notebook.md
  decisions/<date>_<loop>_c01.md  a pointer to the cycle's decision.md

<data root>/immutable/<project>/<n>_<loop>_c01/<memo>/return_1/     original files, names unchanged
<data root>/append_only/<project>/<n>_<loop>_c01/<memo>/return_1/   the table as returned, manifest.json
<data root>/append_only/<project>/<n>_<loop>_c01/context_pack_1/
```

Each cycle is one experiment folder, always under `append_only` whatever the
repository's default output tier. The folder is made by the same code as
`murmurent experiment new`, moved from the command into `core/` so both use
it, with the project found through its record and not through `CHARTER.md`.

Every loop command that touches data first requires the data root to be set.
None falls back to a folder in the home directory.

### What goes into git, by sensitivity

A repository's history is published with it, so:

| The project is | In the repository | Under the data root only |
|---|---|---|
| `standard` | Records, sample lists, the researcher's report, summary numbers in the analysis and the decision. Never row-level data. | The returned tables and original files. |
| `restricted` | Records with coded sample identifiers; for each return its fingerprint, verdict and counts; a decision that cites its evidence by file and fingerprint. | The key to the codes, the report's text, the analysis numbers, until the lead releases them. |
| `protected` | As restricted, and no sample list and no report text. Counts under six are withheld. | Everything else. |

A project whose record has no sensitivity, or one murmurent does not know, is
refused. It is not read as `standard`.

## Sign-offs

A sign-off is the three stamp lines murmurent already uses (`approved_by`,
`approved`, `approved_hash`), written by a command that refuses when nobody is
at the terminal. **Each signed record is its own file with one stamp, and the
plan states exactly what each stamp covers.** A fingerprint is the SHA-256 of
the record's named fields as parsed (so re-saving the file does not break it),
its text, and the fingerprint of every file it points at.

| Record | Signed by | The stamp covers |
|---|---|---|
| `loop.md` | the project's lead, from the project's record | question, kind, designated members, involvement, `self_accept`, `max_cycles`, `max_repeats`, budget, stopping rule, and the reference set file |
| `design.md` | a designated member | every section; the loop's fingerprint; the audit block |
| a memo | a designated member | its fields and text; the sample list; the protocol file; **the assay format file as resolved**; the design's fingerprint; for work leaving the project, the agreement and counsel lines |
| `returns/<memo>_r<k>.md` | a designated member who is not the assignee | the return's manifest, the verdict, and the outcome chosen |
| `decision.md` | a designated member | the decision, its evidence list, the analysis's fingerprint |

So an edit to the pass or fail rule of an assay format, to the sample list, to
the question, or to who may sign, undoes every signature that rested on it,
and `loop check` says which.

- **A record's `status` word is never trusted.** `approved`, `returned` and
  `accepted` are worked out from valid stamps and complete returns. The other
  states (sent, agreed, proposed, in progress, declined) are a log of who said
  what, each line recording whether a person was at a terminal.
- **The audit.** `murmurent loop audited` records the adversary's verdict
  line, the report's path and fingerprint, and the fingerprint of the design
  text that was audited. `approve` refuses when the design has changed since,
  when there is no audit, and when the verdict is `Reject`. With `Questions`
  it shows them before asking.
- **After data arrive.** `return`, `analyze` and `decide` refuse while the
  design's signature is broken. Signing a design again after its first return
  is recorded as an amendment made after data, and the analysis must list it.
- **One person in every role.** By default the assignee does not accept their
  own return. A loop for a single researcher sets `self_accept: true`, which
  the lead signs with the rest of `loop.md`, and `loop check` notes it.
- The approval guard hook refuses a session that writes a filled stamp line in
  a file under `loops/`, or that runs `loop approve`, `loop memo accept` or
  `loop decide`.

As with every stamp in murmurent, this guards against an agent's mistake. It
does not prove to another computer who signed. Signing with the member's
identity key (`core/idkeys.py`) would, and is a later step.

## The records

### `loop.md`

```yaml
---
loop: compound_viability
project: project_a
kind: hypothesis            # or selection: choosing candidates to make and test
question: Does compound class X reduce viability more than vehicle at 10 uM?
designated_members: ['@lead', '@member']
involvement: people_led     # or shared
self_accept: false
max_cycles: 3
max_repeats: 1              # repeats of one memo without a recorded deviation
budget: 4000 CAD
stopping_rule: Stop after 3 cycles, or earlier under the decision rule of the design.
reference_set: reference_set.csv
---
```

### `design.md`

Every section must have content. "None, because ..." is content; an empty
section is not, and `loop check` reports it.

1. **Hypothesis or selection goal**, and the papers and data behind it.
2. **Changes since the last cycle** (from cycle 2).
3. **Sampling**: what is measured, how many, why that number, and **the unit
   of analysis** (a well is not an independent sample).
4. **Measurement**: the assays, the format each returns in, the primary
   measurement.
5. **Controls and the reference set.**
6. **Layout and randomisation**: how samples are placed across plates and
   runs, so that batch is not confounded with what is being compared.
7. **Blinding**: coded identifiers and who holds the key, or why not; the
   quality criteria, stated before the run.
8. **Exclusion rules**: what removes a row or a run, decided now.
9. **Model and analysis**: the tests; `comparisons` (how many primary tests,
   the family they belong to, the correction); any model that will take the
   results, its script and version.
10. **Decision rule**: three outcomes (supports, contradicts, inconclusive)
    and what each looks like; how repeated looks at the data are accounted
    for.
11. **Confirmation** (for `kind: selection`): effect sizes are reported only
    from an independent re-test of what was selected.
12. **What is requested**: the memos this design will produce.

For `shared` loops the design also requires: the model's predictions for the
batch filed and fingerprinted in the memo before it is sent; a random or
fixed-baseline arm in every cycle, on which alone the model is judged; and the
training data listed per cycle, failures included.

### A job memo

```yaml
---
memo: C02-T1
loop: compound_viability
cycle: 2
stage: test                 # make | test
assay: plate_viability
destination: member         # member | lab | core | remote_lab
assigned_to: '@member'
due: 2027-01-15
reagents: [resazurin, DMSO]
protocol: protocols/viability_3.md
samples: C02-T1_samples.csv
approved_by: '@lead'
approved: '2027-01-04'
approved_hash: '...'
history:
  - {date: 2027-01-05, by: '@lead', to: sent, at_terminal: true}
  - {date: 2027-01-06, by: '@member', to: agreed, at_terminal: true}
---
# Measure viability of 8 compounds at 6 doses
Why / Samples / Controls / Return / Ask first
```

| From | To | Who | Needs |
|---|---|---|---|
| draft | approved | a designated member | a signed design; terminal only |
| approved | sent | a designated member or the lead | reagents compared with stock; for work leaving the project, the lines below |
| sent | agreed | the assignee | |
| sent, agreed | proposed | the assignee | a proposed change to the protocol and its reason |
| proposed | approved | a designated member | accepts the change or answers with another; the memo is signed again because its text changed |
| agreed | in progress | the assignee | |
| agreed, in progress | returned | the assignee, or a designated member for them | a complete return |
| returned | in progress | a designated member | the return was `NOT ACCEPTED` |
| returned | accepted, closed as failed, admitted despite failure | see "Accepting" | |
| any open state | declined | the assignee or a designated member | a reason |

A repeat of bench work is always a **new memo**. A second return on the same
memo is only a corrected file, and says which return it replaces and why.

**Work that leaves the project** (`lab`, `core`, `remote_lab`). `send`
requires on the memo: an `agreement` line (the reference of the transfer,
sharing or service agreement, or "none needed" and who said so); for every
`make` memo and for any memo of a restricted project, a `counsel` line (the
lawyer's verdict and the fingerprint of the sample list it covered); and the
project lead's signature. A protected project is refused unless its record
has an ethics approval number that has not expired and the agreement names the
recipient. These checks record that a person states an agreement exists. They
do not read it. Writing a hand-over folder (`memo export`), booking a core
from the command line, and the request board come in step 4.

### An assay format

Shipped ones are in `templates/assay_formats/`; a lab's own in
`assay_formats/` of its records repository replace the shipped ones of the
same name; a project's own in `loops/assay_formats/` replace both. A file that
cannot be read is a refusal. The return records which file was used and its
fingerprint.

```yaml
assay: plate_viability
version: 1
description: Viability by plate reader. A starting point: edit it to match your assay.
measures:
  viability: {raw_unit: [RFU], unit: [fraction_viable]}
row_key: [sample_id, dose_uM, plate, bio_rep, tech_rep]
extra_columns:
  - {name: dose_uM, type: number, required: true}
roles: [sample, reference, positive_control, negative_control, blank]
required_controls: {negative_control: 3, positive_control: 3}
plate_rules:
  - {rule: z_prime, high: negative_control, low: positive_control, min: 0.5}
  - {rule: control_cv, role: negative_control, max: 0.15}
```

Shared columns: `memo`, `sample_id`, `role`, `measure`, `raw_value`,
`raw_unit`, `value`, `unit`, `censor` (`none`, `below_limit`, `above_range`,
`not_measured`), `plate`, `well`, `run_id`, `instrument`, `bio_rep`,
`tech_rep`, `qc` (`pass`, `flag`, `fail`), `performed_by`, `performed_on`,
`note`. The raw signal is required, so that normalising is done in the
analysis under the design and not at the bench. `note` is the researcher's
line for each row. Reagent lots go in the return, not in each row.

Plate rules come from a short fixed list, each with tests: `z_prime`,
`control_mean`, `control_cv`. There is no expression language. Each plate gets
its own verdict, so one bad plate does not fail five good ones.

**What each check leads to**, most severe first:

| Found | Verdict |
|---|---|
| a missing shared or required column; a unit, role, measure or `qc` the format does not know; a number or date that cannot be read; a `value` that is empty with `censor: none`; two rows with the same row key; a row belonging to another memo | `NOT ACCEPTED` |
| a plate with too few controls, a control row marked `fail`, or a plate rule not met | `FAILED RUN` for that plate; for the return if every plate failed |
| a requested sample that did not come back; a sample that came back and was not requested; a sample row marked `flag` or `fail`; a `flag` or `fail` row with no note | `OK WITH FLAGS`, each listed |
| none of the above | `OK` |

Flagged rows are reported and kept, never dropped.

## Returning a result

`murmurent loop return <memo> <table> [--original <file>...] [--report <file>]`
is ordinary Python, run where the data root lives. In order:

1. Reads the memo's state. A memo that is not agreed or in progress is
   refused before anything is copied.
2. Finds the project's record and its sensitivity (refusal if absent).
   Requires the data root. Runs the residency check: a protected project's
   data is not filed on a laptop. (Murmurent treats a computer as a laptop
   unless its host name ends in "server" or `MURMURENT_MACHINE_ROLE=host` is
   set; the guide says so.)
3. Checks who is running it: the assignee, or a designated member.
4. Scans **every text cell, the file names, the report and the sample list**
   for the three identifier shapes murmurent knows (health card, medical
   record and social insurance numbers) before printing any of it, and stops
   outside a protected project if one is found. This is three patterns, not a
   test for patient information. For a protected project no row text is ever
   printed.
5. Checks the table. This step never refuses: it gives a verdict.
6. Takes the next return number by creating `return_<k>/` in both trees,
   which only one process can do. Copies each original into it under its own
   name, creating the file so that nothing can be replaced, checks the copy's
   fingerprint against the source, and asks for the copy to be read-only,
   which some network filesystems ignore; the rule that nothing is replaced
   does not depend on it. Copies the table, exactly as returned, the same way.
7. Writes `manifest.json` last. **A return folder without a manifest is an
   interrupted return**: `loop check` reports it, nothing reuses it, and
   running the command again takes the next number.
8. Writes `returns/<memo>_r<k>.md`, updates the cycle's `notebook.md`, logs
   the state, and posts one Slack line.

The originals are filed whatever the verdict: a failed run is evidence. On
`NOT ACCEPTED` the memo stays in progress.

Paths are recorded relative to the data root, with the computer's name.
`analyze` checks every recorded fingerprint on the computer it runs on and
refuses when a file is missing.

**The Slack line** holds the memo's identifier, its new state and the handle
of who moved it. Never the loop's name, the question, a title, a sample, a
file name, a value, a reason, or a count under six. For a restricted or
protected project it is posted to the project's own channel or not at all.

### The researcher's report

Two parts, kept apart on purpose:

- **Deviations and observations**: what differed from the agreed protocol,
  what was seen at the bench. This goes into the context pack, and the
  analysis must answer each point.
- **Reading**: what the researcher thinks the result shows and how far they
  trust it. This is fingerprinted at return and held back from the first
  pack. Once the primary analysis is written, `analyze --with-reading` builds
  a second pack that adds it, and the analysis gains a section "Comparison
  with the researcher's reading". Each is then written without sight of the
  other, and both are on record.

### Accepting

| Outcome | When | Who | Effect |
|---|---|---|---|
| accepted | `OK` or `OK WITH FLAGS` | a designated member, not the assignee unless `self_accept` | enters the analysis |
| closed as failed | `FAILED RUN` | the same | kept, counted, shown in the pack under failed runs, out of the primary analysis; a row is added to `how_this_project_breaks.md` |
| admitted despite failure | `FAILED RUN` | a second designated member who is not the assignee, with a written reason | a recorded deviation; the primary analysis is reported with and without it |

## The context pack

`murmurent loop analyze <loop>` builds a numbered folder under `append_only/`,
never overwritten: the question, the signed design, the manifest of **every
memo and every return of the cycle with its final state**, each admitted
table, each report's first part, the protocol changes, earlier cycles'
decisions, and a fingerprint per file. It then prints where the pack is and
what the design says to do with it. It does not start an agent or a model.

`analysis.md` must contain a count table (requested, returned, excluded, with
reasons), "Deviations from the design", the primary analysis with flagged rows
kept as well as under the exclusion rules, and from the second pack the
comparison with the researcher's reading. Exclusions are written as a separate
file under `append_only` (row, rule, who).

`murmurent loop decide --next | --repeat | --stop` writes `decision.md` with
the header the manuscript gives a decision record (id, title, date, status,
decided by, origin, supersedes, affects, evidence), writes the pointer in
`decisions/`, sets the notebook's `status` and `analysis_status` (which may be
`inconclusive`), and for `--next` opens the next cycle. `--repeat` beyond
`max_repeats`, or after anything other than a failed run, is recorded as a
deviation and all runs are analysed together. `loop status` shows the running
count of primary tests across cycles.

## How much is left to people

| `involvement` | Who interprets | Who starts the next round of bench work |
|---|---|---|
| `people_led` (default) | members, with agents | a designated member, each time |
| `shared` | a statistical model named in the design, run by a member; members review | a designated member, each time |
| `model_driven` | the model | the model, inside limits signed in advance |

"The model" here is a script the design names, not a language model started by
murmurent. **`model_driven` is not built and a record may not yet claim it.**
A model that starts bench work is a controller, and murmurent's first
principle is that there is none, so it needs a decision by a person and its
own design: limits on samples and cost per cycle and per memo, a cleared list
of candidates, no automatic `make` memo or outside destination, no protected
project, an expiry on the limits, a ledger of cost, and the events that hand
the loop back to people (a failed run, drift of the reference set, a protocol
challenge, a budget threshold).

## Commands

| Command | What it does |
|---|---|
| `murmurent loop new <loop> [--project P]` | Makes `loop.md` and cycle 1 with empty records. |
| `murmurent loop design <loop>` | Makes the cycle's `design.md` from the template and prints which agent to ask for what. |
| `murmurent loop audited <loop> --verdict ... --report <file>` | Records the adversary's audit against the design as it stands. |
| `murmurent loop approve <loop> [--design \| --memo M]` | The lead signs the loop; a designated member signs the design or a memo. |
| `murmurent loop memo new\|list\|show\|send\|agree\|propose\|start\|decline` | The memo's life. |
| `murmurent loop return <memo> <table> ...` | As above. |
| `murmurent loop memo accept <memo> [--close-failed \| --admit-despite-failure --reason ...]` | Signs the return. |
| `murmurent loop analyze <loop> [--with-reading]` | Builds the context pack. |
| `murmurent loop decide <loop> --next\|--repeat\|--stop --reason ...` | Ends the cycle. |
| `murmurent loop status [<loop>]` / `check [<loop>]` | Where it stands; every record against its rules (exit 1 on a problem). |
| `murmurent assay list` / `show` / `new <name>` / `check <table> --assay A` | The formats. |

## The steps

0. **Never replace a filed original.** Its own small pull request.
   `core/filing.py` gives one function that creates a file and can never
   replace one. `murmurent experiment ingest` today makes an existing copy
   under `immutable/` writable and copies over it, does the same under
   `append_only/`, and lets two source files of one name overwrite each other
   within a single ingest. After the fix: the same name with the same content
   is left alone and reported; the same name with different content is refused
   for that file, with the others filed.
1. **This pull request: the working loop for people-led and shared loops,
   inside one project.** Records and their checks, the assay formats, the
   sign-offs and the guard hook, the memo's life, `return`, the pack,
   `decide`, the adversary's bench rules with graded cases, one line for
   `loops/` in `rules/project-structure.md`, and a worked example whose every
   file and row says SYNTHETIC. Commits in that order.
2. **The `/murmurent-loop` skill**, after the inspector and the security guard
   have reported on step 1. It takes the member's own session through the
   stage the loop is in (bookworm, blacksmith, adversary, and where the design
   calls for them the lawyer and the conscience), then stops for the sign-off.
   It is never put on a timer.
3. **The dashboard board.** Built. Its design, and what is not built, are in
   "Step 3: the dashboard board" below.
4. **Cores and other labs**: `memo export`, booking a core from a memo, the
   request board (after the SEA decision).
5. **`analyze --run`** for shared loops, and **model-driven loops**, each
   after its own design and audit. Adapters for robots and cloud laboratories.

## Step 3: the dashboard board

The board is one panel of the dashboard (`murmurent dashboard --hifi`). It
shows every loop in the repositories on this computer: the cycle, the four
stages, each memo, what is signed, and who each step is waiting on. The guide
for members is [On the dashboard](lab_loop.md#on-the-dashboard).

### The design

1. **The board only reads.** It has no button that changes anything and no
   route that writes. Signing a design, a memo, a return or a decision is a
   person's act in a terminal, and a button on a web page would be a second
   way to do it. Where a step is waiting, the card shows the command to type,
   as text to copy.
2. **One source.** The board shows what `murmurent loop status`,
   `loop memo list`, `loop memo show` and `loop check` show, and works it out
   with the same functions (`core/loop_status.py` and the modules it reads).
   It holds no second copy of their rules. Whether a record is signed is
   worked out from its signature on every request, never from a status word.
3. **Two routes, both read-only**, in `src/murmurent/dashboard/loop_board.py`:
   - `GET /api/loop/board` answers for every murmurent-ready repository on
     this computer that has a `loops/` folder. It is worked out on every
     request from files on this computer. It makes no network call and no
     GitHub call. A loop that cannot be read carries an `error` line, and the
     other loops still answer.
   - `GET /api/loop/check?path=<repository>&loop=<name>` answers what
     `murmurent loop check` reports for one loop. It runs only when asked,
     because the check reads the filed result tables again and may take time.
     `path` and `loop` must be a repository and a loop that the board itself
     lists. Anything else is answered "not found" (404), and a path taken
     from the request is never opened.
4. **What the board may show depends on the project's sensitivity.** The
   dashboard can be opened from another computer through a tunnel, and the
   routes that only read ask for no session, so the rule below is the
   protection. A project whose sensitivity is missing or unknown is treated as
   protected.

   | Shown | standard | restricted | protected, or unknown |
   |---|---|---|---|
   | the loop's name, its project, how much is left to people | yes | yes | yes |
   | the cycle and its stage | yes | yes | yes |
   | each memo's identifier, make or test, state, signed or not | yes | yes | yes |
   | the question; hypothesis or selection; the limit on cycles | yes | yes | no |
   | people: the lead, the designated members, who a memo is for, who signed, who a step waits on | yes | yes | no |
   | dates: due, signed on | yes | yes | no |
   | the design's state, the audit's verdict word, whether the loop record is signed | yes | yes | no |
   | the next step and the notes beside a memo, as `loop status` prints them | yes | yes | no |
   | how many returns a memo has, the standing return's verdict and outcome | yes | yes | no |
   | the context packs and the decision (its identifier, choice and outcome) | yes | yes | no |
   | what `loop check` says, sentence by sentence | yes | yes | no: only problem or note, and the record's path |
   | a memo's title; the audit's whole verdict line | yes | no | no |
   | the history lines of a record (who, when, what, and the reason typed) | yes | no | no |
   | a measured value, a row of a table, a sample's name, the text of a report, a design, a memo, an analysis or a decision, a count of rows or samples | never | never | never |

   The restricted column is what `loop status` and `loop memo list` print
   for such a project. The protected column is stricter than those commands:
   they print to the terminal of someone working in the repository, and the
   board answers a browser.
5. **Text from records is sent as plain text**, each line cut to 300
   characters (600 for a sentence of the check), with control characters
   replaced. The page shows it as text and builds no link from it.
6. **The page** is its own file, `docs/designer_dashboard/hifi-loop.jsx`. On
   top: a choice of loop (grouped by project) and of cycle (the current one
   to begin with), a refresh button with the time read, and a line of facts.
   Below: a scale from "people do the work" to "a model does the work" with
   the loop's place marked, then the four stages as four columns (Design,
   Make, Test, Analyze) with the current one marked. Each memo is a card;
   cards that wait on a person come first. Opening a card shows its history
   where the table above allows, and what its signature covers. A "check"
   button asks the check route and lists the problems and notes. The board
   hides itself when no repository on this computer has a loop.

### Where the build differs from the design

The design above was written before the code. These points were found while
building, and in each the more cautious reading was taken.

- **The record's word is `involvement`.** How much of a loop is left to
  people is the loop record's `involvement` (`people_led`, `shared`). Its
  `kind` is another thing: `hypothesis` or `selection`. The scale shows the
  first, and the facts line the second.
- **A request that only reads asks for no session.** The dashboard's session
  check (`dashboard/auth.py`) covers requests that change something. The
  watch panel's reading route is open, and the board's two routes are open in
  the same way. So the rule by sensitivity is the only protection, and it was
  made stricter for a protected project than the commands are.
- **A loop that cannot be read gives one fixed sentence.** The reason is not
  sent: a loop whose project cannot be read has no known sensitivity, and the
  reason may quote the record. The sentence names the command that prints
  the reason.
- **A restricted project shows no history lines and no memo titles.**
  `loop status` and `loop memo list` print neither.
- **The command on a memo's card comes from a short list beside the board.**
  `loop status` words the next step for the loop and for the design. For a
  memo, each command prints the next one when it finishes, and no function
  gives it. The list (`memo_next` in `dashboard/loop_board.py`) follows "One
  cycle, step by step" in the guide.
- **For a failed run the card shows one of the two commands**, the one that
  closes it as failed. Admitting a failed run needs a reason and a second
  designated member, and is in the guide.

### What is not built

- **No act from the board.** It sends, agrees, files, accepts and decides
  nothing. Each of those stays a command.
- **No view of another computer's loops.** The board reads the repositories
  on the computer the dashboard runs on.
- **No model-driven loops.** The scale shows that place as not available yet.
- **No request board and no core bookings** (step 4).
- **No live update.** The board reads again when you press refresh or load
  the page.
- **No person has yet looked at the page in a browser.** The routes were run
  for real against the worked example, and the page's file was checked by its
  tests and by reading. How it looks is not yet confirmed.

## What this does not do yet

- It does not run an agent or a model.
- It does not order, pay, ship or start an instrument.
- It does not post a request where other labs can see it.
- Its example data are invented. A real past experiment, written up with
  these records, should replace them once the group has chosen a pilot.
- No real return has been filed with it under a real data root.

## What the audit changed

| Finding | Change |
|---|---|
| M1. A sign-off covered less than it claimed. | One stamp per file; each stamp's coverage stated; `loop.md` signed by the lead; status worked out from stamps; the audit tied to the design's text. |
| M2. "No measured value in the repository" could not hold. | The table by sensitivity; one decision record and a pointer. |
| M3. The design template stopped few known failures, and the audit had no bench rules. | Twelve required sections; limits on cycles and repeats; the reference set; the adversary's bench rules in step 1. |
| M4. Work could leave the project with no agreement on record. | The agreement, counsel and lead's signature before `send`; export moved to step 4. |
| M5. `return`: order, recovery, paths. | The state first; a folder per return with the manifest last; no renaming; wider identifier scan; relative paths; cycles pinned to `append_only`. |
| M6. The format could not state a real control rule. | The raw signal, `censor`, the row key, named plate rules, a verdict per plate, the table of checks. |
| M7. "Accepted with a failed run" mixed two acts. | Three outcomes; no self-acceptance by default. |
| S1 to S10. | The two-part report; `model_driven` held back; the SEA rule; no `summary:` block; the Slack line; scope and order; inventory by name only; experiment creation moved to `core/`; the wider `ingest` fix; failed runs in `how_this_project_breaks.md`. |

## What the inspector and the security guard changed

After step 1 was built, the inspector (who tests code against what it is
supposed to do) and the security guard (who looks for what leaks) each went
through it. This is what changed. The guide, [`lab_loop.md`](lab_loop.md),
describes each in full.

| Finding | Change |
|---|---|
| A verdict typed over in a return's record was believed. | The verdict, the counts and every other fact of a return are read from its manifest under the data root. A record that disagrees with its manifest is a problem in `loop check` and stops `memo accept`, `analyze` and `decide`. Where the manifest cannot be read, those three refuse. |
| Someone who had left the project could still sign. | Every signing command asks, at the moment of signing, that the signer is named in the loop record and is a member of the project as its record stands. |
| A forged stamp on a closed memo was only a note. | It is a problem whenever the hash is wrong or the signer is not designated. The note is kept for a stamp that is intact, where only the assay format or the design changed after the result was in. |
| `decide --next` could sign and then fail to open the next cycle. | Everything that can refuse is asked before anything is written or signed. A decision that signed and then stopped is finished by running the same command again, which signs nothing twice. |
| Two returns filed at the same moment could both stand. | A second return must name the one it replaces. The lower number stands; the later command stops after taking its folder, and `loop check` reports two standing returns. A record is changed by one command at a time, through a lock file beside it. |
| A linked folder inside `--original` was followed. | Any link, as or inside what is named, is refused before a copy is made. A half-written copy left out of a folder is counted in the output. |
| An identifier joined to a name by an underscore was missed; a UTF-16 table hid everything from the scan. | The loop's scan also searches the text with underscores turned into spaces. A table that is not UTF-8 text is refused before anything is filed. |
| Typed lines reached the repository unscanned. | The question, a title, an agreement, a booking, a reagent, an amendment's reason, an audit's verdict line and report, and the lawyer's verdict line are all scanned. |
| A protected sample list could be written on a laptop. | The residency rule is asked wherever data is written under the data root: a new loop, a new cycle, a new memo, a return, a pack. |
| Small counts could be worked out from the totals beside them. | A protected project's record holds the verdict and no counts at all. |
| `assay check` printed row values in a protected project; a doubled column's name was printed. | Inside a protected project, or one whose sensitivity cannot be read, no row text is printed. A column name the format does not know is treated as text from the table. |
| A cell could send escape sequences to the terminal. | Control characters are replaced before anything from a table, a file name or a report is printed. |
| `protocol:` could name any file on the disk. | It must be a path inside the repository: no path from the top of the disk, no `..`, no link that leads out. |
| The guard hook was slow on long commands and could be passed by quoting. | It returns at once for a command that holds none of the signing words. It reads a command once from left to right, following quotes, substitutions and here-documents, so its time grows with the length and no faster. It sees a signing command between two quoted strings, split over two lines, or handed as a string to `bash -c`, `ssh`, `script`, `xargs`, `find -exec`, `tmux send-keys`, `expect` or `su -c`; the functions that really sign, in an inline script; an edit that completes a stamp line from a part; a stamp whose value is on the next line. It lets through a commit message in a here-document and a `grep` of a stamp line. |
| The plate rule `z_prime` passed a plate whose controls read the wrong way round. | The rule is met only when the mean of `high` is above the mean of `low`. Each control needs 3 wells, a format asking for fewer is refused, and identical control wells raise a flag. |
| A project's format saved as `.yml`, with capitals, as a link or as a folder was passed over in silence. | It is listed as "not read", and a command that needs that format refuses. |
| Signing a sent memo again set it back to approved. | Refused while its signature holds. |

### The inspector's second round

The inspector then tested the corrected build. This is what changed.

| Finding | Change |
|---|---|
| The guard hook hung on a short command: one pattern took 46 seconds on 134 characters, and no answer in time is a refused call for every member. | The class of fault is removed, not the pattern. A command is read once from left to right, cut into simple commands and words, and the signing words are looked for in order with plain loops, skipping options and assignments. Each regular expression left in the block is one class of characters, repeated or not, or a choice between fixed words, which cannot backtrack. A test builds over 5,000 awkward commands mechanically and requires each answer in under 0.2 seconds. |
| A return nobody filed was accepted: a folder, a manifest and a record made by hand. A manifest relabelled from `FAILED RUN` to `OK`, with the record changed to match, was believed. | A recorded verdict is never trusted. `memo accept`, `loop analyze` and, where the data root can be reached, `loop check` check the filed table again against the memo's assay format and sample list and compare the verdict and counts with the manifest's. They also require the line `loop return` wrote in the memo's history, with the same return number, verdict and manifest fingerprint. |
| The `memo`, `loop`, `cycle` and `return` lines of a return's record could be typed over. | `loop check` compares them with the file's name and folder and reports a mismatch; the acceptance, the pack and the decision stop on it. |
| A comment with an apostrophe hid a signing command from the hook. | An unquoted `#` at the start of a word begins a comment to the end of the line; comments are removed before quotes are read. |
| A signing command inside a string run by another program got past. | A string handed to `python -c`, `python - <<`, `Rscript -e`, `perl -e`, `ruby -e`, `node -e`, `watch`, `sbatch --wrap`, `srun`, `flock -c`, `sudo -i`, `docker exec`, `at`, `env -S` or `sg -c` is read, and the three words anywhere in it are enough. |
| A stamp written from inside the loop's own folder named no `loops`. | The hook uses the folder the session is in, which Claude Code sends with each call. |
| A filled stamp line in another YAML spelling (the one-line form in braces, a `?` key, an escaped key, a value two lines down) passed Write and Edit. | The text as it would be after the change is read with the reader murmurent uses for records, and refused when a stamp key has a value it did not have before. A text that names a stamp key and whose top part cannot be read, or that is over 1 MB, is refused. |
| A change of the project's lead voided what the former lead had signed; one sentence of `loop check` was garbled. | A signature holds when its fingerprint matches and the record's history shows the signing command wrote it. `loop check` gives a note that the lead has changed and that the new lead may sign again. The former lead signs nothing new as lead. The sentence now reads "under a loop record the lead has not signed as it stands". |
| A `decision.md` with empty stamp lines, left by an interrupted command, could not be signed or replaced, and `loop check` named a command that did not work. | Such a file is a draft. Running the command again replaces it (it is in the repository, not under the data root) and signs. A record with any stamp line filled in is never replaced. |
| The hook refused harmless work: a file under another project's folder called `loops`, a `group_by:` line, a `grep` of a stamp line with its output kept in a file. | A loop's record is a file named `loop.md`, `design.md`, `decision.md` or `analysis.md`, or a `.md` under `memos/` or `returns/`, below a `loops/<name>/` folder. A stamp key is exactly one of the three, as a whole key. A read whose output goes elsewhere is a read. |
| The loop's own name and the name of the predictions file reached the repository unscanned. | Both are scanned for the three identifier shapes. |

**Left as known limits, each stated in the guide.**

- *A filed table edited, or a whole return made by hand, outside any session
  before anyone signs.* Someone who, in a plain shell on the server, edits
  the filed table and rewrites the manifest, the record and the memo's
  history line to match is not caught. Neither is a return made wholly by
  hand with a history line typed to match. Only the signature and the file
  permissions on the server stand against that.
- *Two signers between the check and the signature.* The write of a signature
  is not under the record's lock, by decision. The inspector's case: two
  designated members sign one failed run with different outcomes in the same
  copy of the repository at the same moment. The later write wins, and the
  history holds both lines.
- *What the hook does not stop.* One paragraph, in place of a list that
  would keep growing: the hook reads a command's text and stops the forms it
  knows. It is there for an agent's mistake. A session that sets out to sign
  can still do so. Two examples: a program that is not on the hook's lists is
  handed the signing command as a string (an `awk` program that calls
  `system()`, `R` reading its input, the program's name held in a variable);
  or a signed text is written to another file and a second command copies it
  onto a record. What stands against that is `loop check`, the history of
  each record, and a person reading them.
- *The three identifier patterns.* They are shared with the rest of murmurent
  and are not widened here. Not seen: a number with no separator, with dots
  or slashes, with letters joined to it, `MRN:12345` and its like, and a
  number split across two cells of a table.

### The inspector's third round

The inspector tested the second round's fixes and found ten more things in
the hook and one in the second check of returns.

| Finding | Change |
|---|---|
| A record of 425 characters made the hook hang: a stamp value written as a chain of YAML anchors and aliases is small as text and enormous as a value, and the hook turned it into text. | A loaded value is never turned into text and never walked. A stamp line is filled by any value but nothing and an empty text, decided by the value's kind and length. A top part that uses an anchor or an alias is refused before it is loaded, with its own sentence. The load itself is bounded whatever the text says: by size (32,000 characters), by depth (20 levels, counted from brackets and indentation before loading) and by the absence of aliases. |
| An Edit or MultiEdit tried on a copy could use time and memory without end, and raised out of the hook. | The size the text would have is worked out from counts before each replacement; a record whose text would pass 1 MB at any step is refused, and so is a call with more than 200 edits. Running out of memory or of depth is a refusal, never an error. |
| Time still grew with the square of the length: an option or `NAME=value` ending in the program's name counted as the program. | Such a word is not the program. The words of a simple command are walked once, remembering how far along "program, `loop`, verb" they have come. A test builds these shapes at 100, 200 and 400 thousand characters and requires growth in step with length. |
| After an assay format changed, following the message's own advice (file the table again as a correction) left the cycle stuck. | Only the return that stands for its memo has its table checked again. A replaced return is listed beside its memo as replaced, and by which, and its table is not read. The memo's signature, which covered the format as it was, is compared with what any return of the memo recorded as signed, so it is a note and not a problem. After the correction is accepted `loop check` is clean and `loop analyze` goes on. |
| An Edit that makes a new record passed with spellings that Write refused. | With no file there and nothing to replace, the new text is judged as a Write of it. |
| A record reached through a symbolic link passed. | Write, Edit and MultiEdit resolve the target before deciding whether it is a record. In a command, a bounded number of words that name existing paths are resolved the same way; no folder is walked. |
| `Loops/x/loop.md` and `loops/x/Memos/...` passed. | The folder names `loops`, `memos` and `returns` are compared without regard to letter case, as the file's name was. |
| A `cd` into a loop's `memos` folder and then a bare file name passed. | The folder a command is in is followed through `cd` and `pushd` within one command line, starting from the session's own, and each file word is judged against it. After a `cd` that cannot be followed (a variable, a substitution), a command that names a stamp key and writes is refused. |
| Editors the list lacked: `yq -i`, `sd`, `sponge`, `gsed -i`, `ruby -pi -e`, `git -C . apply`. | The rule is turned round for this case. In a command line that names a stamp key, a simple command that names a record (or a pattern or folder that covers records) is refused unless its program is one of a short list that only read and its output does not go into a record. A script saved to a file and run by Python or Rscript is let through as before: what it does is not in the command's text, which is a stated limit. |
| The shell reader misread an escaped apostrophe in `$'...'`, a `#` inside `${...}` and inside a `[[ ... ]]` pattern, a here-document ended by a quoted word with a space, and the program's name written `$'...'` or `$"..."`. Shells and near-shells were missing from the list of runners. | Each misreading is mended. Added as a group: `tcsh`, `csh`, `ash`, `mksh` with `-c`; `pypy -c`; `runuser -c`; `nix-shell --run`; `bash -s`; `bash /dev/stdin`; `python -m` joined to the name; `trap '...'`; `source <(...)`. Left as limits: an `awk` program that calls `system()`, and `R` reading its input. |
| Found in review during this round, not by the inspector: a record whose top part could not be parsed quoted itself in the error. The parser's own text carries the lines around the fault, and `loop check`, `loop status`, a Slack line and the dashboard passed it on. | `error_kind` in `core/loop_records.py` names an error by its kind and its line and column, never by its text. It is used wherever the loop's core reported an error from reading a record, a project's record, a manifest or the operating system. A table that is not CSV is reported by its line number. A test plants a string on and around the broken line of each kind of record and looks for it in every message, in a standard, a restricted and a protected project. |

The inspector's third round did not reach the smaller fixes of the second
(the former lead's signature, an unsigned decision that is run again, the four
lines of a return's record, the scan of the loop's name). Those rest on this
build's own tests alone.

### The inspector's fourth round

The inspector tested the third round's fixes: mostly how long the guard takes,
then ordinary work it refused, then what a signature is trusted for.

| Finding | Change |
|---|---|
| Time and memory grew with the square of the length for `${` opened thousands deep: each level was copied into the one around it. | `${` inside `${` is followed 16 deep. A command that goes deeper and holds a hint word is refused with its own sentence. Up to that depth the time and the memory grow in step with the length. |
| Time grew with the square of the length for many `awk` beside many quoted sentences: every `awk` looked through every sentence. | Whether a quoted sentence holds `>` or `system` is worked out once for the command line. |
| Linear, but past two seconds well under 1 MB: every word was joined, as text, to every folder a `cd` had named; every `tee` asked about the forty words after it. | A folder is kept as a list of its parts, in lower case, and a word is tried against the folders only when it could name a record. Each word is asked about once for `tee` and `dd`. As the backstop there is one ceiling: a command longer than 128,000 characters that holds a hint word is refused unread, with its own sentence. A command with no hint word is never read and never refused for its length. 128,000 and not less, because the inspector's third round holds commands of 100,000 characters that must be read and allowed; at 128,000 the slowest shape found takes about a third of a second on a busy server. |
| The suite's own timing test failed once on a busy server. | Every timing test of this build takes the best of five runs, compares growth across sizes with a margin of four times for twice the text, and has no limit under five seconds. |
| A reader's output sent to a file that is not a record was refused (`grep approved_by memos/C01-T1.md > status.txt` from inside a loop's folder). | The place a command writes to is judged against the folders the command line goes into. A file that is not a record is allowed. A file named as a record with more after the name (`loop.md.new`) is still judged as the record, as before. |
| A pattern that can match no record was refused from inside a loop's folder (`nb/*.ipynb`, `../../tests/test_*.py`). | A pattern is not a record when what follows its last wildcard is the end of another kind of file's name, or when it leads out of every `loops` folder. For a program that runs code (`python -m`, `python -c`, a shell) only the second holds, which keeps a refusal the inspector had pinned. |
| The script of a `sed` was taken for a folder (`s/a/b/` ends in a slash). | The words after `sed` that are its script are not judged as files: the word after `-e` or `-f`, or else the first word that is not an option. |
| `git stash && grep approved_by <record>; git stash pop` was refused. | `git stash pop` and `git stash apply` are no longer counted as writing a record: like `git checkout` and `git restore` they write no text that is in the command line. `git apply`, `git am` and `git stash push <record>` are refused as before. |
| A `RecursionError` out of the hook on input nested 200,000 deep. The same code is on `main`. | Caught where the hook reads its input: the call is refused with one sentence. Nothing else in the watch-profile part changed. |
| A cycle could be decided over a memo changed after it was signed: the memo's text was changed once its result was back, a correction was filed, and `memo accept`, `loop analyze` and `loop decide` went through. Only `loop check` said so. | `loop return --supersedes`, `memo accept`, `loop analyze` (both forms) and `loop decide` stop when the memo itself is not what was signed. What changed is read off the parts each return records (`signed_parts`: the memo, the format, the design): the return whose recorded parts give the fingerprint in the memo's signature says what was signed. Only a changed format or design leaves the correction route of the third round open. Every return this build has ever written records those parts, so no record already written is treated differently. Where no return's parts give the memo's fingerprint (a stamp typed over by hand), the two cannot be told apart and the memo counts as changed. A memo whose result is back is not signed again, so the way on is to put the memo back, or to write a new memo. |

Not changed, and stated in the guide's known limits: commands that only read
and are still refused beside a signature line (`find -exec grep`, a `while
read` loop fed from a record, `yq`, `chmod`, `zip`, `git stash push <record>`,
`tar`); a file that looks like a record below any folder named `loops`, test
fixtures included; and the 64 links the guard follows in one command.

**Found by the inspector in the part of the hook that guards the watch
profiles, older than this change, and not touched by it.** Both are for
whoever keeps that part.

- The pattern `_FILLED_STAMP` is slow on a stamp key followed by a very long
  run of blanks. At 200,000 blanks the hook does not answer in time.
- An Edit or MultiEdit of a watch profile whose `edits` value is a number
  raises `TypeError`, where the hook should refuse or allow.

What the guard hook is, stated once: **it stops an agent's mistake.** A
session that sets out to sign can: by a script saved to a file and then run,
by a program the hook does not know handed the command as a string, by a
signed text copied onto a record in a second command, or by a command written
so that its words are not there to read. Who signs is
whoever `MURMURENT_USER` or `~/.murmurent/user` names on the computer where
the command runs, and a stamp does not prove to another computer who signed.

Known limits that stay from the first round, each stated in the guide:
original files are screened by name only; formula cells are filed as
returned; there is no size limit on a returned file; a return's record names
the computer; and for restricted and protected projects the fingerprints of
the report's two parts are committed.

## Open decisions

1. The names: loop, cycle, job memo, assay format, context pack.
2. For work leaving a project that spans labs, whose signature is needed: the
   project's lead (as built), the sending lab's PI, or both.
3. Whether restricted bench data may be filed on a laptop. Murmurent's
   residency rule allows it today; the loop follows that rule.
4. For a restricted loop, when the lead releases numbers into the decision
   record, which is published with the project.
5. Whether a model that starts bench work is an exception to "no central
   orchestrator", and who decides.
6. The three starting formats, the shared columns and the three plate rules.
7. Who finishes retiring the SEA.

## Where the first build differs from this plan

Step 1 is built (the guide is [`lab_loop.md`](lab_loop.md)). The plan above is
kept as it was approved, apart from the sentence about read-only copies in
"Returning a result" and the section "What the inspector and the security
guard changed", which was added after the build. Where the code differs, the code is what runs, and each
difference is listed here with its reason.

**Statements in the plan that the repository contradicts**

- The plan says `decide` sets the notebook's `analysis_status`, "which may be
  `inconclusive`". In `core/notebook.py`, `inconclusive` is a value of
  `status` (with `complete` and `failed`), and `analysis_status` is one of
  `not_started`, `examined`, `concluded`. So `decide --outcome
  complete|failed|inconclusive` sets `status`, and sets `analysis_status` to
  `concluded`.
- A plate rule that names the column it reads cannot call that setting `on`:
  YAML reads a bare `on` as the value true. The setting is `column`.

**Added, because the plan left it open**

- `murmurent loop memo counsel <memo> --verdict "..."` records the lawyer's
  line with the fingerprint of the sample list it covered. The plan requires
  the line and names no command that writes it.
- A make memo may name no assay format. Its return then has no table, only
  original files, and its verdict is `NO TABLE`, which may be accepted or
  closed as failed.
- For work outside the project, a designated member may record what the
  outside party said (`agree`, `propose`, `start`), and the line says on whose
  behalf. A core or a remote laboratory has no murmurent login.
- `analysis.md` carries two more lines: `exclusions` (the file of excluded
  rows, or `none`) and `packs` (each pack built, with its fingerprint), so
  that a computer without the data can still see that a pack exists.
- A line a person types that is kept in the repository (a reason, a proposed
  change) is refused when it holds one of the three identifier shapes.
- `MURMURENT_LOOP_SLACK=off` turns the Slack lines off on a computer.

**Narrower or stricter than the plan**

- The second part of the researcher's report, the reading, is kept under the
  data root for every project, the standard ones included. In the repository
  it would be in plain sight of whoever writes the analysis, which is what
  the two packs exist to prevent.
- A protected project's sample list and predictions are kept under the data
  root, written in the memo as `data:<path from the data root>`. They start
  under `modifiable/` because a draft changes; the memo's signature covers
  the file where it is, and each return files a copy of the list as signed.
- "A second designated member" for admitting a failed run is read as: a
  designated member who neither did the work nor filed the return, also in a
  loop with `self_accept: true`.
- `memo accept` is refused while the design's signature is broken, as
  `return`, `analyze` and `decide` are.
- `--next` or `--repeat` past `max_cycles` is refused, not recorded as a
  deviation: the lead signed that limit, and raising it is the lead's act.
- `max_repeats` counts cycles that ended in `--repeat`, in a row. A memo
  repeated inside a cycle (`memo new --repeat-of`) is not counted against it.
- For a protected project a return's record holds the verdict and no counts
  at all. The plan withholds counts under six; written beside the totals, a
  withheld count can be worked out from them.
- The plate rule `z_prime` is met only when the control named `high` reads
  above the one named `low`, in the column the rule reads. `high` and `low`
  describe the signal, not the biology. Each needs 3 wells, and identical
  control wells raise a flag. The formula and the 0.5 limit are the usual
  definition (Zhang, Chung and Oldenburg 1999,
  doi 10.1177/108705719900400206).
- A table that is not UTF-8 text is refused, not given a verdict of `NOT
  ACCEPTED` and filed: read as UTF-8 it would pass the identifier scan
  unread.
- A second return on a memo must name the one it replaces, also when the
  first is still unsigned.
- A corrected return (`--supersedes`) is taken only while the return it
  replaces is the standing one and nobody has signed it.

**Looser than the plan**

- A return whose table is `NOT ACCEPTED` posts no Slack line when the memo's
  state did not change.
- An interrupted return, an interrupted pack, a draft memo and a draft design
  that nothing rests on are notes in `loop check`, not problems, so a loop in
  progress checks clean. A problem is a record that is out of order.
- When a memo's result is in and its signature no longer holds only because
  the assay format file or the design changed afterwards, `loop check` gives a
  note: the return records what was in use. A change to the memo itself stays
  a problem, and so does a stamp whose hash is wrong or whose signer is not
  designated.

**In the plan and not enforced by any check**

- For a restricted project the plan asks for coded sample identifiers in the
  repository, with the key under the data root, and for the numbers of the
  analysis to stay under the data root until the lead releases them. Nothing
  can tell a code from a name, or a released number from an unreleased one, so
  these two are the members' to keep. The three-pattern scan runs on every
  sample list at return.
- The reference set is a file in the repository for every project. It must
  hold no sample that came from a person.
- "The analysis must answer each point" of the researchers' reports: the
  check looks for the sections, not for the answers.
