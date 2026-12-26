# Lab in the loop

A **loop** is a project's question worked in repeated **cycles**. Each cycle
has four stages: design the experiment, make what is needed, test it at the
bench, analyze what came back. Murmurent keeps the records of each stage, checks
them, and files the results. A named person signs each stage before the next
one starts.

This page is the guide to what is built. The design behind it, with the
reasons, is the [build plan](lab_loop_plan.md).

**What murmurent does here, and what it does not.** The commands record where
the loop stands and check that the records are in order. They never start an
agent, a model or an instrument, they never order or ship anything, and they
never sign for you. You ask the agents for help in your own session, as you do
today.

## Frontmatter

| Word | Meaning |
|---|---|
| **loop** | One question, worked in cycles. It belongs to a project and lives in the project's code repository, under `loops/<loop>/`. |
| **cycle** | One round of design, make, test, analyze. Each cycle is also one experiment folder (`exp/<n>_<loop>_c01/`), with its notebook. |
| **design** | The written plan of a cycle. The adversary audits it, then a designated member signs it. |
| **job memo** | The written request for one piece of bench work: what to make or measure, on which samples, by which protocol, by whom, by when. `C02-T1` is the first test memo of cycle 2; `M` marks a make memo. |
| **assay format** | A short file that says what a returned result table for one kind of assay must look like, and the rule that fails a plate. |
| **return** | What came back for a memo: the result table, the original instrument files, and the researcher's report. |
| **context pack** | One folder that gathers everything the analysis of a cycle rests on. |
| **designated members** | The members of the project who may sign designs, memos, returns and decisions for this loop. The project's lead names them in the loop record. |
| **fingerprint** | The SHA-256 of a file or a record: a short code that changes when the content changes. |

## Who signs what

A signature is three lines in a record (`approved_by`, `approved`,
`approved_hash`), written by a command that shows you what you are signing,
asks, and refuses when nobody is at the terminal. Each signature covers a
stated set of things. If any of them changes afterwards, the signature no
longer holds, and `murmurent loop check` says so.

| Record | Who signs | Command | What the signature covers |
|---|---|---|---|
| the loop record, `loop.md` | the project's lead | `murmurent loop approve <loop>` | the question, the kind, the designated members, the limits, the budget, the stopping rule, and the reference set |
| a cycle's design | a designated member | `murmurent loop approve <loop> --design` | every section, the loop record, and the audit |
| a memo | a designated member; the lead for work that leaves the project | `murmurent loop approve <loop> --memo C01-T1` | the memo, its sample list, its protocol file, the assay format file in use, and the design |
| a return | a designated member who is not the person who did the work | `murmurent loop memo accept C01-T1` | the return's manifest, its verdict, and the outcome chosen |
| a cycle's decision | a designated member | `murmurent loop decide <loop> ...` | the decision, its list of evidence, and the analysis |

Three things follow from this.

- **A status word in a file is never believed.** Whether a record is signed is
  worked out from its signature every time.
- **Signing is yours to do, in a terminal.** A Claude Code session that runs
  `loop approve`, `loop memo accept` or `loop decide`, or that writes a filled
  signature line into a loop's record, is refused by the approval guard, the
  same hook that guards the watch profiles. A loop's records are the files
  named `loop.md`, `design.md`, `decision.md` and `analysis.md`, and every
  `.md` file in a `memos` or `returns` folder, below a `loops/<loop>/`
  folder. The guard stops an agent's mistake. It does not stop a session
  that sets out to sign (see "Known limits"). So read `loop check` and the
  history of each record, not only the fact that a signature is there.
- **Who you are is read at the moment you sign.** The signer must be named in
  the loop record and must be a member of the project as its record stands
  that day. Someone who has left the project signs nothing more, and `loop
  check` reports a loop record that still names them, for the lead to settle.
- **A signature stands when the project gets another lead.** What the lead
  signed (the loop record, a memo for work that leaves the project) holds as
  long as its fingerprint matches and the record's history shows that the
  signing command wrote it. `loop check` gives a note that the lead has
  changed since, and the new lead may sign the record again. The former lead
  signs nothing new as lead.
- **One person does not fill every role.** By default the person who did the
  bench work does not accept their own return. A loop run by a single
  researcher sets `self_accept: true` in the loop record, which the lead signs
  with the rest of it.

What a signature does and does not show:

- Who is signing is whoever `MURMURENT_USER`, or the file `~/.murmurent/user`,
  names on the computer where the command runs. Anyone who can set that on
  their own computer can sign as that person. A signature guards against a
  mistake; it does not prove to another computer who signed.
- Every command that changes a record waits its turn, so that two commands at
  the same moment do not lose each other's line. The one exception is the
  write of a signature itself, which is not under the record's lock. Signing is
  one person at a terminal, so two at once is unlikely. It can happen, and
  "Known limits" gives the case.

