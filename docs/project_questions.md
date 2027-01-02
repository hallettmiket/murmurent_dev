# Project questions (work in progress)

!!! warning "Work in progress"
    Project questions are an area of active development. This page describes
    the intended model; several parts are not yet implemented.

A **project** is the one unit murmurent uses to organise work: its members, who
hold project cards; its repositories; its data folders; its private Slack
channel. A project may also **pose a question** that several members answer
from different angles, with a **judge** combining their answers. This page is
about that question. The step-by-step commands are in
[Assembling a question](assembling_a_question.md).

## What every project keeps

`murmurent project new`, which is also what runs when a PI approves a project
request, gives every project's code repository two records besides the usual
`exp/`, `src/`, `obsolete/` and `data/` folders:

- **`decisions/`**, one dated file per decision: what was decided, who decided
  it, on what evidence, and what it replaces. A decision is withdrawn by a new
  file, never by editing the old one, so the record shows what was believed
  and when.
- **`how_this_project_breaks.md`**, every defect found and how it was caught,
  added even when the fix comes the same day.

When a project publishes its method, these two records are published with it.
They are the evidence for the method: a reader who cannot see them cannot
check it. Notes about the writing (a "state of the project" document,
handover notes, lists of manuscript changes) are not published, because they
go stale and were never part of the result. Server paths, account names,
channel and token identifiers, and anything under the governed data root are
never published.

## Posing a question

**1. Pose the question.** A member (the *poser*) states the question, for
example: optimize compound X (a Pin1 inhibitor such as sulfopin) for purpose
Y. The poser also states the **candidate-identity space** (here, chemical
structures) and the **criteria** the judge should use to rank and present
results.

```bash
murmurent project question new --question optimize_sulfopin_pin1 \
  --poser @the_pi --title "Optimize sulfopin" \
  --candidate-key inchikey --criteria @criteria.md
```

**2. Members offer contributions.** Members and groups each offer a
[contribution](contributions.md), a small graph of steps and transitions,
from anywhere on the spectrum between low-throughput human biology and fully
AI-driven optimization. Each contribution declares a typed output contract
(candidate key, metric, units, direction, uncertainty), so the contributions
can later be aligned. `murmurent project question offer` attaches one, and
`validate` checks that every attached contribution reports on the same kind of
candidate.

**3. The judge combines them.** The **judge** is a markdown-defined agent.
Its ranking and decision strategy is supplied by the poser and evolves in its
definition over time, as the lab learns which presentations are effective; it
is not a learned black box, and it can be forked and adapted per lab like any
reference agent (see
[Customizing an agent](group_level.md#customizing-an-agent-and-keeping-your-changes)).
The judge:

- aligns contribution outputs on the shared candidate-identity key;
- presents them with full provenance and **surfaces where they disagree**;
- computes a single consensus only when the outputs share a metric, and
  otherwise reports the alternatives side by side with their evidence;
- is reviewed by the [Adversary](agents.md#adversary), which checks the
  combination for laundered or incommensurable evidence.

**4. Express and decide.** The [Artist](agents.md#artist) expresses the
result (a ranked table, a figure, an HTML report). "Done" is a **human
decision**: the poser or PI decides when the answers have converged and what
to conclude. Going back to an earlier step is allowed; going round forever is
not.

### Reproducibility

Every run freezes, as append-only files, the judge's definition version, the
poser's criteria, and each contribution's declared output
(`murmurent project question prepare-run`, then `freeze-run`), so the same
question can be re-run and its headline result reconstructed. The run is
written under the project's own `append_only/<project>/` folder.

### Worked example: optimizing a Pin1 inhibitor

A lab poses: optimize sulfopin, a Pin1 inhibitor. Three members offer
contributions (a wet-lab binding assay; a structure-based docking-and-filter;
an ML generate-and-score), each declaring the molecule as its
candidate-identity key. The judge, using the poser's criteria, aligns the
three candidate rankings, shows where the measured affinities and the computed
scores agree and disagree, flags candidates that only one contribution
favours, and presents a combined shortlist with the provenance of every
number. The PI reviews and decides which candidates to pursue.

## Finalising a result

After a piece of work (an experiment, or a whole project) is complete, the
group takes the result through a **deliberation** that produces a permanent
record of what it means, rather than moving on without interpreting it. The
deliberation document has a fixed structure: each relevant agent's read on the
result, member reflections, what the lab already knows that bears on it (from
the group Oracle), an attempted consensus statement, caveats and dissent
(recorded, not smoothed over), and an approval log. Curated conclusions are
then promoted to the group Oracle (see [The Oracle](oracle-workflow.md)).

## In the dashboard

The **Project questions** panel lists the questions posed in your group. Each
shows its question, title, the `candidate_key` it joins on, and the criteria
the judge applies. **＋ pose a question** opens a form for a new one.

For each question the panel shows its attached contributions (with a tick or
cross for whether each joins on the shared candidate key) and, below them, the
group's stated contributions that share that key but are not attached yet.
**Attach** adds one; a contribution that does not join is refused, because a
mismatched key means the outputs cannot be combined.

## For a lab that used choreographies

Murmurent used to call a project's way of working a **choreography**, with its
own repository, commands and dashboard panel. Projects now do that job, and
the term is gone. Nothing a lab has stored is lost:

- **Project records and charters** that carry a `choreography:` line still
  load, and the line is kept when the record is saved again. It is no longer
  shown or checked against a catalogue.
- **Question files** in a `choreographies/` folder are still found while no
  `questions/` folder exists beside it, and files that say
  `kind: choreography` still load. Rename the folder to `questions/` when
  convenient. The setting `MURMURENT_CHOREOGRAPHY_DIR` is still read when
  `MURMURENT_QUESTION_DIR` is not set.
- A repository whose `.murmurent.yaml` says `kind: choreography` stays an
  ordinary murmurent-ready repository; the line is kept and ignored.
- An agent file that says `category: choreography-support` is read as
  `question-support`.

What changed in the commands:

| Before | Now |
|---|---|
| `murmurent choreography init <name>` | `murmurent project new <name> --members <handles>` (it now writes `decisions/` and `how_this_project_breaks.md`) |
| `murmurent choreography new`, `offer`, `validate`, `show`, `prepare-run`, `freeze-run` | `murmurent project question new`, `offer`, `validate`, `show`, `prepare-run`, `freeze-run` |
| `murmurent choreography install <name or URL>` | `git clone <URL>`, then `murmurent repo adopt <folder>` |
| `murmurent choreography list` | removed; the public index of choreographies is no longer read |
| `murmurent project new --choreography <name>` | the option is accepted and ignored, so older computers still work |
