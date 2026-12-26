# Murmurent — an agentic AI village for a research centre

Murmurent is shared agentic-AI infrastructure that lets research groups
work independently, pool agents and data when collaboration benefits
them, and accumulate institutional knowledge across every project.

An overview is in [`docs/index.md`](docs/index.md) and
[`docs/overview.md`](docs/overview.md). In short:

- **No central orchestrator.** Each group runs its own projects with
  the shared agents and rules, and retains authority over its own
  members and data. Distributing control this way limits the scope of
  any single failure and preserves each group's autonomy. The project
  is the one unit of work: every new project keeps a decision log
  (`decisions/`) and a record of defects (`how_this_project_breaks.md`).
- **Four social units**: individual members; groups (each a lab or a
  core, led by a PI); projects (units of work that bring members
  together, potentially across groups); and the administration
  (centre-level governance and registry).
- **The commons** = centre-wide AI infrastructure every member draws
  on (reference agents + data-governance rules + baseline workflows).
  Group/core toolkits are built on top.

## Reference agents (the commons)

Defined in [`agents/`](agents/), symlinked into `~/.claude/agents/`
by [`scripts/setup.sh`](scripts/setup.sh). Each MUST begin its final
reply with a ≤200-char verdict line (see
[`rules/headline_first.md`](rules/headline_first.md)).