## Before you start

- The loop belongs to a **project with a record** in the lab records
  repository. The record must state its `sensitivity` (`standard`,
  `restricted` or `protected`). A project with no sensitivity on record is
  refused; it is not treated as standard.
- The **data root** must be set (`$MURMURENT_DATA_ROOT`) on the computer where
  you file data. No loop command falls back to a folder in your home directory.
- Run the commands from inside the project's code repository, or name it with
  `--repo`.

## One cycle, step by step

The example loop is called `compound_viability`.

### 1. Start the loop

```bash
murmurent loop new compound_viability --designated @lead --designated @member \
    --question "Does compound class X reduce viability more than vehicle at 10 uM?"
```

This writes `loops/compound_viability/loop.md`, an empty `reference_set.csv`,
and cycle 1 with its experiment folder. Then:

1. Fill in `loop.md`: the budget, the stopping rule, a paragraph on what the
   loop is for.
2. Fill in `reference_set.csv`: the samples of known behaviour that are run in
   **every** test memo, so that a drift between runs can be seen.
3. The project's lead signs: `murmurent loop approve compound_viability`.

`--kind selection` is for a loop that chooses candidates to make and test.
`--involvement shared` is for a loop in which a statistical model named in the
design interprets the results and members review (see "How much is left to
people" below).

### 2. Write the design and have it audited

```bash
murmurent loop design compound_viability
```

This writes `cycle_01/design.md` from a template and prints which agent to ask
for what. Every section must have content. "None, because ..." is content; an
empty section is not. The sections are: the hypothesis or selection goal;
sampling, with the unit of analysis; measurement; controls and the reference
set; layout and randomisation; blinding; exclusion rules; model and analysis;
the decision rule; what is requested. From cycle 2 there is also "Changes since
the last cycle", and a selection loop adds "Confirmation".

When the design is written, ask the adversary to audit it. It checks a bench
design against eight rules (controls, the unit of analysis, layout, blinding,
exclusion rules fixed in advance, repeated looks, confirmation, and a model
judged only on its baseline arm). Then record the audit:

```bash
murmurent loop audited compound_viability \
    --verdict "Questions: the unit of analysis is the well, not the culture" \
    --report outputs/adversary/design_audit_1.html
```

`--verdict` takes the first line of the adversary's reply. A copy of the report
is kept with the cycle. Then a designated member signs:

```bash
murmurent loop approve compound_viability --design
```

The signature is refused when there is no audit, when the design has changed
since it was audited, and when the verdict is `Reject`. With `Questions`, the
verdict is shown before you are asked.

### 3. Write a memo and send it

```bash
murmurent loop memo new compound_viability --stage test --assay plate_viability \
    --assign @bench --due 2027-01-15 --protocol protocols/viability_3.md \
    --reagent resazurin --reagent DMSO
```

This writes `cycle_01/memos/C01-T1.md` and its sample list,
`C01-T1_samples.csv`, which starts with the reference set. Fill in the memo's
five lines (`Why`, `Samples`, `Controls`, `Return`, `Ask first`) and add your
samples to the list. `--protocol` names a file inside the repository by its
path from the top of the repository; a path that starts at the top of the
disk, one with `..`, or a link that leads out of the repository is refused.
Then:

```bash
murmurent loop approve compound_viability --memo C01-T1    # a designated member, in a terminal
murmurent loop memo send C01-T1
```

`send` compares the memo's reagents with the lab's stock, by name, and tells
you what is missing. The person the memo is for then answers:

```bash
murmurent loop memo show C01-T1      # what is asked, and the first line of the table to send back
murmurent loop memo agree C01-T1
murmurent loop memo start C01-T1
```

or challenges the protocol, with a reason:

```bash
murmurent loop memo propose C01-T1 --change "read at 48 h" --reason "cells overgrow by 72 h"
```

A designated member answers a proposal by changing the memo and signing it
again, after which it is sent and agreed again, or by declining it. A memo
that has gone out and whose signature still holds is not signed again: nothing
has changed, and signing would set it back to approved. Either party may
decline an open memo: `murmurent loop memo decline C01-T1 --reason "..."`.

Every line you type that is kept in the repository (a question, a title, an
agreement, a reason, a verdict line, and the text of an audit report that is
copied in) is searched for the three identifier shapes described under step 4,
and is not recorded when it holds one.

**A repeat of bench work is always a new memo**: `murmurent loop memo new
--repeat-of C01-T1 --due ...` starts one from the old memo's text and sample
list.

### 4. Return the result

The researcher brings back three things: the **result table** (a CSV in the
memo's assay format), the **original files** from the instrument, and a short
**report**. On the computer where the data root is:

```bash
murmurent loop return C01-T1 result.csv --original reader_export.xlsx --report report.md
```

In order, the command:

1. checks that the memo is agreed or in progress, and stops if not, before
   anything is read;
2. requires the data root, and refuses to file a protected project's data on a
   laptop;
3. checks that you are the person the memo was for, or a designated member;
4. refuses a table that is not UTF-8 text, and tells you to save it as UTF-8
   CSV. A spreadsheet's "Unicode text" is another encoding (UTF-16), in which
   the next step would see nothing;
5. scans every text cell, the file names, the report and the sample list for
   three shapes of identifier (health card, medical record and social
   insurance numbers), before printing any of it. A number joined to a name by
   an underscore (`export_999-888-777_plate1`) is found too. Outside a
   protected project it stops if it finds one. This is three patterns, not a
   test for patient information, and original files are screened by their
   names only: what is inside an instrument's file is not read;
6. checks the table against the assay format and gives a verdict (below);
7. files the originals under `immutable/<project>/<experiment>/C01-T1/return_1/`
   under their own names, and the table, the report and the sample list as
   signed under the same path in `append_only/`. Each file is created so that
   nothing already filed can be replaced, and each copy is checked against its
   source. The command asks for the copy to be read-only, which some network
   filesystems ignore; the rule that nothing is replaced does not depend on it;
8. writes `manifest.json` last. A return folder with no manifest is an
   interrupted return: `loop check` reports it, nothing uses it, and running
   the command again takes the next number;
9. writes the record `cycle_01/returns/C01-T1_r1.md` in the repository, marks
   the cycle's notebook as running, and posts one line to Slack.

The originals are filed **whatever the verdict**. A failed run is evidence.

`--original` takes a file, or a folder whose sub-folders are kept. A link, as
the file, as the folder or anywhere inside the folder, is refused before
anything is copied: name the file or folder itself. A half-written copy that
an earlier filing left inside a folder (a hidden name ending in `.partial-`
and twelve characters) is left out, and the command says how many were.

The record in the repository is a **copy** of the manifest under the data
root. The verdict, the counts, who filed the return and what it replaces are
always read from the manifest. A record that was edited by hand and no longer
says what its manifest says is a problem that `loop check` reports, and it
stops the acceptance, the pack and the decision until the line is put back.
For the same reason a return is accepted, analysed and decided on a computer
where its manifest can be read.

**The manifest is not believed either.** A verdict is what the check gives,
not what a file says it was. So `memo accept`, `loop analyze` and, wherever
the data root can be reached, `loop check` do three things with every return
before they rely on it:

- they **check the filed table again** against the memo's assay format and
  sample list, and compare the verdict and the counts with the manifest's;
- they look in the memo's history for the line `murmurent loop return` wrote
  when it filed the return, and compare its number, its verdict and the
  manifest's fingerprint with what is there now. A return folder and a record
  made by hand have no such line, and are not a return;
- they compare the `memo`, `loop`, `cycle` and `return` lines of the record
  with the file's name and folder.

`memo accept` and `loop analyze` refuse on any difference, and `loop check`
reports it as a problem. Only the return that stands for its memo has its
table checked again. A return that a correction replaced is kept as it was
filed, nothing rests on it, and its table is not read; `loop check` lists it
beside the memo as replaced, and by which return.

If the assay format file was changed after a return was filed, the table
cannot be checked again as it was. An unsigned return is then not accepted,
and the message gives the two ways on: put the format back, or file the table
again as a correction (`--supersedes 1 --reason "..."`), which is checked
against the format as it now is. After the correction is accepted, `loop
check` is clean and the cycle goes on; it notes beside the memo that the
format changed after the memo was signed. A return already signed keeps its
signature, with the same note.

**A correction puts right a format that changed. It does not stand in for the
memo's signature.** A memo's signature is one fingerprint of three things: the
memo itself (its fields, its text and the files beside it), the assay format
file, and the design. Each return records the three as they were when it was
filed, so murmurent can tell which of them changed afterwards. If only the
format or the design changed, the correction above is the way on. If the memo
itself was changed after it was signed, then `loop return --supersedes`, `memo
accept`, `loop analyze` (with or without `--with-reading`) and `loop decide`
all stop, with the sentence `loop check` gives: the memo's signature is
changed since it was signed. A memo whose result is back is not signed again.
Put the memo back as it was signed (`git diff` and `git log` show what
changed), or write the changed work as a new memo (`murmurent loop memo new
--repeat-of`). The same holds where it cannot be told which of the three
changed: the fingerprint in the memo's signature is not one that any return
of the memo recorded.

What this does not cover is in "Known limits": the filed table itself edited,
or a whole return made by hand, outside any session before anyone has signed.

| Verdict | Meaning | What happens |
|---|---|---|
| `OK` | the table meets the format | waits to be accepted |
| `OK WITH FLAGS` | it does, and something is listed: a requested sample missing, a row flagged at the bench | waits to be accepted; flagged rows are kept, never dropped |
| `FAILED RUN` | a plate failed its control rule | waits to be closed as failed, or admitted with a reason |
| `NOT ACCEPTED` | the table cannot be read as the format: a missing column, an unknown unit, a row for another memo | the memo stays in progress; correct the table and return it again |

The command exits 0 for the first two, 3 for `FAILED RUN` and 1 for `NOT
ACCEPTED`.

A second return on a memo that already has one waiting is only a **corrected
file**, and must say so: `--supersedes 1 --reason "the wrong export was sent"`.
The first return stays where it is. If two people return a result to one memo
at the same moment, the lower number stands. The later command stops once it
has taken its own folder and seen the other, and files nothing. Should both
ever be filed, `loop check` reports the two, and the acceptance waits until a
person has decided what becomes of the second.

Murmurent treats a computer as a laptop unless its host name ends in "server"
or `MURMURENT_MACHINE_ROLE=host` is set.

### The researcher's report

The report is a text file with two headings, kept apart on purpose.

```markdown
## Deviations and observations

The plate was read 20 minutes late. Column 12 looked dry.

## Reading

The compound looks active from 3 uM. I trust plate 1 more than plate 2.
```

The first part goes into the context pack, and the analysis must answer each
point. The second part, what the researcher thinks the result shows, is held
back until the primary analysis is written. Each is then written without
sight of the other, and both are on record.

### 5. Accept the return

A designated member who did not do the work, in a terminal:

```bash
murmurent loop memo accept C01-T1                    # an OK or OK WITH FLAGS table
murmurent loop memo accept C01-T1 --close-failed     # a FAILED RUN, kept out of the primary analysis
murmurent loop memo accept C01-T1 --admit-despite-failure --reason "..."
```

| Outcome | For | Effect |
|---|---|---|
| accepted | `OK`, `OK WITH FLAGS` | the table enters the analysis |
| closed as failed | `FAILED RUN` | kept and counted, out of the primary analysis; a row is added to `how_this_project_breaks.md` |
| admitted despite failure | `FAILED RUN` | a recorded deviation: the primary analysis is reported with and without it. Signed by a second designated member, one who neither did the work nor filed the return, with a written reason |

### 6. Build the context pack and write the analysis

When every memo of the cycle has reached its end (accepted, closed, admitted or
declined):

```bash
murmurent loop analyze compound_viability
```

This builds `append_only/<project>/<experiment>/context_pack_1/`: the question,
the signed design and its audit, every memo and every return of the cycle with
its final state, each admitted table, failed runs kept apart, the first part of
each report, the protocol changes, earlier decisions, and a fingerprint for
every file. Before it gathers anything it checks every file a return recorded
against its fingerprint, and stops if one is missing or changed. A pack is
never overwritten: building again makes `context_pack_2`.

The command then prints where the pack is and what the design says to do with
it. **It starts no agent and no model.** You write `cycle_01/analysis.md`, with
the blacksmith if you like. It must contain:

- **Counts**: a table of what was requested, returned and excluded, with the
  reason for each exclusion;
- **Deviations from the design**: each point of the reports answered, each
  amendment of the design made after data (with its date), each failed run
  that was admitted (by its memo);
- **Primary analysis**, twice: with flagged rows kept, and under the exclusion
  rules;
- the `exclusions` line at the top: the file of excluded rows (row, rule, who)
  under `append_only/`, or `none`.

Once the primary analysis is written:

```bash
murmurent loop analyze compound_viability --with-reading
```

builds a second pack that adds each researcher's reading. The analysis then
gains a section **Comparison with the researcher's reading**.

### 7. Decide

A designated member, in a terminal:

```bash
murmurent loop decide compound_viability --next --reason "The rule's first outcome was met: ..."
murmurent loop decide compound_viability --repeat --outcome failed --reason "..."
murmurent loop decide compound_viability --stop --outcome inconclusive --reason "..."
```

`--next` goes on to the next cycle, `--repeat` repeats this one as the next
cycle (its design starts from this cycle's, and is audited and signed again),
and `--stop` ends the loop. The command writes and signs
`cycle_01/decision.md`, with the header every decision record in a project
carries and the evidence named by file and fingerprint, writes a pointer under
`decisions/`, sets the notebook's `status` to `--outcome` (`complete`, `failed`
or `inconclusive`), and opens the next cycle.

- A repeat beyond `max_repeats`, or after a cycle with no failed run, is
  recorded with the decision as a **deviation**, and all runs are analysed
  together.
- `--next` or `--repeat` past `max_cycles` is refused. The lead signed that
  limit; the lead raises it and signs the loop record again, or the loop
  stops.
- Everything that could stop the next cycle from opening is asked **before**
  you are asked to sign: the limit above, a folder already standing where the
  next cycle's folders would go (in the repository or under the data root),
  a data root that cannot be written to. A refusal at that point has written
  and signed nothing.
- If the command signs and then stops before the next cycle is open (a lost
  connection to the data root, say), run the same command again. It opens the
  cycle and signs nothing a second time. `loop check` says so until you do.
- If the command stops after it has written `decision.md` and before it has
  signed it (the terminal closed, say), the file it left has three empty
  signature lines and is a draft. Run the same command again: it writes the
  record afresh and signs it. `loop check` names the command until you do. A
  decision record with any signature line filled in is never replaced.

## Where things stand

```bash
murmurent loop status [<loop>]     # the cycle, the stage, each memo, who it is waiting on, what comes next
murmurent loop check [<loop>]      # every record against its rules; exits 1 on a problem
murmurent loop memo list <loop>
```

`check` separates a **problem** (a record that is out of order: a signature
that no longer holds, a file that changed, a missing field) from a **note** (a
draft, an interrupted return, something worth knowing). Only a problem makes it
exit 1. `status` also shows the running count of primary tests across all
cycles, from each design's `comparisons` line: every cycle is another look at
the same question.

A record, a manifest or a table that cannot be read is reported by the kind of
error and the line where it was found, for example `its front matter could not
be read (ScannerError at line 7, column 3)`. The message never repeats the
file's own lines. What `check` and `status` print is copied into a terminal's
history, a Slack line and the dashboard, and a broken line of a record may be
exactly the text the project keeps under the data root.

## On the dashboard

The dashboard (`murmurent dashboard --hifi`) has a panel called **Lab in the
loop**. It shows, as a board, what `murmurent loop status` prints for every
loop in the repositories on this computer. The panel is not drawn when no
repository on this computer has a loop.

**The board only reads.** It has no button that signs, sends, files, accepts
or decides anything. Each of those stays a command you type in a terminal.
Where a step is waiting, its card says who it waits on and shows the command,
with a "copy" button beside it.

From the top of the panel:

- **Loop and cycle.** Choose a loop (they are grouped by project) and a cycle.
  The current cycle is shown first, and earlier cycles can be looked at.
  "refresh" reads the files again; the board does not update by itself.
- **The facts.** The question, the lead, the designated members, and whether
  the loop record is signed.
- **The scale.** A line from "people do the work" to "a model does the work",
  with this loop's place marked (its `involvement`, see "How much is left to
  people" below) and one sentence on who signs. The place for a loop in which
  a model starts bench work is on the scale and marked "not available yet".
- **The four stages**, as four columns: Design, Make, Test, Analyze. The
  stage the cycle is in is marked "now".
    - *Design*: whether the design is written, audited (with the audit's
      verdict) and signed, by whom and when.
    - *Make* and *Test*: one card for each memo, with its identifier, who it
      is for, the due date, its state, whether its signature holds, and what
      came back (how many returns, the verdict, the outcome). Memos that
      still wait on someone come first.
    - *Analyze*: the context packs and the decision.
- **A card's detail.** "history and signature" on a card opens, in place, the
  record's history lines (who, when, what) and what its signature covers,
  from the table in "Who signs what" above.
- **"check this loop".** Asks what `murmurent loop check` reports for the
  loop and lists the problems and the notes, with the time it took. It runs
  only when you press it, because the check reads the filed result tables
  again. It changes nothing.

**Which repositories are read.** The ones the dashboard's "Projects and
repos" panel lists as ready on this computer. A repository cloned since that
list was last made appears after that panel's own refresh.

**What is shown depends on the project's sensitivity.** The dashboard can be
opened from another computer through a tunnel (see
[Remote dashboard access](remote_dashboard.md)), so the board shows less than
the commands print in your own terminal.

| The project is | The board shows |
|---|---|
| `standard` | everything above, with each memo's title and each record's history |
| `restricted` | what `loop status` and `loop memo list` print: no memo titles, no history lines, and the audit's verdict as one word |
| `protected`, or its sensitivity cannot be read | the loop's name, its project, its place on the scale, the cycle, the stage, and for each memo its identifier, make or test, its state, and whether its signature holds. Nothing else: no question, no person, no date, no verdict. The check gives only "problem" or "note" and the record's path |

**Which sensitivity counts.** The most sensitive of the project the loop's
`loop.md` names and every project whose record lists the repository. A loop
that names a standard project in a repository a protected project also
lists is shown as protected.

**What the board will not read or run.**

- A folder under `loops/` that is a link to somewhere else is named and not
  read.
- A loop whose folder name is not one the commands take cannot be checked
  from the page. The board says so and shows no check button for it.
- The check is not run for a request that comes from a page on another site
  open in the same browser, since it can take seconds on a large table.

For every project the board never shows a measured value, a row of a table, a
sample's name, a count of rows or samples, or the text of a report, a design,
a memo, an analysis or a decision. For what it withholds, the board shows the
command that prints it in the repository.

A loop that cannot be read (a broken loop record, a project with no record)
is listed with one line saying so, and the other loops are still shown.

On a computer with no data root, a return's verdict is the copy in the
repository's record, as `loop status` gives it there.

## Assay formats

An assay format says what a returned table must hold. Three ship with
murmurent as starting points to edit: `plate_viability`, `qpcr` and `binding`.

```bash
murmurent assay list
murmurent assay show plate_viability [--header]
murmurent assay new my_assay               # a commented file in loops/assay_formats/
murmurent assay check result.csv --assay plate_viability [--memo C01-T1 --samples C01-T1_samples.csv]
```

A project's own format in `loops/assay_formats/` replaces the lab's of the same
name (in `assay_formats/` of the lab records repository), which replaces the
shipped one. A format file that cannot be read is a refusal; murmurent does not
fall back to another copy. The same holds for a file that looks like a format
and is not read as one: a name ending in `.yml` where `.yaml` is meant, a name
with capital letters, a link that leads nowhere, a folder. `assay list` shows
it as "not read", and a command that needs that format stops and says what to
rename. Each return records which file was used and its
fingerprint, and a memo's signature covers it, so changing the rule that fails
a plate after a memo is signed undoes that signature.

`assay check` describes a table before it is returned. Inside a protected
project, or one whose record does not say how sensitive its data are, it
prints the verdict and where each problem is, and nothing a row holds. Anything
printed from a table, a file's name or a report has its control characters
replaced by `?` first, so that a cell cannot rewrite your terminal.

Every table has the same shared columns: `memo`, `sample_id`, `role`,
`measure`, `raw_value`, `raw_unit`, `value`, `unit`, `censor`, `plate`, `well`,
`run_id`, `instrument`, `bio_rep`, `tech_rep`, `qc`, `performed_by`,
`performed_on`, `note`. The raw signal is required, so that normalising is done
in the analysis under the design and not at the bench. `note` is the
researcher's own line for a row.

A format adds its own columns, the roles it knows, the controls each plate
needs, and **plate rules** from a short fixed list: `z_prime` (the separation
of two controls), `control_mean` and `control_cv` (the coefficient of
variation of one control). Each plate gets its own verdict, so one bad plate
does not fail five good ones.

The `z_prime` rule, in full:

- It is the usual definition (Zhang, Chung and Oldenburg 1999,
  doi 10.1177/108705719900400206): one minus three times the sum of the two
  controls' standard deviations, divided by the distance between their means.
  The limit of 0.5 in the shipped format is the usual one from the same paper.
  Murmurent claims no more for either than that.
- `high` and `low` name the control whose **signal in the column the rule
  reads** is higher and lower. They describe the numbers, not the biology: in
  a viability assay the vehicle wells are `high` and the kill wells are `low`.
- The rule is met only when the mean of `high` is above the mean of `low`.
  Controls that read the wrong way round, or equal, fail the plate with "the
  controls read the wrong way round". There is no setting that accepts either
  direction.
- Each control needs at least 3 usable wells on a plate, and a format whose
  `required_controls` asks for fewer than 3 of either is refused. Three is the
  least that computes, not a recommendation: with 3 wells of each control a
  plate whose true value is 0.2 clears 0.5 about 23% of the time, and with 8
  wells about 3%. Eight or more is where the limit starts to mean something.
- Control wells that are all identical (a standard deviation of exactly zero)
  raise a flag on that plate, "the control wells are identical", so the
  table's verdict is at best `OK WITH FLAGS`. Identical wells are more often a
  copied value than a perfect assay.

## What goes into git, by sensitivity

A repository's history is published with it. So what a loop writes into the
repository depends on the project's sensitivity.

| The project is | In the repository | Under the data root only |
|---|---|---|
| `standard` | the records, the sample lists, the first part of each report, the fingerprints of the returned files | the returned tables, the original files, the researcher's reading |
| `restricted` | the records; for each return its fingerprint, verdict and counts | file names, the report's text, the tables |
| `protected` | the records; for each return its fingerprint and verdict, and **no counts** | the counts, the sample list, and everything else |

A protected project's record holds no count at all, large or small. Writing
only the small ones as `<6` would leave them to be worked out from the totals
beside them (requested less returned, say). The counts are in the manifest
under the data root.

Three things are committed that you may not expect. A return's record names
the **computer** it was filed on, by its host name. For a restricted or
protected project the record holds the **fingerprints of the two parts of the
report**: a fingerprint shows whether two texts are the same, so do not put a
short, guessable text in a report. And the manifest's own fingerprint is in
the record for every project.

Two things in this table are yours to keep, because no check can make them
so. For a restricted project, use coded sample identifiers in the repository
and keep the key under the data root; and keep the numbers of the analysis out
of `analysis.md` and the decision until the lead releases them. The reference
set is a file in the repository for every project, so it must hold no sample
that came from a person.

## Work that leaves the project

A memo may go to another lab, a core facility or a remote laboratory
(`--to lab`, `--to core`, `--to remote_lab`). Before it can be sent it needs:

- an **agreement** line: the reference of the transfer, sharing or service
  agreement, or "none needed" and who said so (`--agreement`);
- for every make memo, and for any memo of a restricted or protected project,
  the **lawyer's verdict** on what leaves, tied to the sample list it covered:
  `murmurent loop memo counsel C01-M1 --verdict "Clear: ..."`. A change to the
  sample list afterwards calls for a new verdict;
- the **lead's signature** on the memo, in place of a designated member's;
- for a protected project, an ethics approval number on the project's record
  that has not expired, and an agreement that names the recipient.

These checks record that a person states an agreement exists. They do not read
it. A designated member may record what the outside party said (`agree`,
`propose`, `start`), and the record says on whose behalf. A memo to a core may
carry the booking it points at (`--request-id`); `loop status` then shows the
state the core's own record gives it.

## How much is left to people

| `involvement` | Who interprets | Who starts the next round of bench work |
|---|---|---|
| `people_led` (the default) | members, with agents | a designated member, each time |
| `shared` | a statistical model named in the design, run by a member; members review | a designated member, each time |

In a `shared` loop the design has two more sections (the baseline arm, and the
training data), and the model's predictions for a batch are filed with the
test memo before it is signed, so that they exist before the results do. "The
model" is a script the design names, not a language model started by
murmurent.

A loop in which a model starts bench work on its own (`model_driven`) is **not
built**. `loop new` refuses it and `loop check` reports a record that claims
it. The [plan](lab_loop_plan.md#how-much-is-left-to-people) says what it would
need first.

## Slack

Each change of a memo's state, and each decision, posts one line to the
project's channel through murmurent's usual routing: the memo's identifier, its
new state, and who moved it (`C01-T1: returned (@bench)`). Never the loop's
name, the question, a sample, a file name, a value or a reason. For a
restricted or protected project the line goes to the project's own channel or
nowhere; it never falls back to the lab's channel. `MURMURENT_LOOP_SLACK=off`
turns the lines off on a computer. A line that cannot be posted never stops the
work.

## What it does not do yet

- It does not run an agent or a model, and it is never put on a timer.
- It does not order, pay, ship or start an instrument.
- It does not write a hand-over folder for another lab, book a core, or post a
  request where other labs can see it.
- There is no `/murmurent-loop` skill yet.
- The dashboard's board only shows a loop (see "On the dashboard"). Nothing
  can be signed, sent, filed or decided from it, and its look has been
  checked by its tests and by reading its code, not yet by a person
  looking at the page in a browser.
- No real return has been filed with it under a real data root, and no person
  has yet run the three signing commands at a real terminal: they have been
  run only by the tests, with the terminal check replaced.

## Known limits

- **Original files are screened by name only.** The identifier scan reads the
  table, the report, the sample list and every file name. It does not open an
  instrument's file, a workbook or an image.
- **Formula cells are filed as returned.** A returned table is kept byte for
  byte. A cell that begins with `=`, `+`, `-` or `@` is a formula to a
  spreadsheet program, so opening a returned CSV in one may run it. Read
  returned tables with the analysis code, or import them as text.
- **There is no size limit on a returned file.** The command copies what it
  is given; the server's own space rules are the limit.
- **A return's record names the computer**, and a restricted or protected
  project's record holds the fingerprints of the report's two parts (see
  "What goes into git, by sensitivity").
- **The identifier scan is three patterns, and each sees one way of writing
  a number.** A health card number is seen as ten digits written in groups
  of four, three and three with a space or a dash between them
  (`9999-888-777`, with or without its two capital letters); a social
  insurance number as nine digits in three groups of three, written the same
  way; a medical record number as the letters `MRN`, then a dash, a space or
  an underscore, then four or more letters or digits (`MRN-0012345`). An
  underscore between a number and a name does not hide it. **Not seen:** a
  number written with no separator at all (`9999888777`); with dots, slashes
  or a long dash between the groups; with letters joined to its front or its
  end (`HC9999-888-777`); `MRN:12345`, `MRN#12345`, `MRN12345`, `MRN-123`,
  or the words "medical record number" or "chart" before a number; and a
  number split across two cells of a table. The patterns are the ones
  murmurent uses everywhere, and they are not widened here. The scan catches
  a slip. It is not a test for patient information, and the rule that a
  returned table holds coded sample names stays the members' to keep.
- **A filed table edited, or a whole return made by hand, outside any
  session before anyone has signed.** The checks in "Return the result" catch
  a verdict, a count, a record or a manifest that was changed. They do not
  catch someone who, in a plain shell on the server, edits the filed table
  itself and then rewrites the manifest, the record and the memo's history
  line to match, before a designated member has signed the return. Nor do
  they catch a return made wholly by hand in the same way: a folder, a table
  that passes the check, a manifest, a record, and a history line typed to
  match. No hook sees a plain shell. Only two things stand against that: the
  signature, which fixes what was there on the day it was given, and the
  file permissions on the server.
- **Two people signing the same thing at the same moment.** The write of a
  signature is not under the record's lock (see "Who signs what"). The case:
  two designated members sign one failed run with different outcomes, one
  closing it as failed and one admitting it, in the same copy of the
  repository at the same moment. Each command checks, finds the return
  unsigned, and writes. The later write wins: the record carries that
  signature and that outcome, and its history holds both lines. Read the
  history when a return's outcome surprises you, and settle it between the
  two signers.
- **The approval guard reads the text of a command, and it is there for an
  agent's mistake.** It stops the forms it knows: a signing command run
  directly, behind a wrapper such as `sudo` or `timeout`, or handed as a
  string to a shell or another program that runs it (`bash -c`, `ssh`,
  `python -c`, `sbatch --wrap`, `docker exec`, `trap` and the like); and a
  command that names a signature line and a loop's record, unless its program
  is one of a short list that only read (`grep`, `cat`, `head`, `diff`, `git
  diff` and the like) and its output does not go into a record. Output sent
  to any other file is not refused (`grep approved_by loop.md > status.txt`),
  except a file named as a record with more after the name (`loop.md.new`),
  which is one `mv` from the record. It follows `cd`, links and letter case
  to tell what a record is. A session that sets out to sign
  can still do so. Two examples: a program that is not on the guard's lists
  is handed the signing command as a string (an `awk` program that calls
  `system()`, `R` reading its input, the program's name held in a variable);
  or a signed text is written to another file, and a second command copies
  that file onto a record. A script saved to a file and then run is not read
  either. What stands against all of that is `murmurent loop check`, the
  history of each record, and a person reading them.
- **The guard may refuse harmless work.** In a command that names a signature
  line, any program outside the short list that is given a loop's record, or
  a folder of them, is refused, whatever it would have done (`tar czf
  backup.tgz loops/` beside the word `approved_by`, say). These only read, and
  are refused under the same rule: `find loops -name '*.md' -exec grep ...`,
  a `while read` loop fed from a record, `yq '.approved_by' <record>`,
  `chmod` or `zip` given a record, and `git stash push <record>`. So is a
  program that runs code (`python -c`, `python -m`, a shell) given a pattern
  such as `data/*.csv` from inside a loop's folder. Run the two things as
  separate commands, so that the record and the signature line are not named
  in the same one, or make the change with the Edit tool.
- **The guard refuses a very long command unread.** The guard looks first for
  a word a signature could use (`approve`, `accept`, `decide`, `stamp`, `_by`,
  `_hash`). A command with none of them is never read and never refused,
  whatever its length. A command that holds one and is longer than 128,000
  characters is refused without being read, because the time the guard takes
  grows with the length and a guard that answers late refuses the call
  anyway. The message says to run the parts as separate commands; a long
  text goes into a file with the Write tool. The same holds for a command
  that opens `${` inside `${` more than 16 deep.
- **Anything that looks like a record below any folder named `loops` counts
  as one.** That includes test fixtures, such as the cases this repository
  keeps under `tests/agent_eval/cases/adversary/.../loops/...`. A session
  cannot write a new fixture there with its signature lines filled in; a
  person does. A project that is itself called `loops` is in the same
  position for every `design.md` and `analysis.md` it holds.
- **The guard follows at most 64 links in one command.** To tell whether a
  word names a record through a symbolic link it asks the disk, at most 64
  times a command. Past that a write through a link is not seen.
- **The guard refuses a record it cannot judge.** A Write or an Edit that
  would leave a loop's record naming a signature line is refused when the top
  part (between the two `---` lines) is not valid YAML, is over 32,000
  characters, nests more than 20 levels deep, or the whole text is over
  1 MB; so is one call with more than 200 edits. A top part that uses a YAML
  anchor or alias (`&name`, `*name`) is refused too: a record does not use
  them, and a value written that way can be enormous while its text is
  small. Mend the top part first, with the three signature lines left out or
  empty.
- **Round three's smaller fixes rest on this build's own tests.** The
  inspector's last round did not reach them: the former lead's signature, an
  unsigned decision that is run again, the four lines of a return's record
  compared with its file name, and the scan of the loop's name.
- **The record lock is within one copy of the repository.** Two computers do
  not see each other's lock; git shows the conflict when both push.

A worked example with invented data, every file and row marked SYNTHETIC, is
in
[`examples/lab_loop_example/`](https://github.com/hallettmiket/murmurent/tree/main/examples/lab_loop_example).
