# The reference agents

The **commons** is a shared set of reference agents, hard rules, and
baseline workflows every member of the centre draws on, regardless of
lab: a common operating system for research, while each lab keeps its
own research direction. The reference agents ship in
[`agents/*.md`](https://github.com/hallettmiket/murmurent/tree/main/agents)
and are symlinked into `~/.claude/agents/` by `scripts/setup.sh`. They
fall into three categories:

**▶ Each agent has a two-minute video**: what it does, what it will not do, one real run,
and how to use it through Claude Code. All twenty-one are at
[mikehallett.science/assets/videos](https://mikehallett.science/assets/videos/).

- **Member** — the per-member/per-lab science toolkit (Oracle, Lab
  Oracle, Bookworm, Blacksmith, Inspector, Adversary, Detective, Artist,
  Teacher, Scribe, Docent, Conscience, Lawyer, Prospector, Clerk, Millwright,
  Security Guard, Lookout).
- **Administrative** — centre-level singletons that act above any single
  lab (`registrar`, `centre_millwright`; a centre security guard will
  join them).
- **Question support**: agents that combine the contributions to a
  project's question (`judge`, plus data-shaping / filtering / chaining
  agents to come).

Alongside the commons, a member can create **personal agents** for their
own work — for a bespoke step in a project, or just for day-to-day
computing. Create one with `murmurent agent new <name>` (or the dashboard
Agents panel's **+ new**); it is written to your personal vault under
`agents/`, so `murmurent vault sync` backs it up to your GitHub, and it is
symlinked into `~/.claude/agents/` so Claude Code loads it. A personal agent
lives in your village only — it is never part of the commons and never
appears in another member's environment. (Making your own copy of a *commons*
agent instead is a **fork**: `murmurent agent fork <name>`, kept in your
vault under `agent_forks/`.) Because both folders live in the vault, your
personal agents and forks follow you to every machine: after a vault pull,
run `murmurent agent relink` (`scripts/setup.sh` also runs it) to load them
into that machine's `~/.claude/agents/`.

**Which version am I using?** Each agent card on the dashboard says which
definition Claude Code will actually use on this machine: the centre version,
your own version, a hand-written file, a broken link, or nothing installed.
Hover over the label for the reason. In a terminal,
`murmurent agent which` shows the same for every agent, and
`murmurent agent which --repo <folder>` shows it for a session started in
that repo, where the repo's own agent files take priority. A **broken link**
usually means the repo contains links into another member's home folder;
`murmurent repo status <folder>` explains how to fix it.

A version can also be kept for one project only, shared with a project team
or the whole lab, or an agent switched off in one project: see
[Choosing an agent's version](agent_versions.md). The **disable** button on
the dashboard's agent cards only labels the agent; to stop Claude Code using
it in a project, use `murmurent agent off <name> --project <project>`.

You invoke these by addressing an agent by name in plain English (for
example, *"Bookworm, find all manuscripts related to MMP11 in breast
cancer,"* or *"Adversary, review the findings of the Bookworm's
literature review for overlooked or contradictory studies"*) in any
Claude Code session on a Murmurent-enabled machine, and CC routes to it.
Every agent ships pre-configured with sensible defaults and is usable
immediately; to change those defaults, make a version of your own with
`murmurent agent fork <name>` and edit it (see
[Agent versions](agent_versions.md)). The sections below call out
which defaults are worth
knowing about for each agent. Every agent's final reply leads with a
single ≤200-character verdict line in a fixed vocabulary (see
[`rules/headline_first.md`](https://github.com/hallettmiket/murmurent/blob/main/rules/headline_first.md)),
so the Murmurent VSCode dashboard's live activity pane always shows a
scannable verdict.

Group and core toolkits are meant to build on top of the commons: a lab adds
discipline-specific agents (a medchem specialist, an image segmenter, a
cohort curator, …) that compose against this same reference set, the
same hard rules, and the same verdict protocol. This corresponds to the
so-called "commons-plus-toolkit" pattern described in the manuscript.

**A lab's own versions** live in the `agents/` folder of the lab-management
repository. The PI puts one there with
`murmurent agent share <name> --lab`, and every member's machine uses it
unless they have their own. See
[Choosing an agent's version](agent_versions.md).

## All of them at a glance

**Scope** names the social unit whose state the agent reads and writes.
**Verdict** is the fixed set of words that agent's conclusion is drawn from,
and with which it must open its reply.

| Agent | What it does | Scope | Verdict |
|---|---|---|---|
| *Research and production* | | | |
| Blacksmith | Answers questions with data: statistics, models, sequencing and single-cell pipelines, apps to explore a result, in Python or R; plans a pipeline first and waits for approval | member | Done / Partial / Failed |
| Bookworm | Literature search and biomedical-database queries; annotates results with published knowledge | member | Found *n* sources |
| Artist | Figures, plots and presentation material for publication and communication | member | Rendered / Skipped / Failed |
| Teacher | Explains methods, papers and decisions for a technically competent, adjacent-field audience | member | Explained / Gap |
| Scribe | Writes and revises manuscript text in the PI's own scientific register, from a guide built on the PI's edits | member | Revised / Drafted / Gap |
| Docent | Guide to a paper or thesis package: answers a reader's or examiner's questions about the work with a location for each, says what the work does not address, and walks the author through building the package | member | Located / Absent / Incomplete |
| *Memory* | | | |
| Oracle | Personal research memory: findings, hypotheses and experimental context across a member's projects | member | Found / Not found / Unsure (lookups); Recorded / Staged / Held (writes) |
| Lab Oracle | Group memory of reviewed findings | group | Found / Not found / Unsure |
| *Review and adjudication* | | | |
| Adversary | Methodological audit: validates design, checks for data leakage, demands cross-validation; checks written-up prediction models and marker studies against TRIPOD+AI, PROBAST+AI and REMARK | member | Pass / Questions / Reject |
| Conscience | EDID and SGBA+ review of design, language, literature selection and presentation | member | OK / Flagged / Designed / Explained / Gap |
| Lawyer | Patent landscape and freedom-to-operate assessment | member | Clear / Conflict / Unknown |
| Detective | Research-integrity investigation of a manuscript's record: citations through the registries, data accessions at their archives, availability wording against the journal's policy, numbers traced to their source, leftover model text, figures through a named tool; four tiers, never above the evidence, never about a person | member | Clean / Suspected / Proven (Not checked when the confidentiality gate stops every check) |
| Inspector | Tests whether code does what it claims, now and on later inputs (empty, missing, a single sample); writes only new test files and never fixes the code | member | Sound / Defects / Not checked |
| Security Guard | Scans diffs and outgoing data objects for credentials, protected health information and permission errors | member | Clear / Concerns / Blocked |
| Judge | Combines the contributions to a project's question on a shared key, shows disagreement, and computes a consensus only where the contributions share a metric | project | Presented / Split / Insufficient |
| *Infrastructure and administration* | | | |
| Millwright | Provisions and health-checks member environments, repositories, storage and communication channels for one group | group | Provisioned / Skipped / Failed |
| Centre Millwright | Centre-wide reconciler: cross-group permissions, membership drift and shared-infrastructure differences | centre | Reconciled / Drift / BLOCKED |
| Registrar | Registry of groups, cores and collaborations; the centre-level administrative view | centre | Recorded / Conflict / Skipped |
| Clerk | Ask it anything about the institution: it reads the answer off the institution's own pages, names the page and the date, and remembers it in the institution pack; checks documents, computes working-day dates, walks procedures | centre | `Correct / Fix / Unknown` |
| Lookout | Reads the places where new tools, models and techniques appear, on a timer or on request, and reports the few that would improve the repository it is run in: why in plain words first, then `ADOPT` / `CONSIDER` / `WATCH`; installs nothing | member | `Found N worth a look / Nothing new / Unknown` |
| Prospector | Finds the funding opportunities a person may apply for, internal and external, reading each off the funder's own page: who may apply, what it pays, the deadlines, what the pre-application asks for, the link, the date read | member | `Found N open / None open / Unknown` |

### Which model each agent runs on

Each agent's file names its model in the `model:` line of its front matter,
and that line wins over whatever the session is running on. The agents that
judge, write or investigate (the adversary, blacksmith, clerk, conscience,
detective, docent, inspector, judge, lawyer, lookout, oracle, prospector, scribe and teacher) say
`inherit`: they run on the model you chose for the session, so a session on
the strongest model gives them the strongest model, and a session you run on
a cheaper one to save cost gives them that. The agents whose work is mostly
lookups, scans and provisioning (the artist, bookworm, lab oracle, both
millwrights, registrar and security guard) are pinned to `sonnet`. Claude
Code has no rule of the form "the best model if available, else this one",
so a heavy audit belongs in a session on the model you want it audited by.
A lab that wants a different split edits the line, or forks the agent (see
below) and sets its own. That does not work for every agent: the centre keeps
some of them, the adversary, the conscience and the security guard among them,
and a lab's own version of one of those is passed over
([Agent versions](agent_versions.md) says which). A change to one of those is
proposed to murmurent itself.

**The advisor.** Claude Code can pair a session with an **advisor**: a
stronger model it consults on its own at decision points (before committing
to an approach, when an error comes back, before declaring a task done), with
the session itself running on a cheaper model the rest of the time. `/advisor`
sets it once per machine; it is a session setting, not an agent one, and every
agent inherits it when the agent's own model ranks at or below the advisor,
which it always does for the split above. The recommended daily setup is a
session on Opus with the strongest model the picker offers as the advisor
(Mythos 5.2 where the centre has it). The agents that give a verdict (the
adversary, conscience, detective, judge and lawyer) are told in their files to
consult it before they commit to one, and the blacksmith when an error recurs
or a result looks too good; the others leave it to the model's own judgement.
Advisor calls bill at the advisor's rate, only when they happen, which is why
this costs less than running the strong model throughout.

**Effort.** Effort is how long a model thinks before it answers. From Claude
Code 2.1.354 a session on Opus 5.6 or Sonnet 5.6 starts at `medium`, and a
higher level saved for an earlier model does not carry over. So that a verdict
is not reached with less thought than before without anyone choosing that, the
five agents that give one (the adversary, conscience, detective, judge and
lawyer) carry `effort: high` in their front matter. Every other agent names no
level and runs at the session's.

The line replaces the session's level in both directions. A session you
raised above `high` with `/effort` still gives these five agents `high`, and
`/effort` no longer changes them. To run one audit above `high`, start Claude
Code with the variable `CLAUDE_CODE_EFFORT_LEVEL` set (`xhigh` or `max`, where
the model has that level), which wins over an agent's own line. A lab that
wants a different level for the detective, the judge or the lawyer edits the
line, or forks the agent (see below). The adversary and the conscience are
kept by the centre, and a lab's own version of either is passed over, so for
those two the variable is the only way to change the level without changing
murmurent itself. An
older Claude Code ignores the line, and OpenCode and Antigravity drop it, so
there an agent runs at whatever the session or the server is set to.

Which agent has been shown to work on which system (Claude Code, Antigravity,
the institution's own model server), and the rule that no agent depends on a
plugin, skill or connector from outside the commons, are in
[Which agent works where](harnesses.md).


### Which tools each agent may use

Each agent's front matter lists the tools it needs under `required_tools:` and
the tools it must not use under `denied_tools:`. Those two are murmurent's own
fields: the registry (`murmurent agent list`) and the integrity audit read
them, and a fork that drops a denial is flagged as a weakened guardrail.

Claude Code does not read them. It reads only its own two fields, `tools:`
(the full list the subagent gets, everything else withheld) and
`disallowedTools:` (removed from whatever the subagent would otherwise
inherit), spelt exactly so, and it ignores any field it does not recognise
without saying so. Until November 2026 every denial in the commons was therefore
on paper only: the detective, documented as unable to edit, could edit
(found by the lookout reading the subagent reference, 2026-11-27).

So every agent that denies a tool carries the denial twice, and the two lists
must be the same:

```yaml
denied_tools:
- Edit
disallowedTools:
- Edit
```

`tests/test_agents.py` refuses a commons agent where they differ, the registry
refuses any agent file where they differ, and the dashboard writes both when a
member builds or modifies an agent. An agent whose `denied_tools` is empty
needs no `disallowedTools` line.

`required_tools` is deliberately not mirrored as `tools`. In Claude Code
`tools` is a ceiling: an agent given `tools: [Read, Bash]` loses every MCP
connector (the Oracle, PubMed, the lab's data store), the Agent tool it uses
to refer work to another agent, and whatever a harness adds. `required_tools`
means the opposite, the least an agent needs, and so stays a murmurent-only
field. The conscience is the one agent that sets `tools:` as well; where an
agent does, the test requires it to equal its `required_tools`.

To check that a machine's installed agents carry every denial, from the
murmurent repository:

```bash
grep -L disallowedTools $(grep -l '^denied_tools:$' agents/*.md)
```

prints the files that deny something without telling Claude Code; it should
print nothing. `claude --debug` then lists, in
`~/.claude/debug/<session-id>.txt`, any front matter field Claude Code did not
recognise; `required_tools` and `denied_tools` appear there by design and are
harmless, `disallowedTools` must not.

## Who hands work to whom

Every agent is started by the member's Claude Code session, and each one
replies once. So when an agent needs another, it does not call it: it names
the other agent in a hand-off line of its reply, and the session dispatches
that agent next. The figure draws every such hand-off as it is written in
the agents' own files. A solid arrow is a piece of work handed on; a dashed
arrow is a review or a check. Four agents may dispatch another themselves,
once, in the foreground: the adversary, which refers IP-bearing work to the
lawyer automatically mid-audit and folds the verdict into its own; the
detective, which refers the passages it cannot judge to the adversary; the
blacksmith, which asks the inspector to test code before it is shared or run
at scale; and the inspector, which refers code that does what it claims but
looks scientifically unsound to the adversary. When an agent has no tool to
dispatch with (a subagent usually has none), it ends its reply with a
referral block (`INSPECTOR REFERRAL`, `ADVERSARY REFERRAL`, `FOR THE BUILDER`,
`LAWYER REFERRAL`) and the session sends it on. How a large job moves through
the blacksmith, the inspector, the millwright, the adversary and the artist:
[Code work](code_work.md).

![Which agent hands work to which, grouped as research and production, memory, review and adjudication, and infrastructure and administration](diagrams/agent_handoffs.svg)

Some patterns worth noticing:

- **The bookworm is the sink for citations.** The teacher, scribe, docent,
  adversary and security guard all send it a reference to verify or find,
  and the conscience sends it a resource to add. Nothing else may add to
  the literature.
- **The artist is the sink for figures.** The blacksmith hands it numbers,
  the judge a combined presentation, the teacher and docent a figure that
  needs real data. It asks the blacksmith for a metric it does not have.
- **Review agents are siblings, not a chain.** The adversary audits the
  science, the inspector tests the code, the security guard audits what
  leaves the project, the conscience reviews language and design. Each hands the others what is
  theirs and does not repeat it.
- **Infrastructure flows up and sign-off flows down.** A lab's millwright
  hands cross-lab work to the centre millwright, which asks the registrar to
  sign off before it writes. Both record what they did in the oracle and
  ask the security guard to audit permissions.

The source is `docs/diagrams/agent_handoffs.dot`; re-render it with
`bash scripts/render_diagrams.sh` after changing a hand-off in an agent file.

---

## Oracle

Personal, per-member knowledge keeper. One Oracle per user (not per
project) living in the member's own Obsidian vault under `oracle/`.
It remembers genes, findings, hypotheses, and experimental context
across every project the member works on, cross-referencing entries
via `project:` frontmatter rather than separate stores per project. It
refuses to write an entry missing required schema fields. See
[`memory.md`](memory.md) for how it fits the three-tier model.

You choose the sensitivity of each entry (standard, restricted or protected). If
you do not say, the Oracle writes nothing, answers `Held`, and asks.

**Verdict vocabulary:** `Found / Not found / Unsure — <one-line what>` when it looks something up; `Recorded / Staged / Held — <one-line what>` when it writes an entry, stages one for the lab, or writes nothing because something is missing

> **You:** Oracle, what did I decide about reference genomes for breast
> cancer sequencing?
>
> **Oracle:** Found: you standardised on GRCh38.p14 for run 17 (patches
> the chrM artefact from p13); switching references mid-cohort was
> explicitly ruled out.

## Lab Oracle

The lab-wide counterpart to the personal Oracle: curated, reviewed,
group-readable institutional memory backed by the
`murmurent_lab_mgmt_<lab>` repo. It is read-only from the agent side
(its toolset deliberately
excludes `Write`) because new lab knowledge only arrives through the
`murmurent oracle publish` review flow, never by the agent writing
directly. Useful for "what has the whole lab agreed to remember,"
distinct from any one member's working notes.

**Verdict vocabulary:** `Found / Not found / Unsure — <one-line what>`

> **You:** Lab Oracle, what does the lab know about chrM artefacts?
>
> **Lab Oracle:** Found 2 lab entries: both point to GRCh38.p14 as the
> fix; contributed by @allie and @bob, see `2026-05-08_chrm_p14.md`.

## Bookworm

The team's connection to the outside world of published science and
databases, tailored for biomedical research. It maintains a reading
list, queries biomedical databases and preprint servers (PubMed,
bioRxiv/medRxiv, ClinicalTrials.gov) to annotate data with published
knowledge, retrieves and summarises literature, and cross-references
computational predictions against known validated results. It always
cites a source (database name + accession or PubMed ID) and
distinguishes validated results from predictions rather than blending
them. When Zotero API credentials are configured
(`$ZOTERO_USER_ID`/`$ZOTERO_API_KEY`), it can add papers straight to a
member's Zotero library. Which databases it favours and which starter
reading list it emphasizes are tunable per lab, so a PI can bring a new
trainee up to speed on the relevant literature quickly.

It can also **watch the literature for a repository's own goals**, by hand or
on a timer. It is on unless a member turns it off (`murmurent bookworm watch
off`), and it searches nothing until a person has approved its searches.
Its searches come only from the repository's `bookworm_watch.md`, at most
five goals with at most four searches each, which it drafts and a person
edits and approves (`murmurent bookworm watch approve`), because a search
leaves the computer and a project's aims are often unpublished. It searches
Europe PMC (PubMed, bioRxiv and medRxiv) and arXiv for what appeared since
its last report, reads every abstract, checks each DOI, and reports at most
ten papers as `READ`, `CONSIDER` or `WATCH`, each with the goal it serves.
Guide: [The literature watch](bookworm_watch.md).

### Checking sources before they enter a project

Every outside number and paper reaches a project through the Bookworm, so it
is the main guard against two documented problems. The first is invented
statistics: a web page with a precise number and a year in its title gets
picked up by AI research tools whether or not the number is true, and each
new citation makes it look more trustworthy. The second is wrong references
written by an AI agent, which can look exactly like real ones.

Before it reports a source, the Bookworm runs `murmurent cite check` (below),
traces each outside number to the study that measured it, and labels what it
found:

| Label | Meaning |
|---|---|
| `VERIFIED` | The reference is real and the Bookworm saw the claim in the original study |
| `MISMATCH` | The reference is a different paper, or the number is not in it |
| `RETRACTED` | Retracted, or under an expression of concern |
| `SECONDARY ONLY` | Found only in a summary or round-up page; the original study was not found |
| `UNRESOLVED` | Could not be checked, with the reason (for example a paywall) |

A paper it could not open is `UNRESOLVED`, never `MISMATCH`. Nothing
unverified goes into the Oracle as a fact.

**`murmurent cite check <file>`** works on its own too. Give it a `.bib`,
`.tex` or `.md` file and it looks up every DOI, PubMed ID (PMID) and arXiv ID.
For each it says whether the identifier exists, whether it is the paper the
bibliography entry claims, and whether it has been retracted, using Crossref
(which includes the Retraction Watch database), PubMed and DataCite. It uses
no AI, so it gives the same answer every time. For a `.tex` file it follows
the bibliography files the manuscript names and checks only the entries it
cites.

```bash
murmurent cite check main-article.tex   # exits with an error if any reference fails
```

It cannot tell whether a real paper supports the sentence that cites it. For a
`.md` file it prints each paper's real title beside the line that cites it, so
you can compare them.

### Papers it cannot read in full

Before it reports that a paper could not be opened, the Bookworm runs
**`murmurent cite fetch <file>`**, which tries the legitimate routes for every
identifier in order (Unpaywall, Europe PMC and PubMed Central, the bioRxiv or
medRxiv preprint of a published paper, the publisher's page, the library's
link resolver) and writes a reading
ledger: one row per paper with every route's answer, the open copy when there
is one, and the next step for a person. It tells a bot check (`BLOCKED`, which
a person can open in a browser) from a paywall (`ABSTRACT ONLY`, which goes to
the library or the author), and it names a missing identifier (`NOT FOUND`).
The reply counts by status and names the ledger; it never gives a bare number.
Unpaywall wants a contact address: set `UNPAYWALL_EMAIL`, or pass `--email`.
The library's link is recorded once for everyone in the institution pack's
`library.yaml` (see [the institution pack](institution_pack.md)); `--resolver`
or `MURMURENT_LIBRARY_RESOLVER` overrides it on one machine, and the ledger
says which was used.

```bash
murmurent cite fetch reading_list.md --out outputs/bookworm/reading_ledger_dcis_2026-11-23.md
```

### Reviewing a field: `deep-research`, then the Bookworm

A single lookup is the Bookworm's alone. A review of a whole field is many
threads at once, and the Bookworm, one agent fetching one page after another,
returns a reading list rather than a review. For that the main session runs
Anthropic's `deep-research` skill: it splits the question into topics, sends
several researchers out in parallel, and has one writer turn their notes into
a narrative report. The skill is Anthropic's and synced to a member's own
account, so murmurent names it rather than ships it; install it from the
skills catalogue in the Claude app.

The skill's own standard is a web address beside every claim, which is weaker
than the Bookworm's, and its researchers search the open web where invented
statistics rank well. So the session gives the researchers the field's
databases as sources and the rule that every paper carries its DOI or PMID
and every number its study, and when the report lands it dispatches the
Bookworm on the file. The Bookworm runs `murmurent cite check` on it, reads
each cited sentence against the real title, follows each number to its study,
and labels every citation as in the table above. Only then does the report
reach the member or the Oracle. Each researcher's search queries leave the
machine, so an unpublished hypothesis is phrased as its field, not its
finding, before the review starts.

**Verdict vocabulary:** `Found N sources — <one-line summary>`

> **You:** Bookworm, find the three most-cited papers on MMP11 in breast
> cancer and add them to my reading list.
>
> **Bookworm:** Found 3 sources: added to `./outputs/bookworm/`; two are
> validated knockout studies, one is a computational prediction only.

## Blacksmith

The analysis engineer: it answers questions with data. It loads and checks
data, runs statistics (group comparisons, regression and mixed models,
survival analysis, multiple-testing correction, power), engineers features,
trains and evaluates classifiers, builds sequencing and single-cell pipelines
(Snakemake, Nextflow), and builds small Streamlit, Dash or Shiny apps to
explore a result. Python by default, R when the request, the experiment or the
method calls for it. It always runs its code before reporting, and every result
goes in a new numbered file.

Before a pipeline of several stages, or a run longer than an hour, it writes a
**one-page plan** (stages, inputs and outputs, where each output lands, compute
estimates, checkpoints, a small first run) and stops with
`Partial: plan written; nothing has run, waiting for your approval.` Large runs
go to the millwright for the cluster. Before its code is shared or run at
scale, it asks the inspector to test it. Code that a second person or project
comes to depend on is no longer its own: the main session takes it on as
shared code ([Code work](code_work.md)).

Its tool and library preferences are configurable: a lab can standardize on,
say, Streamlit over Dash, or a particular statistics stack, by changing the
agent's defaults rather than re-instructing it every session.

**Who made the choices.** Agents given the same analysis tend to make the
same four choices: which samples are in, how the outcome is defined, which
model or test is used, and what counts as a result. A lab that hands every
analysis to one agent loses the variety that would catch a mistake. So the
Blacksmith uses what your request, the experiment's files or an approved plan
fixes. Where nothing fixes a choice, a plan lists the options and leaves the
pick to you; a job without a plan runs one option and names the others. Every
report ends with a list, "Who made the choices", saying for each of the four
what was chosen, what was not, and who chose. The Adversary asks for that list
when it reviews an analysis.

**Verdict vocabulary:** `Done / Partial / Failed: <one-line what>`

> **You:** Blacksmith, which of the 18,000 genes differ between responders and
> non-responders?
>
> **Blacksmith:** Done: 212 genes differ at a false discovery rate of 5%, out
> of 18,214 tested; 9 survive Bonferroni. Table in `./outputs/blacksmith/`.

Every report ends its findings with a list of where the numbers come from: the
file, and the column or printed line, behind each one.

## Inspector

The independent code tester. Given code and what it is supposed to do (the
request, a specification, the documentation, or the builder's own claims), it
writes a test plan from that purpose, not from how the code was written, and
tests the awkward cases: empty input, missing values, a single sample, ties,
the wrong shape, a rerun. It runs the repository's own tests first, re-runs
every claim the builder made, and reports each defect with the input that
breaks it, what happened, what should have happened, and a test that shows it.

It reports and never fixes: it has no Edit tool and writes only new test files
under `./outputs/inspector/`, never the code under test and never the data
root. It installs nothing and runs nothing large. It does not judge the science
(the adversary), leaks (the security guard) or a manuscript (the detective):
the adversary looks back at one result, the inspector looks ahead at every
future run of the code. Used on request: by a member, by the blacksmith before
its code is shared, and by the main session before a change to shared code is
merged ([Code work](code_work.md)).

**Verdict vocabulary:** `Sound / Defects / Not checked: <one-line what>`

> **You:** Inspector, test normalise_counts in src/counts.py; it should return
> counts per million and leave missing values missing.
>
> **Inspector:** Defects: a missing count comes back as zero, so a gene that
> was not measured looks like a gene that was measured and absent. Test in
> `./outputs/inspector/test_normalise_counts_1.py`.

## Adversary

The internal methodological reviewer. It checks for data leakage and verifies that
the train/test split respects structure in the data rather than
splitting individual rows at random. Concretely: when a dataset has
grouped structure (for example several cells or samples drawn from the
same patient), splitting rows at random can place data from the same
patient in both the training and test sets. That leaks information
between the two sets and makes reported performance look better than it
really is; the correct approach is to split by the grouping unit (by
patient), not by row. The Adversary also demands proper cross-validation
and challenges any result that looks too good. It distinguishes
`OBSERVED:` claims (verified by
running code or reading files) from `SPECULATED:` ones, and never
presents the latter as fact. Adversarial critique between agents reduces
hallucinations, improves factual validity, and increases the depth of
answers. The Adversary is Murmurent's implementation of that idea, and
it is expected to evolve with use.

When the work names something a project intends to act on (a compound going
to synthesis, a result heading for publication or disclosure) or moves
governed data, the Adversary refers it to the [Lawyer](#lawyer) itself and
folds the Lawyer's verdict into its own. Every audit ends with a `COUNSEL:`
line saying what the Lawyer found, or why no referral was needed.

### Checking the sources in a write-up

When it audits a manuscript, grant section, abstract, slides or report, the
Adversary checks the sources again, because an agent should not be the only
check on its own work. It runs `murmurent cite check` on the write-up, reads
each cited paper's real title against the sentence citing it, and fetches the
sources of the numbers that the main argument rests on. A reference that does
not exist, names a different paper, or has been retracted fails the audit. So
does a central number that traces only to a summary page. A source it could
not open is reported as not checked, with the reason, and never counts against
the work. It does not check sources in code or analyses with nothing written
up.

### Bench designs

The Adversary also audits the design of a bench experiment, including each cycle
of a [lab-in-the-loop project](lab_loop.md), against eight written rules. It does
so before anyone signs the design, because a flaw cannot be fixed once the plates
are read.

### Reporting checklists for prediction models

A paper can describe a sound method and still be returned by a journal because
it does not report what reviewers check for. For clinical prediction models
and prognostic markers those items are published as checklists, and the
Adversary checks against them whenever the work calls for it, not only when
asked.

**When it checks.** Both must hold: the work develops, validates or updates a
model that predicts an individual's diagnosis or outcome (by regression or
machine learning), or studies whether a single marker is prognostic; **and**
something presents it (a manuscript, abstract, report, poster, grant section
or slides). For a model still in progress with nothing written up, it adds one
line saying which checklist will apply. For work that predicts nothing about a
person (a normalisation step, a compound shortlist, a segmentation tool) it
says nothing about checklists at all, so groups that do not build clinical
models see no extra noise.

**Which checklist.**

| The work | Reporting | Risk of bias |
|---|---|---|
| A model predicting an individual's diagnosis or outcome | **TRIPOD+AI** (Collins et al., *BMJ* 2024; 27 items) | **PROBAST+AI** (Moons et al., *BMJ* 2025; 4 domains) |
| A single marker's prognostic value, including marker-by-marker screens | **REMARK** (McShane et al., 2005; Altman et al., 2012; 20 items) | reviewed as methods |
| A model built from markers first screened one at a time | TRIPOD+AI, and REMARK for the screen | PROBAST+AI |

CONSORT (randomised trials), STROBE (observational studies) and STARD
(diagnostic accuracy studies) are named when they apply, but not checked.

**How the result reads.** Reporting gaps get a section of their own, item by
item (`OBSERVED: TRIPOD+AI 10 missing`), with items it could not check marked
`NOT CHECKED` and the reason. Missing reporting items alone never produce
MAJOR CONCERNS: they are things to fix before submission, not a failed method.
A high PROBAST+AI risk of bias is a methods finding, labelled with its domain
(participants, predictors, outcome or analysis), and counts like any other.
Passing these checklists says the work is reported fully and is not obviously
biased; it does not say the model adds anything over the clinical factors,
which stays part of the methods review.

**Where the items come from.** The Adversary uses the web only to check a claim the
work makes, so for the checklists it reads a local copy of each checklist, [Reporting checklists](reporting_guidelines.md), which
the Bookworm sourced from the published papers on 14 October 2026 and keeps
current. It never recites a checklist from memory: an item number it reports is
one you can look up in that file. TRIPOD+AI and REMARK are reproduced word for
word under their CC BY licences; PROBAST+AI is paraphrased, because its licence
is non-commercial.

**Verdict vocabulary:** `Pass / Questions / Reject — <one-line why>`

> **You:** Adversary, review the classifier the Blacksmith just built.
>
> **Adversary:** Questions: your train/test split leaks: samples from
> the same patient appear in both folds, so the AUC is optimistic.

## Artist

Transforms data and findings into figures, plots, and presentation
materials that communicate science clearly. It maintains a rolling
project HTML report, produces ROC curves, confusion matrices, SHAP
plots and more, and insists every figure is legible, labelled, and
versioned. The Artist is shared across a group by design, giving a lab
a common look and feel across outputs even as different HQP extend it
with new plotting techniques over time. Its visual defaults (colour
schemes, fonts, and figure/presentation conventions) are configurable,
the same way every agent's defaults are (see the intro above): a lab can
point the Artist at, say, a university's brand palette and fonts and its
presentation best-practice guidelines, so every output the group
produces carries a consistent look.

**Verdict vocabulary:** `Rendered / Skipped / Failed — <one-line what>`

> **You:** Artist, make a publication-quality ROC curve from the
> Blacksmith's last run.
>
> **Artist:** Rendered: `roc_curve_xgboost.png` (300dpi) + `.pdf` saved
> to `./outputs/artist/figures/`.

## Teacher

The Teacher turns reasoning into understanding a learner can carry somewhere
else. You reach it by typing one verb — `teacher debrief`, `teacher explain
<thing>`, or `teacher course <subject>` — and it works in three modes:

- **DEBRIEF** is the "wait, what?" reflex. You fire it at the sentence Claude
  Code *just* wrote that didn't land — jargon where plain words existed, a small
  mechanism it just built described as though it were intricate, or a decision
  handed to you that it never explained — and it re-pitches that in plain words
  and says what follows. It is not a catch-up for a session you looked away
  from. It reads the tail of the actual session transcript rather than offering
  a plausible reconstruction, under rails that keep it to its own session and
  stop it reproducing the data it read.
- **EXPLAIN** covers any method, paper, statistical idea, codebase, or decision
  on request.
- **COURSE** is checked *first*, before either of the others: it recognises a
  subject that needs weeks rather than one sitting and hands it to the
  [`murmurent-course`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-course/SKILL.md) skill without writing
  anything. The failure it exists to prevent is a compelling one-shot page that
  substitutes for the learning — someone reads it, feels they understand, and
  never starts. The Teacher cannot invoke a skill (it is a subagent; a skill
  loads into its caller's context), so it returns a `Gap` naming the skill and
  the main session picks it up.

**It answers in chat** — one dispatch, no file. For a debrief that is a hard
budget of **60 seconds**, because it is read mid-task by someone who wants to
keep working: a debrief that arrives after they've moved on has failed however
good it is, so it reads the tail of the transcript rather than its history and
never writes a page. When you want an artifact to annotate or return to, that is
`teacher explain <thing>` with `--page`; it costs minutes and tens of thousands
of tokens and earns them. A page is self-contained HTML reviewed in
`lavish-axi`, where a "wait, what?" annotation carries the exact text range, so
the re-pitch targets the sentence that failed rather than the whole page — the
same move DEBRIEF performs against Claude Code's output. EXPLAIN pages also
carry a self-grading quiz.

It writes for a smart colleague from an adjacent field: bullet-led and
jargon-light, succinct and literal rather than folksy, scaling detail inversely
to the reader's expertise, with at most three technical terms each defined on
first use. Its discipline is refusing to fake understanding — it emits a `Gap`
(never a soft middle) whenever it cannot honestly reduce something to plain
language, on the conviction that the honest signal "the understanding isn't there
yet" is more useful than a fluent wrong explanation. A keeper can be written to
`./outputs/teacher/` and handed to the Oracle. The Teacher is prose-anchored —
figures go to the Artist, durable records to the Oracle, and planning questions
to the separately-installed `grilling` skill, which runs in your session and can
hold the back-and-forth a subagent cannot.

**Verdict vocabulary:** `Explained / Gap — <one-line on what was/wasn't understood>`

> **You:** Teacher, debrief — wait, what? It just said it "hoisted the seeding
> out of the per-call path into fixture scope to make the harness deterministic".
>
> **Teacher:** Explained: that means the test was picking new random numbers
> every run, so it passed or failed by luck; it now picks them once, at setup.
> "Deterministic" is the whole mechanism — same input every time, nothing more
> intricate under it.

> **You:** Teacher, explain why we can't just overwrite the append_only file.
>
> **Teacher:** Explained: a hook enforces append-only, so writing `file_2.csv`
> is the only path — here's the mechanism, and where it would differ if the file
> lived under `data/` instead.

## Scribe

The Scribe writes scientific prose: manuscript sections, grant text, figure
legends. It exists because Claude Code, after a session of code and commit
messages, tends to write science like a software engineer: justifying itself,
reaching for metaphors, adding "rather than" contrasts and dramatic one-line
sentences. A subagent starts with a clean context, so that register is not
carried in.

It has two jobs, inferred from what you give it:

- **Revise.** Give it a passage. It returns the passage rewritten, a list of
  each change with the rule it follows, and the sentences it removed, quoted so
  you can restore any of them. It never changes a fact, a number, a citation
  key, a `\label` or a `\ref`; a fact it doubts is flagged, not fixed.
- **Draft.** Give it results, figures and notes as files, and name the
  section. It writes it, leaving `[CITE: ...]`, `[N=?]` or `[CHECK: ...]`
  wherever a citation, a number or an interpretation is missing, rather than
  inventing one.

Its rules come from a PI's own writing, not from general advice. The writing
guide ([`scientific_writing.md`](scientific_writing.md)) was built from several
hundred rewrites and deletions a PI made by hand to text Claude Code had
written for two manuscripts, plus a profile of the finished papers. Most of
those edits change voice rather than facts, and the main move is cutting. Its
examples are invented. A lab can add real pairs from its own PI's edits in
`docs/scientific_writing_examples.md`, kept private while the papers are
unpublished, and the Scribe reads them too. If the guide is not on the
machine, the Scribe returns `Gap` rather than fall back on generic advice.

Two blind tests on 18 passages the PI later rewrote showed where it can be
trusted. Word-level fixes (intensifiers, metaphors, dashes, emphasis, sentence
length) matched his edits well. Deciding which whole sentences a paper does not
need takes knowledge of the whole manuscript, so the Scribe deletes only clear
cases (roadmaps, restatements, comments on the writing) and lists the rest
under **Consider cutting** for the author to decide.

**It returns text and never edits the manuscript itself.** The main session
applies it, because manuscripts synced with Overleaf have their own rules
(pull first, never rewrap a paragraph, commit promptly). It does not browse:
citations come from the project's `.bib` files or through the Bookworm, and it
hands reporting questions to the Adversary and wording about people to the
Conscience. It replies once, so for "try this paragraph three ways" use the
main session with the same guide.

A member can fork it (`murmurent agent fork scribe`) to build a version in their
own voice from their own edits.

After every revision it runs `murmurent integrity kept`, which compares the text
before and after and reports any number, citation or label that went missing.

**Verdict vocabulary:** `Revised / Drafted / Gap — <one-line on what was written or what is missing>`

## Conscience

The Conscience is both an equity, diversity, inclusion, and
decolonization (EDID) reviewer and a sex- and gender-based analysis
(SGBA) agent. It reviews experimental designs, text, and literature for
both concerns, and flags colonial framing, exclusionary language, and
narrow sampling, recommending concrete revisions. Its Indigenization
and decolonization guidance is grounded specifically in *Pulling
Together: A Guide for Curriculum Developers* (BCcampus, 2018), a
Canadian-context open resource, and it can draw on Tier-II oracle
knowledge the lab has recorded about EDID and sex/gender-based-analysis
practices. This review runs during workflow execution (for example,
flagging genes on sex chromosomes) rather than only after the fact.

**Verdict vocabulary:** `OK / Flagged / Designed / Explained / Gap — <one-line concern, blueprint, re-pitch or gap>`

> **You:** Conscience, review this cohort description for the grant.
>
> **Conscience:** Flagged: the cohort text implies a universal
> phenotype from a single-ancestry sample; let's name the population
> explicitly and note the generalisability limit.

> **You:** Conscience, check the abstract before I submit the grant.
>
> **Conscience:** Flagged: "suffers from" and "confined to a
> wheelchair" are exclusionary/ableist phrasing; use "has" and "uses a
> wheelchair" instead.

> **You:** Conscience, read the background section of this methods
> paper.
>
> **Conscience:** Flagged: the background frames the sampled community
> as a passive source of specimens rather than a partner; name the
> community, credit their contribution, and note any data-sharing
> agreement in place.

> **You:** Conscience, does this analysis need SGBA?
>
> **Conscience:** Flagged: the differential-expression list includes
> several X-linked genes but the model doesn't stratify or adjust by
> sex; re-run stratified by sex or add sex as a covariate before
> interpreting those hits.

> **You:** Conscience, review this cohort table for the manuscript.
>
> **Conscience:** Flagged: the cohort table never reports a sex/gender
> breakdown; add it so readers can judge whether the sample supports
> sex-stratified conclusions.

## Lawyer

Patent and IP counsel for the centre. Searches global patent databases
(Google Patents, Espacenet, USPTO, PatentScope, CIPO, DEPATISnet) for
genes, proteins, molecules, and devices, determines patent status, flags
freedom-to-operate concerns, and routes real FTO decisions through the
Research & Innovation Office rather than deciding them itself. Alongside
the Conscience, this brings regulatory and IP concerns into
decision-making during the work, not after.

**Verdict vocabulary:** `Clear / Conflict / Unknown — <one-line on patent landscape>`

> **You:** Lawyer, is MMP11 wide open for a biotherapeutic angle?
>
> **Lawyer:** Clear: no active composition-of-matter patents on MMP11
> inhibition found across USPTO/EPO/WIPO; nearest filing expired 2019.

## Millwright

Infrastructure provisioner and environment wrangler for a single lab.
It onboards new members (SSH keys, repo clone, CC config, Obsidian
vault), scaffolds new projects (GitHub repo, Slack channel, `immutable/` +
`append_only/` dirs), maintains the installations registry, and
health-checks existing environments, always requesting PI sign-off
before touching shared infrastructure. By default it first previews the
actions it would take (creating a channel, cloning a repo, setting up
directories) and waits for explicit confirmation before making any
change, so nothing happens to shared infrastructure without a human
approving it first. It is dedicated to the installation and
verification of all administrative protocols, periodically auditing
that channels, repos, disk space, and membership stay correctly wired.

**Verdict vocabulary:** `Provisioned / Skipped / Failed — <one-line on what>`

> **You:** Millwright, provision @didi for brca_imaging_genomics on
> lab-server.
>
> **Millwright:** "Wired. @didi is ready to connect on lab-server for
> brca_imaging_genomics."

## Centre Millwright

The centre-wide analogue of the Millwright. Every lab runs its own copy of
the Millwright, but there is exactly one Centre Millwright for the whole
centre (a **singleton**) running on the registrar's machine rather
than any PI's. It reconciles cross-lab infrastructure: per-project
filesystem ACLs on shared servers and cross-lab Slack/GitHub
membership. It does this through a drift-detection loop: **drift** is
the gap between a project's declared, intended membership and
configuration and the actual state of Slack, GitHub, and the
filesystem: for example a member who was removed from a project's
roster but never removed from its Slack channel. The reconcile loop
diffs declared state against actual state and applies the corrections
needed to close that gap. It always requests registrar sign-off before
writing to shared infra. It is the reference agent that operates at
centre scope rather than individual/group/lab scope.

**Verdict vocabulary:** `Reconciled / Drift / BLOCKED — <one-line on what changed or what is blocking>`

> **You:** Centre Millwright, reconcile example_core × brca-imaging.
>
> **Centre Millwright:** "Reconciled example_core × brca-imaging: 2 ACL
> grants, 1 Slack invite. 0 unresolved."

## Registrar

The administrative agent above any single lab. It tracks every lab,
core, and collaboration in the centre's registry, enforces invariants
(one PI leads at most one lab/core; collaboration member subsets must
resolve against real lab rosters), and surfaces an institution-level
view (including cross-group certification status) to the centre's
administrative head. It never looks inside a lab's own projects,
notebooks, SEAs, or personal Oracles: labs are opaque units from its
vantage point. It also acts as the centre's certificate authority,
issuing PI cards signed with the centre root key and publishing the CRL.
Beyond the live registry, the Registrar also maintains centre-level
institutional memory over time, for example, remembering which
institutional datasets of lasting value the centre holds, who curates
each one, and their provenance, so that knowledge persists across
personnel changes rather than leaving with whoever originally set it up.

**Verdict vocabulary:** `Recorded / Conflict / Skipped — <one-line on what>`

> **You:** Registrar, register a new core for the proteomics facility.
>
> **Registrar:** Recorded: `proteomics_core` added to `_registry.yaml`,
> pointer to its `murmurent_lab_mgmt_<lab>` repo unresolved pending
> first push.

## Security Guard

Scans diffs and outgoing artefacts for secrets, restricted paths, and
PHI patterns before they leave the lab. It checks for credentials, API
tokens, and key material; for protected-sensitivity projects, scans for
PHI-shaped patterns (OHIP/MRN/SIN-like strings, DOB-near-name
proximity); and treats `~/.murmurent/keys/**` as never-commit
territory. Under Murmurent's default data layout (see
[`memory.md`](memory.md)), `immutable/` holds a project's original inputs and
is read-only: nothing may modify or delete files there. The Security
Guard helps enforce that rule at the data-folder level by refusing any
PR that would modify `immutable/`, complementing the `raw_guard` hook that
blocks the same kind of change at the tool layer (before a write even
reaches disk). Always invoked on PRs that touch shared code or data, and
jointly maintains identity-key hygiene alongside the Millwright.

**Verdict vocabulary:** `Clear / Concerns / Blocked — <one-line why>`

> **You:** Security Guard, check this PR before I merge.
>
> **Security Guard:** Blocked: hardcoded API key at `src/foo.py:12`;
> load from env instead.

---

## Judge

Combines and presents the contributions offered to a project's question
(see [Project questions](project_questions.md) and
[Contributions](contributions.md)). Given a run package, it joins the contributions' outputs on
the question's candidate-identity key, applies the criteria the
question-poser supplied, and presents the candidates with full provenance. It
surfaces disagreement between contributions rather than hiding it, and computes a
single consensus only when the contribution outputs share a metric; otherwise it
presents the alternatives side by side. It never silently discards a contribution's
output, hands the combined presentation to the [Artist](#artist) for
expression, and its combination is reviewed by the [Adversary](#adversary).
Its ranking and decision strategy evolves in its own definition over time and
can be forked like any reference agent.

**Verdict vocabulary:** `Presented / Split / Insufficient — <one-line on the combined result>`

> **You:** Judge, combine the contributions for the sulfopin question.
>
> **Judge:** Split: the docking and ML contributions agree on the top two
> candidates, but the wet-lab affinities rank them in the opposite order;
> presenting both rankings side by side with the measured values flagged.

---

## Docent

The Docent is the guide to a **paper package** or a **thesis package**: a
manuscript kept together with a map (`paper.yaml` or `thesis.yaml`) that ties
each claim to the code and the data behind it. It works out which of two
people it is talking to from what they ask.

- **A reader, reviewer or examiner.** Every answer comes with a location: the
  section, the figure, the file under `exp/`, the data path. When the work
  does not address a question it says `Absent`, and does not guess. Asked
  about a number, it runs the code behind the claim again before reporting
  it. Each question and its answer are added to `queries/<handle>/<date>.md`,
  which is only ever added to.
- **The author or candidate.** It walks them through `murmurent paper init`
  or `murmurent thesis init`, then `check` and `build`, the defence talk
  (`murmurent thesis talk`) and the institution's submission paperwork
  (`murmurent thesis paperwork`), asking the Clerk for the steps that are
  specific to the institution.

It never grades and never edits the manuscript, the thesis or the data. It
writes only under `build/` and `queries/`, and it works offline, because a
thesis is not public. Everything about the packages:
[`docs/paper_package.md`](paper_package.md).

## Clerk

Ask the Clerk anything about your institution: who runs an office and how to
reach them, when a course's final exam must be printed, what a procedure
requires next and by when, the holidays in a count of working days, the
letterhead. It reads the answer off the institution's own web pages (a web
search limited to the institution's domains, then the page), tells you which
page and when it read it, and says `Unknown` when the institution's pages do
not say. Never from memory: a language model "knows" a great deal about any
university, and some of it is years old.

What it looks up goes into the **institution pack**
(`institution/<unique_name>/`), its memory: the question, the answer, the
page, the date. Nobody precomputes it. A remembered fact is re-read from its
page every time before the Clerk relies on it (the memory says where to
look), a weekly refresh re-reads the rest, and every answer carries its date. A centre keeps a few
things there on purpose (the thesis procedure, holidays, the letterhead); a
company is a different pack, not a different agent.

Three jobs on top: **check** a document's office holders, emails, postal
codes and letterhead; **compute** a date in working days that never lands on
a holiday; **walk** a procedure to its next steps with their forms. The
Docent asks the Clerk for the institution-specific paperwork. Everything
about the pack: [`docs/institution_pack.md`](institution_pack.md).

When it reads several pages together, it opens a page again before crediting
a fact to it, because facts can be mixed up between pages fetched at the same
time. The Bookworm and the Prospector do the same.

## Prospector

Tell the Prospector who is asking (a student, a postdoc, a PI), the field and
the condition or subject, citizenship if it matters, and how far ahead to
look, or point it at a scholarship application, a grant or a website to take
those from. It returns the funding opportunities that person may apply for,
each read today off the funder's own page: who may apply and why this person
qualifies, what it pays, the registration or letter-of-intent date and what
that asks for, the full deadline, the institution's internal deadline from the
research office's rule, the link and the date read. What it could not read is
`UNRESOLVED`, never guessed; what it searched and did not find is listed, so
an empty result still says something.

It starts from the **funder registry** ([`docs/funders.md`](funders.md)), the
agencies people here apply to most, in tiers: the institution's own
competitions (from the institution pack), the province, the country, the
disease or field, the world. The registry holds the common ones; the
disease-specific and the international it searches for per request, and
proposes to the bookworm, who keeps the registry. On request it writes the
report as a self-contained HTML page and the deadlines as a calendar file
under `./outputs/prospector/`.

It stops at the gate. The scribe writes the application; the clerk walks the
institution's paperwork. A query carries the profile's public terms and never
a sentence of a document or a person's name.

## Lookout

The Lookout keeps a repository current: it reads where new tools, models,
releases and techniques appear and reports the few that would improve the
repository it is run in. In murmurent's own repository, twice a week, as a routine, or whenever
you ask it a question, it reads murmurent's own files first, then its own
earlier reports, then every page on the **watch list** ([`docs/watch.md`](watch.md)):
the Claude Code changelog and the Agent SDK, Anthropic's engineering notes,
the Antigravity and Codex changelogs, the MCP specification, arXiv by fixed
queries, the community lists, and named YouTube channels by their transcripts
(`scripts/lookout_videos.py`), with each channel's yield kept on the list so the
worthwhile ones are learned over time.
It judges each item by one question, which agent gains and how, with
life-science-specific items first and general ones only when it can name
the agent, rule or hook that would gain, and reports at most ten, each
leading with why it is suggested, in plain words, then `ADOPT`, `CONSIDER` or
`WATCH` and the effort to build it, and only then what it is, the murmurent
file it would touch, the link and the date read. An empty run lists what it
read, so silence is never ambiguous.

As the routine, each report is a GitHub discussion in the Lookout category
(an issue labelled `lookout` in a repository without one), and the reports
are also its memory: nothing is reported twice. It installs nothing and edits
nothing; the PI decides, the main session builds and the inspector checks, the bookworm keeps the watch
list, and an `ADOPT` that touches hooks, secrets or patient data names the
security guard as its first reviewer. A query carries public terms and never
the centre's name or a file path. The guide: [`docs/lookout.md`](lookout.md); the
timers: [`docs/watch_timers.md`](watch_timers.md).

**In any other repository** it is on unless turned off (`murmurent lookout
off`), it reads nothing until a person has approved its list, and its list is that repository's own `lookout_watch.md`: pages, video
channels and searches that a person approved in a terminal (`murmurent
lookout approve`). It reads them through `murmurent lookout sources` and
reads nothing else, judges each item against that repository's files, and
with no list drafts one for a person to edit and approve. See
[Setting it up in a repository](lookout.md#setting-it-up-in-a-repository).

It does not read the literature for a project. That is the Bookworm's watch
(see its own section above, and [The literature watch](bookworm_watch.md)).
`murmurent config lookout off` turns the lookout off on a computer, whatever
the repositories say.

## Detective

Point the Detective at a manuscript, yours or one you are reviewing, and say
whose it is, where it stands (draft, under review at which journal,
published) and which model is reading it. It investigates the **record** the
paper rests on, not the science: whether every cited paper exists, is the
paper the bibliography claims and says what the sentence says; whether every
data accession exists at its archive and is public; whether the availability
statement meets the journal's own policy, read from the journal's page;
whether the numbers behind the central claims trace to their source; whether
a passage was generated and never read back; and, when an image tool is
available, whether a figure panel is reused. It reports in four tiers and
never above the evidence: `PROVEN` only where a registry's own answer is the
proof and is quoted, `SUSPECTED` with what would settle it, `NOTED` for a
fact with no verdict, `CLEAN` for what was checked and held. It never names
intent or a person; every finding is about the manuscript.

The parts that need no judgement are one command, `murmurent integrity check`
([`docs/integrity.md`](integrity.md)): citations, accessions, availability
wording, leftover phrases, the journal in DOAJ and the **journal registry**
([`docs/journals.md`](journals.md), which the bookworm keeps and holds facts
with dates, never the word predatory). The detective adds the reading, refers
what it cannot judge to the adversary once, and renders the manuscript's own
text with every finding highlighted where it sits, as an HTML page and, for a
PDF, as highlights in a copy of the PDF, under `./outputs/detective/`.

It is gated. A manuscript under review is confidential, and many journals
forbid giving one to an AI tool; the detective reads the journal's reviewer
policy first, quotes it, and stops if it forbids. Nothing of the text leaves
the machine: only identifiers and the journal's name go to the registries.
It uses no AI-text detector, never calls a figure duplicated on its own eye,
never grades, and never writes to an editor.

## Where to go next

| You want to… | Read |
|---|---|
| Understand the memory each agent draws on | [`memory.md`](memory.md) |
| See the personal ↔ lab Oracle publish flow in detail | [`oracle-workflow.md`](oracle-workflow.md) |
| See the full commons roster in context | [`CLAUDE.md`](https://github.com/hallettmiket/murmurent/blob/main/CLAUDE.md#reference-agents-the-commons) |
| Read the manuscript's framing of agents and projects | the Murmurent manuscript (private; Results § "Each user inherits a robust agentic AI operating system", Methods § "Reference agents and verdict vocabulary") |