| Agent | Role |
|---|---|
| [`oracle`](agents/oracle.md) | Personal research memory (per-user Obsidian vault) |
| [`lab_oracle`](agents/lab_oracle.md) | Lab-shared institutional memory (read-only; promoted via `murmurent oracle publish`) |
| [`bookworm`](agents/bookworm.md) | Literature + database integration. The main guard against invented statistics and wrong citations: runs `murmurent cite check` on every identifier it reports, traces each outside number to the study that measured it, and labels each one `VERIFIED` / `MISMATCH` / `RETRACTED` / `SECONDARY ONLY` / `UNRESOLVED`. A review of a whole field runs through Anthropic's `deep-research` skill in the main session, and the bookworm then checks and labels every citation in the report before it reaches anyone. **Watches the literature for a repository's own goals**, by hand or on a timer, on unless turned off (`murmurent bookworm watch off`) and waiting until a person approves its searches: PubMed, bioRxiv and medRxiv through Europe PMC, and arXiv, searching only with the searches a person approved in `bookworm_watch.md` (`murmurent bookworm watch approve`), and reporting at most ten papers as `READ` / `CONSIDER` / `WATCH`. Guide: [`docs/bookworm_watch.md`](docs/bookworm_watch.md) |
| [`blacksmith`](agents/blacksmith.md) | The analysis engineer: statistics (mixed models, survival, multiple-testing correction, power), models, sequencing and single-cell pipelines (Snakemake, Nextflow), apps to explore a result, in Python or R. Writes a one-page plan before a pipeline of several stages and waits for approval; hands large runs to the [`millwright`](agents/millwright.md); asks the [`inspector`](agents/inspector.md) to test code before it is shared or run at scale. Code a second person or project depends on becomes shared code, which the main session builds following [`docs/code_work.md`](docs/code_work.md) |
| [`inspector`](agents/inspector.md) | Independent code tester: from what code is supposed to do, writes and runs tests for the awkward cases (empty input, missing values, a single sample, the wrong shape, a rerun), runs the repository's own tests and re-runs the builder's claims. Reports each defect with the input that breaks it and a test that shows it; never fixes, writes only new test files under `./outputs/inspector/`, installs nothing, runs nothing large. Not the science (the [`adversary`](agents/adversary.md)), not leaks (the [`security_guard`](agents/security_guard.md)). On request: a member, the blacksmith, or the main session before shared code is merged. Verdicts `Sound / Defects / Not checked`. Guide: [`docs/code_work.md`](docs/code_work.md) |
| [`adversary`](agents/adversary.md) | Methodological audit + peer review; auto-refers IP-bearing work to the [`lawyer`](agents/lawyer.md) and folds their verdict into its own; checks written-up prediction models against TRIPOD+AI and PROBAST+AI, and single-marker studies against REMARK, from [`docs/reporting_guidelines.md`](docs/reporting_guidelines.md); on a write-up, second-checks the sources with `murmurent cite check` and traces the numbers behind the central claims |
| [`artist`](agents/artist.md) | Visualization, communication, education |
| [`teacher`](agents/teacher.md) | Three modes, one entry point — `teacher debrief` \| `explain` \| `course` (see below). Debrief is "wait, what?" — fired at the sentence CC just wrote that was jargon, overcomplicated, or handed you an unexplained decision; it re-pitches that in plain words in chat, under 60s, from the tail of the real session transcript. Explain covers any method or paper; course recognises a subject and hands it to the course skill. Only explain renders a self-contained HTML page, on request, annotated in `lavish-axi` — where "wait, what?" gets that same re-pitch. Bullet-led and jargon-light, and it makes things **visual — reusing before drawing**: first a real image it found and may reuse (inlined with its licence, captioned with what to notice), then a video it actually loaded, and only then something hand-drawn (inline SVG, mermaid, a slider) when nothing suitable exists or the reader needs a knob to drag. Figures needing real data still go to the [`artist`](agents/artist.md). It has `WebSearch`/`WebFetch` for exactly this, **scoped: `debrief` is offline entirely**, since a search query is outbound text and session transcripts are not public. It never emits a URL, title, or attribution it did not load; citations it cannot verify escalate to the [`bookworm`](agents/bookworm.md). (persona: Richard Feynman — answers to "Feynman") |
| [`conscience`](agents/conscience.md) | EDID + bias review. **Reviewing is the default and is not a mode** — located, line-by-line findings, every one with a citation, and its rules bind whatever else the agent is doing. One entry point, no mode to select: it is pointed at something and infers from it whether one of two other things is wanted instead, each inferred rather than named: **explain** fires on a flag the author disputed or missed, and re-pitches that one flag — in chat, or on request as an HTML page annotated in `lavish-axi`; it either teaches the concept or names an existing training module. and **design** fires when nothing has been built yet, returning the equitable blueprint — the design itself, not objections to one already built. Never speaks for — or as — a marginalized community; searches the web for what its curated resources do not hold, though only the [`bookworm`](agents/bookworm.md) can add to them. **No persona:** it works in a tradition (bell hooks, Freire, Lorde, Baldwin) and cites it rather than impersonating it. |
| [`scribe`](agents/scribe.md) | Scientific writing: manuscripts, grant text, figure legends. **Revise** rewrites a passage in the house style and lists each change with its rule, never changing a fact, number or citation; **draft** writes a section from results and notes, leaving `[CITE]`/`[N=?]` gaps rather than inventing. Follows [`docs/scientific_writing.md`](docs/scientific_writing.md), built from the PI's own hand edits. Returns text; never edits the manuscript itself. |
| [`docent`](agents/docent.md) | Guide to a queryable **paper package** or **thesis package** ([`docs/paper_package.md`](docs/paper_package.md)). For a reader, reviewer or examiner: every answer with a location, `Absent` when the work does not address it, re-runs a claim's code before reporting a number, logs each question to `queries/`, append-only; offline. For the author or candidate: walks them through `murmurent paper`/`thesis init`, `check`, `build`, the defence talk (`thesis talk`) and the institution's submission paperwork (`thesis paperwork`). Never grades, never edits the work. |
| [`clerk`](agents/clerk.md) | Institution expert: ask it anything about your institution and it reads the answer off the institution's own web pages (a web search limited to the institution's domains, then the page), names the page and the date it read it, and remembers the fact in the **institution pack** ([`docs/institution_pack.md`](docs/institution_pack.md)), its memory, so the next person gets it fast and a scheduled refresh re-reads it; a remembered fact is re-read from its page every time before it is relied on. Three jobs on top: **check** a document's office holders and addresses, **compute** a date in working days that never lands on a holiday, **walk** a procedure to its next steps. Never from memory; `Unknown` when the institution's pages do not say. Verdicts `Correct / Fix / Unknown`. The docent asks it for the institution-specific paperwork. |
| [`prospector`](agents/prospector.md) | Funding scout. Given who is asking (student, postdoc, PI), their area and horizon, finds the opportunities they may apply for, internal and external, reading each off the funder's own page: who may apply, what it pays, the letter-of-intent and full deadlines, what the pre-application asks for, the link, the date read. Starts from the **funder registry** ([`docs/funders.md`](docs/funders.md), bookworm-kept) and the institution's own competitions in the institution pack, then searches for the disease-specific and the international. Reports the institution's internal deadline rule beside each external deadline; `UNRESOLVED` for what it could not read today. Does not write the application and does not walk the paperwork (the [`scribe`](agents/scribe.md) and the [`clerk`](agents/clerk.md)). Verdicts `Found N open / None open / Unknown`. |
| [`detective`](agents/detective.md) | Research-integrity investigator for a manuscript, yours or someone else's: whether the **record** it rests on is real and reachable. Runs `murmurent integrity check` (every citation through the registries, every data accession at its archive, the availability wording, leftover language-model text, the journal in DOAJ and the **journal registry** [`docs/journals.md`](docs/journals.md), bookworm-kept), then reads: citations against the sentences, the numbers behind the central claims to their source, the availability statement against the journal's own policy page. Four tiers and never above the evidence: `PROVEN` only where a registry's own answer is the proof, `SUSPECTED` with what would settle it, `NOTED` for a fact with no verdict (a generated passage is a fact, not a violation; no detector, no score), `CLEAN`. Never names intent or a person: the subject is the manuscript. Figures only through a named image tool, at most `SUSPECTED`. Refers what it cannot judge to the [`adversary`](agents/adversary.md), once, in the foreground. Gated by confidentiality: a manuscript under review is read only where the journal's policy allows and only on the institution's own model. Returns the manuscript's text with every finding highlighted where it sits (`murmurent integrity report`, HTML, and an annotated PDF). Verdicts `Clean / Suspected / Proven`, or `Not checked` when the confidentiality gate stops every check. |
| [`lookout`](agents/lookout.md) | The village's watch for what is coming over the hill: in whatever repository it is run, it reads where new tools, models, releases and techniques appear and reports the few that would improve that repository. **In murmurent's own repository**, on a schedule (twice a week through `/routine`) or on request, it reads the places where new agentic-AI techniques appear, from the **watch list** ([`docs/watch.md`](docs/watch.md), bookworm-kept): Claude Code and the Agent SDK, Anthropic's engineering notes, the other harnesses, the MCP specification, arXiv, the community lists, and named YouTube channels read by their transcripts. Judges each against murmurent's own files and its life-science mandate and reports at most ten, each with where it was found and leading with why in plain words, then the label, the effort to build it, what it is, the file or agent it would touch, the link and the date read, and `ADOPT` / `CONSIDER` / `WATCH`; one GitHub issue labelled `lookout` per run, its earlier issues as its memory. **In any other repository**, on unless turned off (`murmurent lookout off`) and waiting until a person approves, its list is the repository's own `lookout_watch.md`: pages, video channels and searches a person approved in a terminal (`murmurent lookout approve`), read through `murmurent lookout sources` and nothing else; with no list it drafts one. Installs nothing and edits nothing; what it recommends is built by the main session and checked by the [`inspector`](agents/inspector.md). It does not read the literature for a project (the [`bookworm`](agents/bookworm.md)'s watch); `murmurent config lookout off` turns it off on a computer. Guide: [`docs/lookout.md`](docs/lookout.md). Verdicts `Found N worth a look / Nothing new / Unknown`. |
| [`lawyer`](agents/lawyer.md) | Patent counsel + freedom-to-operate; reached on request **or** by automatic referral from the [`adversary`](agents/adversary.md) mid-audit — triages first, so a referral with no IP surface costs one step, not six database searches |
| [`millwright`](agents/millwright.md) | Infrastructure provisioner. Also the lab's hand on a compute cluster ([`docs/cluster.md`](docs/cluster.md)): sends work to the lab's Slurm partition on its own account, watches it, brings results back into `append_only`, reports each storage tier's use, and scans the partition for the PI. Runs the reference agents' graded cases after an agent changes (`murmurent agent eval --changed --issue`, operation 12; [`docs/agent_eval.md`](docs/agent_eval.md)) |
| [`centre_millwright`](agents/centre_millwright.md) | Centre-wide infrastructure reconciler (cross-lab ACLs, drift loop) |
| [`judge`](agents/judge.md) | Combines and presents the contributions members offer to a question a project poses (`murmurent project question`; [`docs/project_questions.md`](docs/project_questions.md)) |
| [`registrar`](agents/registrar.md) | Centre-wide registry of labs/cores/collaborations |
| [`security_guard`](agents/security_guard.md) | Secrets, PHI, world-accessible files audit |

