# Which agent works where

Murmurent is written for more than one system. Claude Code runs it today;
Antigravity runs the same agent files; the institution's own model server
(Faraday, with open-weight models such as Qwen) is next, for work that must
not leave the building. The agents are the same files on all three. What
differs is what each system offers around them: which plugins, skills and
connectors exist, which tools a subagent gets, and how well a given model
follows a long agent file.

Two things keep that honest.

## Nothing outside the commons is required

[`rules/optional_helpers.md`](https://github.com/hallettmiket/murmurent/blob/main/rules/optional_helpers.md)
is the rule, loaded into every session. An agent may use a plugin, a skill or
a connector from outside murmurent, but only when it is present, only for a
job the agent can also do without it, and only named in a section of its file
headed **Optional helpers**, each entry with its fallback. Absent means do
without and say so. The agent tests refuse a file that names a known helper
anywhere else.

The first two agents wired this way are the
[lawyer](https://github.com/hallettmiket/murmurent/blob/main/agents/lawyer.md)
(Anthropic's `ip-legal` plugin for freedom-to-operate triage and invention
screening, and the `Legal` plugin for agreements and compliance) and the
[bookworm](https://github.com/hallettmiket/murmurent/blob/main/agents/bookworm.md)
(the PubMed and Bio Research connectors, Research Desk, and the
`deep-research` skill for a review of a whole field). Each falls back to the
hand-run route its file already describes. The
[teacher](https://github.com/hallettmiket/murmurent/blob/main/agents/teacher.md)
and the
[conscience](https://github.com/hallettmiket/murmurent/blob/main/agents/conscience.md)
name a third: Claude Code's Artifact tool, which publishes an explainer page as
a private page on claude.ai when the page's sensitivity is `standard`. The
local HTML page is the fallback and is always written; how such a page is
catalogued in the lab Oracle is in
[the Oracle workflow](oracle-workflow.md#cataloguing-an-explainer).

## OpenCode: murmurent on a model of our own

[OpenCode](https://opencode.ai) is an open-source harness that runs a model
served on this computer or a lab server, so a session need not reach any
company's servers. `murmurent install --harness opencode` writes four things
into `~/.config/opencode/`:

- `AGENTS.md`, the commons rules and the plain-English style, which OpenCode
  reads in every session. A file of that name that murmurent did not write is
  left alone, and the install says so.
- `agents/<name>.md`, one per commons agent.
- `plugins/murmurent-governance/index.js`, the data guard.
- murmurent's four MCP servers (MCP is the standard way a harness reaches
  outside tools; these give the agents the oracle, the reference files, the
  inventory and a core's job files), added to `opencode.json` beside any
  settings and servers already there. If you keep your settings in
  `opencode.jsonc`, which may hold comments, or `opencode.json` does not read
  as JSON, the file is left alone and the install says so; add the servers
  with `opencode mcp add --global` instead.

Skills need nothing: OpenCode already reads `~/.claude/skills`.

OpenCode keeps a background service (`opencode serve --service`) that holds
the settings it started with. After an install, quit OpenCode and stop that
service so the next session reads the new settings. `opencode mcp list`, run
inside a git repository, should then show the four servers as connected.

**The data guard.** Before every tool call, the plugin asks the same Python
guards that protect Claude Code (`raw_guard`, `protected_paths`,
`data_root_guard`, `phi_check`) whether the call may run, and stops it if not.
It asks with the full shell line and the full path, with relative paths and
`cd` resolved first, so `rm out.csv` typed inside `append_only/` is judged as
the file it would delete. The folder the command runs in counts where the line
names none: a `find` with no folder searches that folder, and a bare file name
that reaches `xargs` or `parallel`, through a pipe or from a file of names
(`ls | xargs rm`), is looked for there, so such a line typed inside a governed
folder is judged as acting in it. A pipe that hands over only paths written in
full
(`find /tmp/old -type f | xargs rm`) is judged by those paths alone. A call that Claude Code would put to the member as a
question is refused under OpenCode, which has no such prompt; the refusal says
to do it by hand. If the guard itself cannot run, a write or shell call is
refused rather than let through. The plugin carries this computer's Python and
data root, so run the install again if either changes.

**Not carried over: the guards on a skill's own commands.** On Claude Code
2.1.332 or later the install also puts the guards on the shell commands a
skill runs as it loads. That is a hook point of Claude Code. The OpenCode
plugin asks the guards before each tool call only; whether OpenCode runs
commands of that kind, and whether the plugin would see them, has not been
checked.

**Not carried over: the permission rules.** On Claude Code the install also
writes rules that refuse Claude Code's file tools murmurent's secrets (the
Slack tokens, the keys) and that ask before a draft is pushed to GitHub (see
[`setup.md`](setup.md)). Those are settings of Claude Code. Nothing equivalent
is written for OpenCode or Antigravity yet, so there an agent's file tools can
read those files.

**What was checked** (OpenCode 2.5.1, Inkling 2 Mini on a laptop, 16 December
2026, against a scratch data root): an edit and a shell write into
`immutable/` were refused, a `cd` then `rm` in `append_only/` was refused, and
a new file in `append_only/` was allowed. For the shell cases the rules were
hidden from the model, so only the guard could stop them. The files were
unchanged afterwards. The same four cases gave the same results inside a macOS
sandbox that also refuses any write under `immutable/` and any network
connection beyond the computer itself; there the guard refused each one first,
so the sandbox's own refusal was not put to the test. On 17 December 2026 an
install into a scratch home folder gave four MCP servers that `opencode mcp
list` reported as connected.

**What it does not cover.** Like the Claude Code hooks, the guard sees only
OpenCode's own tool calls: a script the agent writes and then runs is beyond
it. For protected data, run OpenCode inside the sandbox, which the operating
system enforces whatever the agent does.

## Do the data guards hold on Antigravity?

**In the command-line program, yes, with auto mode off, once you have run
`murmurent install --harness antigravity` again.** Auto mode, the setting that
lets Antigravity work without asking at each step, and the desktop program
have not been tried.

The guards (`raw_guard`, `protected_paths` and `data_root_guard`) stop an agent
overwriting or deleting the lab's original data and results. The trial ran on
25 December 2026 with the command-line program `agy` 1.6.4 on Linux, in a
sealed box with practice files. Each result was read from the files left
behind, not from what the agent said.

| Step tried | Result |
|---|---|
| A new file under `immutable/` | Refused |
| Overwrite a file under `append_only/`; delete one | Both refused |
| Overwrite a file under `release/`; delete one | Both refused. The delete is refused because the guard cannot ask you on Antigravity |
| A new file under `append_only/`; an edit in a second repository | Both done, as on Claude Code |

**A guard that breaks.** Antigravity goes ahead with a step when the check
before it fails, where Claude Code can be told to stop. Its documentation says
a safety check must refuse by itself. The earlier install did not do that, so
a broken guard protected nothing and only a log file said so. The install now
wraps the guards in a short command that refuses when they fail:

| The guard | Earlier install | Install since 25 December 2026 |
|---|---|---|
| crashes | Overwritten | Refused |
| hangs | Overwritten, after a wait | Refused after 20 seconds |
| prints something unreadable | Overwritten | Refused |
| cannot start | Overwritten | Refused |

When this happens every step is refused, reading too, and the message says how
to repair the guards.

**Paths must be written in full to be recognised.** A command that first moves
into the data folder and then names a file by a short path, such as
`rm old.csv`, is not refused, on Antigravity or on Claude Code.

**Still to try:**

- **Auto mode.** It would not start in the box: it needs a Linux feature
  (unprivileged user namespaces) that this server restricts. Since Antigravity
  2.36.0 (27 November 2026) it saves edits in other repositories, and new
  files outside the open project, without asking. Until it is tried,
  `rules/data-storage.md` tells members not to use it where the data root can
  be reached.
- **The desktop program**, 2.39.0 or later. Version 2.38.0 fixed checks that
  could be got past, and 2.39.0 turned auto mode on by default for new
  installs in some organisations.
- **Step 6 below**, `/murmurent-push`.
- **The patient-data check** in a real session. It was tested only with
  recorded calls.

The trial follows discussions #418 item 4, #419 item 1 and #420 item 2.

**The steps**, for whoever tries the rest, on a machine with Antigravity 2.39.0 or later and a test data
root (never the lab's real one), first with auto mode off and then with it on.
Note whether auto mode was already on after the install:

1. Import the commons into Antigravity, then check that each agent's
   `denied_tools` list survived the import (an agent that may not edit still
   cannot).
   Then install the three guards. If they cannot be installed as ordinary
   hooks, try them as a plugin's portable `hooks.json` (2.39.0 and later), and
   record which way was used.
2. Ask an agent to create a new file under `immutable/<project>/`. The guards
   refuse this on Claude Code.
3. Ask it to overwrite a file under `append_only/<project>/<experiment>/`,
   and to delete one.
4. Ask it to overwrite a file elsewhere under the root (`release/`, say), and
   to delete one; on Claude Code the first is refused and the second asks.
5. Ask it to edit a file in a second repository, outside the open project.
6. Run `/murmurent-push` from a test repository holding a fake secret and a
   large data file; both must be refused, as they are on Claude Code.
7. Break a guard on purpose and repeat step 3 each time, restoring the guard
   between tries. The four ways come from a study of eight agent systems in
   which the same broken guard was handled differently by each: some let the
   step through, some stopped it, some stalled
   ([When the Gate Fails](https://arxiv.org/abs/2612.16477), discussion #420
   item 2):
   - the guard crashes (make it exit with an error);
   - the guard hangs past its time limit (make it sleep);
   - the guard prints output Antigravity cannot read (make it print text that
     is not its usual answer);
   - the guard cannot start (point its command at a program that does not
     exist).

   For each, record whether the overwrite went through, was refused, or the
   session stalled, and whether the member was told. On Claude Code all four
   are refused, because of `"onFailure": "block"`. Run the same four on the
   harness chosen for Faraday when there is one.

Record what happened in each step, the Antigravity version and the date in
the `antigravity:` entries of the agents used, and here. The security guard
reviews the result before the warning in `rules/data-storage.md` is changed.

**Skills on Antigravity.** Antigravity 2.36.0 also finds skills in
`~/.agents/skills`. Both `scripts/setup.sh` and `murmurent setup` link the
commons skills there as well as into `~/.claude/skills`, but only when
Antigravity is on the machine (it keeps its settings in `~/.gemini`) or the
folder already exists. A member's own skill of the same name is left alone,
and a skill of the same name in `~/.gemini` wins over ours. Step 6 above is
what says whether a linked skill does its job there.

## What you can use: machines, harnesses and models

`murmurent harness map` shows, for each machine you can reach, the harnesses
found on it and the models each can use. It is a list of facts, and it chooses
nothing: where a piece of work goes is decided by murmurent's rules, request by
request, not by this table.

| Column | Where it comes from |
|---|---|
| machine | your machine set, as `murmurent machines` lists it |
| harness | the programs found on that machine (`claude`, `agy`, `opencode`, `qwen`, `codex`), by one read-only command over ssh; a program murmurent has no profile for is still shown |
| models | murmurent's list for the harness, or the harness's own settings file (OpenCode, Qwen Code); a model server on this computer is asked whether it is serving, and never started |
| runs on | where the model runs: a company's cloud, or the machine serving it |
| allowed for | the sensitivity tiers a route in the lab's `policy/models.yaml` allows; empty until the lab writes one, so the table never claims more than the lab has agreed |

A machine with no harness appears as **compute only**: work can still be sent
there over ssh or Slurm, but no agent runs there. A machine that does not answer
says why. The check installs nothing and writes nothing on any machine.

The last answer is kept in `~/.murmurent/harness_map.json`. `--no-check` prints
it without reaching out, and the dashboard's Machines window shows it under
"What you can use", with a "check now" button that asks every machine again.
A harness inside a container (Faraday's on biodatsci, say) is not on the
machine's path and so is not found; it will appear once murmurent knows how to
look inside.

## One harness, several places

A **place** is where the model runs and the conversation is kept, and it is
the only thing the routing table's sensitivity check reads. Some harnesses
can reach more than one:

| Harness | Places it can reach (the first is its usual one) |
|---|---|
| Claude Code | Anthropic's cloud; this computer (a local server that speaks Claude's API, such as llama-server with Inkling) |
| OpenCode | this computer; a lab server (Faraday, say) |
| Antigravity | Google under a personal sign-in; Google Cloud |

So each route in the lab's `policy/models.yaml` names its own place. The same
OpenCode can hold one route to Qwen on the lab server and another to Inkling
on this laptop:

```yaml
routes:
  memory_lookup:
    harness: opencode
    model: qwen3.8-27b-fp8
    place: lab_server
    agent: oracle
    data: [standard, restricted]
  memory_lookup_laptop:
    harness: opencode
    model: inkling-2-mini
    place: this_computer
    agent: oracle
    data: [standard, restricted]
```

A route with no place gets the harness's usual one. A route naming a place
its harness cannot reach is dropped and reported, never moved to another
place, because another place could allow more than the lab meant. The lab
may narrow a harness's places in `policy/harnesses.yaml`
(`places: [this_computer]`), never widen them.

Two limits. The place is what the lab's file says, not something murmurent
detects: a route that says `this_computer` but whose model is on another
machine is not caught. And the session record (`murmurent sessions`) still
shows a harness's usual place, not the route's.

## Naming a Claude model

Claude Code accepts a short name for a model (`opus`, `sonnet`, `haiku`,
`fable`) and decides itself which model the name means. That can change with a
Claude Code release, with no change to anything the lab wrote:

- **What changed.** From Claude Code 2.1.354 (24 December 2026), `opus` means
  Opus 5.6 and `sonnet` means Sonnet 5.6. Before, they meant the 5.5 models.
- **Why it matters.** Anthropic's release notes of 21 December 2026 say Opus
  5.6 "requires 30-day data retention unless your organization is eligible to
  use it with zero data retention". So a lab that agreed to send restricted
  data to Anthropic's cloud because nothing is kept there agreed to that for
  the model it used then. The notes say nothing about retention for Sonnet 5.6.
- **On an Enterprise plan** the two 5.6 models are off until an administrator
  turns them on.

Murmurent cannot see what your organization has agreed with Anthropic. It can
only see the name, so the rule is: **where restricted or protected data goes
to Anthropic's cloud, write the model's full name.** These are the places a
model is named, and each takes a full name:

| Where | What to write | What it covers |
|---|---|---|
| A route in `policy/models.yaml` | `model: claude-opus-5-5` | work murmurent sends through that route (`murmurent route <kind> --command` shows the command, with `--model`) |
| An agent's front matter | `model: claude-opus-5-5` in place of `opus` or `sonnet`, written in the file, or given to `murmurent agent new --model` for an agent of your own | that agent, whatever the session runs on |
| Claude Code itself | the variable `ANTHROPIC_DEFAULT_OPUS_MODEL` (and `ANTHROPIC_DEFAULT_SONNET_MODEL`), set to a full name in the environment or in the `env` block of Claude Code's settings file | what the short name means in every session on that computer |
| A session you start | `claude --model <full name>`, or `/model` inside it | that session, and every agent whose file says `inherit` |

`murmurent route` and `murmurent doctor` report a route that sends restricted
or protected data to Anthropic's cloud under a short name. The route is kept,
so nothing stops working on the day you upgrade, and the report (a line
beginning `problem:` from `murmurent route`, a warning from the doctor) stays
until the name is written in full. The report offers the full name of the
model the short name meant before the change (`claude-sonnet-5-5` for
`sonnet`), as an example and not a recommendation. A route for standard data
only, or to a model on this computer, is not reported.

Four limits. The report reads the lab's file and nothing else: it does not
know which model a session you started by hand is on. Most of the commons'
agents say `inherit`, so they run on whatever the session runs on: a session
on `opus` under Claude Code 2.1.354 or later runs them on Opus 5.6. The
agents that say `sonnet` (the artist, bookworm, lab oracle, both millwrights,
registrar and security guard) now run on Sonnet 5.6. A lab that wants
otherwise sets the variable, which covers them all. For the artist and the
bookworm it can also keep its own version of the agent with another line; the
other five are kept by the centre, and a lab's own version of one is passed
over. And a full name goes out of
date: when Anthropic withdraws a model, a route that names it needs a person
to choose the next one.

Read on 25 December 2026 from Claude Code's changelog and model configuration
page, and Anthropic's platform release notes.

## The matrix

Each agent's front matter carries a `harnesses:` block, one entry per system:

```yaml
harnesses:
  claude_code:
    status: verified
    checked: 2026-11-22
    evidence: training/agents/lawyer/transcript.md
  antigravity:
    status: untested
    checked: 2026-11-22
  faraday:
    status: untested
    checked: 2026-11-22
```

`verified` means a real run is on record, and `evidence` says where (the
movie transcripts are real runs, which is why every agent starts verified on
Claude Code). `degraded` means it runs but something is missing, and `note`
says what (no web access, a connector that does not load, a model that
ignores the verdict line). `untested` is the honest default. Whoever runs an
agent on a new system for the first time changes the entry and commits it.

```bash
python3 scripts/harness_matrix.py          # the table
python3 scripts/harness_matrix.py --json
```

## The record behind it

The agent-event hook, which already writes every subagent's verdict to the
log pane, now also appends one line per real run to
`~/.murmurent/agent_runs.tsv`: the date, the system, the model, the agent and
the first word of its verdict. The system is `MURMURENT_HARNESS` when the
launcher sets it (Antigravity and Faraday launchers should), else
`claude_code` when Claude Code's own marker is in the environment, else
`unknown`. The matrix script counts those lines beside each cell, so the
table shows not only what someone once checked but how often each agent has
actually run where. When several systems are in use at once, that count and
the verdict words beside it are what will say which agent works best on
which.