Group/core toolkits build on top of the commons — discipline-specific
agents (medchem, segmenter, cohort, …) live in the owning group's
own repo and compose against this reference set.

## Hard rules (always loaded)

Auto-loaded into every CC session via `~/.claude/rules/`:

- [`rules/data-storage.md`](rules/data-storage.md) — the `immutable/`
  directory is read-only and `append_only/` is append-only (data lives under
  `$MURMURENT_DATA_ROOT`; legacy `raw/`/`refined/` and `MURMURENT_LAB_VM_ROOT`
  stay recognized during the transition). Upheld for agents by the
  [`raw_guard`](src/murmurent/hooks/raw_guard.py) +
  [`protected_paths`](src/murmurent/hooks/protected_paths.py) hooks, which
  refuse deletes and overwrites under immutable/append_only **from inside a
  Claude Code session**, and the
  [`data_root_guard`](src/murmurent/hooks/data_root_guard.py) hook for the
  rest of the root: `modifiable/` is free, `mothballed/` takes new files only,
  and elsewhere a new file is written freely, an overwrite is refused and a
  delete asks the member first. **A refusal is final:** an agent a hook refuses
  stops and tells the member, and does not make the same change another way.
  This is a guardrail, not a security perimeter: the
  hooks are per-user and inert in a plain shell, in a script run outside a
  session, and for any member who has not installed them. The trees themselves
  are group-writable on disk.
- [`rules/project-structure.md`](rules/project-structure.md) —
  `<repos>/<project>/<project>/{exp,src,obsolete,data}` (`murmurent config repos-root` prints `<repos>`), snake_case, integer-versioned files.
- [`rules/oracle_schema.md`](rules/oracle_schema.md) — every Oracle
  entry needs `title`, `date`, `project`, `sensitivity`, `tags`, `sources`.
- [`rules/headline_first.md`](rules/headline_first.md) — every agent's
  final reply leads with a ≤200-char verdict.
- [`rules/slack.md`](rules/slack.md) — Slack-posting protocol: after
  every `git push`, `murmurent project note "<text>"` posts to the channel the
  repository's notes belong in (its project's, else the lab's, else nowhere);
  a session never picks a channel itself. Which workspace and bot is a
  deployment fact and lives in `rules/local/`. How every kind of message is
  routed: [`docs/slack_routing.md`](docs/slack_routing.md).
- [`rules/optional_helpers.md`](rules/optional_helpers.md): an agent may use a
  plugin, skill or connector from outside the commons only when it is present
  in the session, only in its `## Optional helpers` section with the fallback
  beside it, and never as a requirement; absent means do without and say so.
  Each agent's `harnesses:` block records where it is verified, degraded or
  untested ([`docs/harnesses.md`](docs/harnesses.md)).
- [`rules/shared_code.md`](rules/shared_code.md): code other people depend on is
  shared code; a session changing it reads the existing code and tests first,
  writes a short design note for a person to approve, keeps changes small with
  tests and documentation, and asks the [`inspector`](agents/inspector.md) before
  merging. Agents' referral blocks are sent on in the same turn. Guide:
  [`docs/code_work.md`](docs/code_work.md).
- [`rules/voice.md`](rules/voice.md) — read the voice guidelines at the start
  of every session, before writing anything a person will read. Points at
  [`output_styles/plain_english.md`](output_styles/plain_english.md) for the
  general voice, and at a repository's own `CLAUDE.md` where it is stricter.

**Deployment-specific rules.** A centre may add its own rules under
`rules/local/`, which `scripts/setup.sh` symlinks alongside the shared
ones when the directory exists. That is where private repos, Slack IDs
and local conventions belong, so that nothing tied to one centre reaches
another. A fresh clone has no `rules/local/` and simply skips it.

## Output style: how murmurent writes

[`output_styles/plain_english.md`](output_styles/plain_english.md), symlinked
into `~/.claude/output-styles/` by [`scripts/setup.sh`](scripts/setup.sh).

An output style replaces Claude Code's default instructions about how to
write. Murmurent ships one because **every document this project produces is
read by working researchers, not by software engineers**, and the default
register is written for the latter. It sets: as little jargon as possible with
every term defined where it is first used; **no em dashes**; plain, direct
sentences; the answer before the detail; one way to do a thing, with the
alternatives in the documentation.

It sets `keep-coding-instructions: true`, so code is written exactly as
before. Only prose changes.

**Read it at the start of every session.** [`rules/voice.md`](rules/voice.md)
is auto-loaded and says so, because the style file itself is only active when
a member has selected it, and subagents never inherit it.

Linking it makes it available; it is not automatic. Select it per machine with
`/config` -> Output style, then restart Claude Code. It applies to the main
conversation, not to subagents, which each carry their own instructions.

## User-invocable skills (the commons)

Defined in [`skills/`](skills/), symlinked into `~/.claude/skills/` by
[`scripts/setup.sh`](scripts/setup.sh). Each is a single-purpose slash
command available in any murmurent-bootstrapped CC session.

| Skill | Role |
|---|---|
| [`/murmurent-push`](skills/murmurent-push/SKILL.md) | Murmurent-aware stage/commit/push: skips per-machine + secret-shaped files, refuses large files that belong in `append_only/`, never touches the data root's `immutable/`\|`append_only/` (or legacy `raw/`\|`refined/`), posts a Slack release note. Use instead of generic `/commit-push` for any **murmurent-ready** repo (one with a `.murmurent.yaml` marker). |
| [`/murmurent-project-push`](skills/murmurent-project-push/SKILL.md) | Project-WIDE commit/push: backs up **every** repo a project owns (via `murmurent project push`), running the `/murmurent-push` pre-flight per repo (secret scan, secret-shaped names, governed-data + large-file guards). A repo that fails is blocked, the rest proceed; one plain-language summary + one Slack note to the project channel. Use to "back up my whole project". |
| [`/murmurent-update-me`](skills/murmurent-update-me/SKILL.md) | Post a plain-English status update for the current project to its Slack channel: what is running, what finished since the last update, what is blocked and on whom, and next steps. Facts come from a read-only script (running jobs on every lab account, the agent log, outputs, quality gates, git, GitHub progress issues) and win over the state document where they disagree. Refuses credentials, `publication/` paths and counts under six. Per-project settings in an optional `update_me:` block of `.murmurent.yaml`. `dry-run` shows the text without posting. |
| [`/murmurent-machines`](skills/murmurent-machines/SKILL.md) | The load on every machine you can reach, as the table `murmurent machines load` prints, verbatim and uninterpreted: cores and GPUs busy of total, people or jobs, who. `usage` shows each storage tier instead; `status` only says which machines answer. For when you want the numbers, not the millwright's reading of them. |
| [`/murmurent-lookout-videos`](skills/murmurent-lookout-videos/SKILL.md) | The lookout's video step, run from your own computer because YouTube refuses transcripts to the cloud machines the scheduled lookout runs on: lists what the watch list's channels uploaded since the last lookout issue, reads the relevant ones by their transcripts (through a server of yours named in `MURMURENT_LOOKOUT_VIA` when YouTube refuses this computer too), has the lookout judge them, and adds a comment to that issue. By hand, or on a timer as a desktop-app scheduled task. `dry-run` shows the comment without posting. |
| [`/murmurent-admin`](skills/murmurent-admin/SKILL.md) | Prime context before admin-level (centre / mayor / registrar / join / provisioning) work: reloads murmurent's purpose from the code and docs, and pins Obsidian maps-legends and CC guidance to the top. A centre with its own reference documents adds them via `rules/local/`. |
| [`/murmurent-reset`](skills/murmurent-reset/SKILL.md) | Back up, then reset this machine's murmurent state to a fresh start (so `centre-init` is first-run again). Tiered `centre`/`install`/`full`; always tarballs `~/.murmurent` first; credentials + other-project installs are protected behind explicit `--nuke` flags; `--dry-run` previews. Use for a clean slate / fresh copy from the repo. |
| [`/murmurent-onboard`](skills/murmurent-onboard/SKILL.md) | Mayor/registrar helper: process an incoming **encrypted** join-request email end to end — decrypt + file it, show who's asking, then (on explicit OK) approve + provision (lab/core Slack channel, GitHub repo, FS ACLs) or decline. Approval reads the Slack token from env **or** the `~/.config` file so the channel is created without exporting anything. |
| [`/murmurent-course`](skills/murmurent-course/SKILL.md) | **COURSE mode of the [`teacher`](agents/teacher.md)** — reached by typing `teacher course <subject>`, not by the slash command. Teaches a subject across **multiple sessions** using a course directory as stateful memory: interviews for the mission, sources it through the [`bookworm`](agents/bookworm.md), writes self-contained HTML lessons the learner annotates in `lavish-axi`, and keeps learning records so it never re-teaches what they've demonstrated. Sources **watching as well as reading** — every lesson carries a drawn figure, and where a public explainer beats the page, it assigns the video and writes the bridge instead of competing. Runs in the main session — a subagent can neither interview nor persist. |

## The `teacher <mode>` convention

The [`teacher`](agents/teacher.md) has **three modes**, and one entry point. Type the verb;
never the slash command:

| You type | What runs | Why |
|---|---|---|
| `teacher debrief` (at the sentence that lost you) | the **subagent**, DEBRIEF mode | isolated context is the point — it reads the transcript under rails the main session doesn't have |
| `teacher explain <thing>` | the **subagent**, EXPLAIN mode | one artifact, one sitting; keeps the reading out of your context |
| `teacher course <subject>` | the **[`murmurent-course`](skills/murmurent-course/SKILL.md) skill**, in the main session | a course must interview you and persist; a subagent can do neither |

If the main session mis-routes a course request to the subagent, **mode 3 catches it** — teacher
returns `Gap — this is a course, not an explanation` and names the skill, and the session
invokes it on the rebound. Primary and fallback, not redundancy.

**A debrief is "wait, what?", not a catch-up.** Fire it at the sentence CC just wrote that
was jargon, that made a small mechanism it just built sound intricate, or that asked you to
decide something it never explained. It re-pitches *that* in plain words and says what
follows. It is not for narrating a session you looked away from.

**It answers in chat, in under 60 seconds, and stops.** No file, one dispatch, reading the
tail of the transcript rather than its history — it is read mid-task by someone who wants to
keep working, and a debrief that arrives after you've moved on has failed however good it is.
Want an annotatable artifact? That's `teacher explain <the thing>`, which is allowed to cost
minutes and tens of thousands of tokens. A debrief isn't.

**A debrief does not ask you planning questions.** Deciding what to do next is a back-and-forth,
and a subagent replies once and never hears your answer. Use the **`grilling`** skill for that —
not part of the commons; install it with `npx skills add mattpocock/skills`. It runs in your
session, so it can actually follow up.

## Linked references (loaded on-demand)

- [`docs/lab_loop.md`](docs/lab_loop.md): lab-in-the-loop projects (`murmurent loop`, `murmurent assay`):
  a question worked in cycles of design, make, test and analyze, with written job memos for the
  bench work, results returned as checked tables, and a named person's signature at each stage.
  The [`adversary`](agents/adversary.md) audits each bench design against eight rules. The plan
  and where the first build differs from it: [`docs/lab_loop_plan.md`](docs/lab_loop_plan.md).
- [`docs/edid_resources.md`](docs/edid_resources.md) — the EDID resource pool the
  [`conscience`](agents/conscience.md) cites from: five domains, each with its own
  *flag this / suggest that* directive, plus an ingestion backlog the bookworm owns.
- [`docs/reporting_guidelines.md`](docs/reporting_guidelines.md): TRIPOD+AI, PROBAST+AI and
  REMARK, item by item, with source and date checked: what the [`adversary`](agents/adversary.md)
  checks a written-up prediction model or marker study against. The bookworm keeps it.
- [`docs/funders.md`](docs/funders.md): the funder registry the [`prospector`](agents/prospector.md)
  starts from, tiered institution / province / country / disease or field / international, each
  entry with the page that lists its competitions and the date checked; the bookworm keeps it. The
  institution's own tier lives in the institution pack's `funding.yaml`.
- [`docs/journals.md`](docs/journals.md): the journal registry the [`detective`](agents/detective.md)
  reads: what DOAJ, COPE, the indexes and a journal's own pages said on the date read, never the
  word predatory; the bookworm keeps it. [`docs/integrity.md`](docs/integrity.md): `murmurent
  integrity check` and `report`, the detective's deterministic half.
- [`docs/watch.md`](docs/watch.md): the watch list the [`lookout`](agents/lookout.md) reads, the pages
  where new agentic-AI techniques appear, each with what to read, how it loads and the date read;
  the bookworm keeps it. The lookout's guide, for any repository (its own `lookout_watch.md`, approval, the report, turning it off): [`docs/lookout.md`](docs/lookout.md).
- [`docs/bookworm_watch.md`](docs/bookworm_watch.md): the Bookworm's literature watch for a repository's goals: the profile, approval, where reports go.
- [`docs/watch_timers.md`](docs/watch_timers.md): running either watch on a timer: on your own computer for your repositories, the cloud task and the video step for murmurent's own lookout.
- [`docs/issue_queue.md`](docs/issue_queue.md): the shared issue queue (`murmurent queue`): a project member stamps an issue ready, a member's own session works it in a worktree, and it comes back as a draft pull request with a report for a different person to review; what it protects against and what it does not. Plan: [`docs/issue_queue_plan.md`](docs/issue_queue_plan.md).
- [`docs/oracle-workflow.md`](docs/oracle-workflow.md) — personal vs lab Oracle, publish flow, MCP search.
- [`docs/obsidian-usage.md`](docs/obsidian-usage.md) — vault-side conventions + cross-reference to vault's own `CLAUDE.md` and `maps-legends/`.
- [`docs/vscode-workflow.md`](docs/vscode-workflow.md) — launcher, 4-quadrant layout, agent reporter, tmux copy-paste.
- [`docs/setup.md`](docs/setup.md) — per-machine + per-project install steps.
- [`training/README.md`](training/README.md) — the training videos, all watchable at
  <https://mikehallett.science/assets/videos/>: the 7-minute getting-started video,
  the thesis-package walkthrough, and one two-minute movie per agent, each with
  chapter times and a transcript (`.srt`), and how to update them;
  plus a start-to-finish guide to using ElevenLabs from Claude Code (student offer, API key, connector).
- [`docs/vault-setup.md`](docs/vault-setup.md) — members: create/adopt your
  personal vault (`murmurent vault init [--adopt]`); the symlinked-folder gotcha.
- [`docs/ready_vs_projects.md`](docs/ready_vs_projects.md) — "murmurent-ready"
  (repo-level: `.murmurent.yaml` + commons agents) vs. a project
  (governance-level: repos + certified members, in `cert_projects/`).
- [`docs/reconcile.md`](docs/reconcile.md) — `murmurent reconcile` drift-detection routine + daily `/routine` schedule.
- [`docs/service_account.md`](docs/service_account.md): running the server's two
  policing timers (weekly space scan, weekday etiquette check) under a lab service
  account instead of the PI's login; the `space_dir` policy setting that lets the
  PI keep reading the scan's table.
- [`docs/versioning.md`](docs/versioning.md) — CalVer scheme (`YYYY.M.MICRO`),
  single-source version in `__init__.py`, when to bump vs not, releases; schema
  versions are independent.
- [`docs/style/code-style.md`](docs/style/code-style.md) — Python/R style
  preferences (CC follows the same defaults; this is for human reference,
  not always-loaded).
- [`docs/style/documentation.md`](docs/style/documentation.md) — script-header + README conventions.
- [`docs/group_level.md`](docs/group_level.md) — group-level architecture notes.
- [`docs/cli_manual.md`](docs/cli_manual.md) — CLI command reference.
- [`docs/keyring.md`](docs/keyring.md) — the `murmurent keyring`: sync a centre's
  shared secrets across a principal's machines (per-machine `age` identities +
  multi-recipient boxes in `lab_info`, locked per role); deploy + test runbooks
  in [`docs/keyring_deploy.md`](docs/keyring_deploy.md).
- [`docs/project_intra.md`](docs/project_intra.md) and
  [`docs/project_inter.md`](docs/project_inter.md) — vignettes: creating
  intra- and inter-group projects (lead-signed certificates, private channel,
  shared-workspace gate).
- [`docs/slack_setup.md`](docs/slack_setup.md) — mayor's one-time Slack setup:
  workspace + bot token + scopes, `centre-slack-smoke` / `centre-slack-setup`,
  and how lab/core/mayor channels + broadcasts get created.
- [`docs/slack_routing.md`](docs/slack_routing.md) — where every Slack message
  goes and what decides it: repository notes (`murmurent project note`), project
  events, lab events, centre notices, broadcasts; creating, naming, archiving and
  auditing project channels (`murmurent project channels`); membership
  reconciliation and its safeguards.

## Related repos + the public hub

A murmurent deployment spans this repo plus a global onboarding hub, and
each group adds a governance repo of its own. Name them precisely, and
keep every deployment institution-agnostic: drive names off a centre's
`unique_name`, never a hardcoded university or GitHub owner.

`<owner>` below is whoever hosts the deployment. Only the first two rows
name a fixed location, because they are the repos everyone clones.

| Repo | Purpose |
|---|---|
| [`hallettmiket/murmurent`](https://github.com/hallettmiket/murmurent) | **this repo** (public) — agents, rules, hooks, MCP servers, CLI, dashboard. Clone this to install murmurent or bootstrap a centre. |
| [`hallettmiket/murmurent_public`](https://github.com/hallettmiket/murmurent_public) | global onboarding hub: institution directory + GitHub-issue join intake (no netnames / server paths). Novice-facing README kept trivial; maintainer/mayor setup lives in [`docs/hub_setup.md`](docs/hub_setup.md). |
| `<owner>/murmurent_lab_mgmt_<lab>` | per-group governance repo (private), one per lab/core — canonical name, see [`docs/lab_mgmt.md`](docs/lab_mgmt.md) |
| `<owner>/<project>` | a project's code repository, with its decision log and record of defects; data stays under the data root |

A centre with further repos of its own (a manuscript, a grant, internal
notes) records them in `rules/local/`, not here.

## Quick setup

```bash
bash scripts/setup.sh              # symlinks agents/ + rules/ + skills/ into ~/.claude/
murmurent install --hooks            # registers hooks + MCP servers
```

Full setup notes including remote-host wiring: [`docs/setup.md`](docs/setup.md).
