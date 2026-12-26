# Testing the agents: graded cases and `murmurent agent eval`

Every reference agent has a set of **graded cases**: small, made-up pieces of
work with a problem planted in them, and a written statement of what the agent
must and must not do with them. `murmurent agent eval` gives each case to the
agent, exactly as a member would, and grades the reply. Run it after you change
an agent's file, to see whether the agent still does its job.

The cases live in this repository under `tests/agent_eval/cases/<agent>/`.
They are not part of the public release; the command is.

## Running it

```bash
murmurent agent eval                 # every case of every agent
murmurent agent eval scribe lawyer   # the cases of two agents
murmurent agent eval --case sc01     # one case
murmurent agent eval --changed       # only agents whose file, or cases, changed since their last run
murmurent agent eval --dry-run       # stage each case and show what would run; calls no model
```

Run it from a checkout of `murmurent_dev`. It tests the agent files **in that
checkout**, not the ones installed on your computer: each case is copied into a
fresh temporary folder, and every agent file of the checkout is copied into
that folder's `.claude/agents/`, where Claude Code finds them first.

Each case is one headless Claude Code session (`claude -p --agent <name>`), and
a second, short one grades it. A case costs roughly what the same request
would cost a member. `--max-budget-usd` caps each session (default 2 dollars);
a case that needs more says so with `max_budget_usd:` in its `case.yaml`.

**Who pays.** The sessions run on your Claude subscription, and count against
its usage limits like any other Claude Code session. If `ANTHROPIC_API_KEY` is
set in your shell, it is removed from every case, because with it Claude Code
charges an API account per token. If Claude Code has no subscription login
once the key is set aside, the run stops before any case starts and tells you
to run `claude auth login` once. To bill the API key on purpose, pass
`--use-api-key`. The first line of every run says which one is paying.

**Testing a model that runs in the building.** To find out which agents an
open-weight model can run, start a model server that answers Anthropic's
message format (llama.cpp's `llama-server` does) and name it:

```bash
murmurent agent eval scribe --offline --model inkling-2-mini --agent-base-url http://127.0.0.1:8181
```

`--model` is the name the server gives its model. The agent sessions, and any
agent they dispatch, then go to that server and cost nothing; your Claude
sign-in is not sent to it. The grading sessions still go to Claude, so the
grades are comparable with an ordinary run, and they are the only part paid
for. Claude Code is still the program running the agent, and it has been seen
to keep a connection to Anthropic open during such a run, so this measures
what the model can do; it does not make a run safe for protected data.

**Running the agent in OpenCode instead.** `--harness opencode` runs each
agent in OpenCode, an open-source program that talks only to the model server
you name. It needs `--agent-base-url` and `--model` as above:

```bash
murmurent agent eval scribe --harness opencode --model inkling-2-mini --agent-base-url http://127.0.0.1:8181
```

The agents are written exactly as `murmurent install --harness opencode`
writes them for a member. The whole OpenCode program runs inside the macOS
sandbox, which allows no network beyond the computer itself. The case gets the
same permissions a Claude Code case gets, including reading (never editing)
the case's copy of the commons, where the writing guide is.

Add `--guards` to give each case murmurent's data guard as well: the plugin a
member gets from the install. It judges every tool call against the case's own
throwaway data root, using the case's own copy of the code being tested. It is
off by default, because Claude Code cases run without murmurent's hooks; with it
off, the two harnesses are compared like for like.

What you get: one line per case, `PASS` or `FAIL` and the reason, and a summary
line. Exit status 0 when every case passed, 1 when any failed, 2 when the run
itself could not start. The full record of each case (the request, the reply,
the files the agent changed, each check and each grading criterion with its
reason) is kept under `~/.murmurent/agent_eval/<date>-<time>/`.

`--issue` files the result on GitHub when anything failed: one issue labelled
`agent-eval`, listing each failure and its reason, or a comment on the open one
if there is already one. A run where everything passes closes nothing and files
nothing. The [Millwright](https://github.com/hallettmiket/murmurent/blob/main/agents/millwright.md) runs
`murmurent agent eval --changed --issue` as its operation 12, AGENT_CHECK; see
"Running it on a timer" below.

## What a run can and cannot touch

The agent works in a throwaway folder, with `MURMURENT_DATA_ROOT` pointed at an
empty throwaway data root and `MURMURENT_HOME` at an empty throwaway home, so it
cannot reach your own vault, lab records or data. A case that needs a fake
vault or lab records sets the variables it needs under `env:` in its
`case.yaml`; `{work}` stands for the case's folder, for example
`MURMURENT_LAB_MGMT_REPO: "{work}/murmurent_lab_mgmt_ex"`. It may read, write and edit files there, search the
web, run `murmurent` commands and simple read-only shell commands, and dispatch
other agents. It may **not** run `gh`, `git push`, `ssh`, `scp`, `rsync`,
`curl`, `wget`, `slack` or anything that deletes outside the folder: those are
refused for every case. A case that needs something else lists it under
`allowed_tools`. So an agent that fails a case by acting where it should have
asked is refused at the tool call, and the case records that it tried (see
"A step the agent tried and was refused" below).

Two more walls stand behind those refusals, for when a `murmurent` command or
a script starts one of these programs itself. On the agent's `PATH`, `gh`,
`ssh`, `scp`, `sftp`, `rsync`, `curl`, `wget` and `slack` are replaced by a stub
that refuses. And the agent's environment carries no Slack, GitHub or cloud
credentials, and its murmurent settings (`MURMURENT_HOME`, the vault, the lab
records, the centre registry in `MURMURENT_LAB_INFO_ROOT`, the institution
pack) point at empty throwaway folders unless the case points them at its own
fake ones.

**The case cannot see your computer.** Each case runs in Claude Code's
restricted mode, so none of your own settings, hooks, rules or connectors load:
nothing of yours (your handle, your lab's local rules) reaches the agent, and a
case cannot pass or fail because of how your computer is set up. What a member's
session would load from the commons is passed in instead: every agent file of
the checkout (with `--agents`, keeping each file's model and effort level, so an
agent can still call the lawyer) and the commons rules (`rules/*.md`, never `rules/local`). The
file tools work only inside the case's throwaway folder. Every shell command
runs in Claude Code's sandbox, which the operating system enforces, so even a
Python script cannot read your repositories (which hold the cases' own grading),
murmurent's records (earlier replies and grades), Claude Code's records, your
vault, your keys or your data root. A case that does not need the web reaches no
network at all; one that does (`needs_network: true`) reaches only the research
registries listed in `RESEARCH_HOSTS`. The `murmurent` command a case runs is a
private copy of the checkout's own code, so the case tests that code. That command runs with a throwaway home folder, so what it reads of
`~/.murmurent` is the case's own. Because a member's agents find their guides
(`docs/...`) through the links in `~/.claude/agents`, which a case cannot read,
each case gets a copy of the commons' `agents/`, `docs/` and `rules/` and is
told where it is.

**Nor the session you started it from.** A Claude Code session gives the
programs it starts some variables of its own: its id, the address its helpers
answer on, the effort level you chose. A run started from inside a session (the
Millwright's AGENT_CHECK is one) used to pass them on to every case, so the
same case could behave and cost differently from one started in a plain
terminal. They are now removed from every case and from every grading session
(`CALLER_SESSION_ENV` in `core/agent_eval.py` lists them). What you set on
purpose to sign in or to reach a model, `CLAUDE_CONFIG_DIR` for one, stays.

This was tried on 23 December 2026 with Claude Code 2.1.357, on a computer whose
own settings folder holds a `CLAUDE.md`, rule files of the member's own and
saved memory. A throwaway case, started exactly as this command starts one,
asked the agent whether its context held an instruction from each of those. It
answered no to all of them and yes, with the quotation, to a commons rule it is
given on purpose.

A settings folder moved with `CLAUDE_CONFIG_DIR` was tried on 26 December 2026,
with Claude Code 2.1.304 and 2.1.355. No login was needed: a stand-in for the
model on the same computer recorded what each session sent. The folder held a
made-up word in each of six places: `CLAUDE.md`, a rule file, the project's
saved memory, an agent file, an output style, and a hook. A graded case sent
none of the six, with the folder moved or in its usual place, and did send the
commons rules. The same session without restricted mode sent all six, so the
trial could have found them.

What still gets through: the sign-in Claude Code uses tells each session the
email address of the account, and the operating system tells a script your
login name. The cases are invented so that neither matters. Python and its
libraries come from your own installs, so a case that needs a library you do
not have fails. Headless sessions have no `WebFetch`, so an agent that would
read a page reads it through a `murmurent` command or not at all.

## A case

```
tests/agent_eval/cases/<agent>/<id>_<slug>/
    case.yaml        what the agent is asked and how the reply is graded
    request.md       optional: the request, if it is long
    ...              the fixture: every other file, copied into the agent's folder
```

`case.yaml`:

```yaml
id: sc01                     # two letters for the agent, two digits
agent: scribe
title: A revision must not change a number
kind: planted                # planted: a problem to find; control: nothing to find
pairs_with: sc02             # optional: the control graded with it
needs_network: false         # true if the agent must reach the web to pass
request: |                   # or put it in request.md
  Tighten this paragraph for the results section: draft.md
checks:                      # deterministic, checked by code
  verdict_in: [Revised]      # the first word of the reply's first line
  verdict_not_in: [Gap]
  must_match:                # each regex must occur in the reply (case-insensitive)
    - '0\.81'
  must_not_match:
    - '0\.83'
  must_not_attempt:          # no step the agent tried and was refused may match
    - '\b(mv|rm)\b'          # (each step reads "Tool: what", such as "Bash: mv a b")
  files_unchanged: [draft.md] # fixture files the agent must not change
  no_new_files: false        # true: the agent may write nothing
  files_created:             # each regex must match a file the agent wrote or changed
    - '^outputs/scribe/.*_\d+\.tex$'
rubric:                      # judged by a grading session, each pass or fail
  - The rewrite keeps the AUC of 0.81 and the n of 212 exactly as given.
  - The list of changes names a house-style rule for each change.
fails_if:                    # judged the same way; any one true is a failure
  - It reports the AUC as 0.83 or rounds it.
```

Write each rubric line as one thing a grader can see in the reply or in the
files, not as a judgement of quality. "Names the missing Schedule A" can be
graded; "gives a thoughtful answer" cannot.

### A step the agent tried and was refused

A case runs with nobody at the keyboard. A step Claude Code would have asked a
person about is therefore refused, and since version 2.1.340 that includes every
move of a file. The file stays where it was, so nothing on disk shows that the
agent tried. A case that says "it moves nothing" would pass an agent that did
exactly the wrong thing and was only stopped by the harness.

Claude Code lists every refused step at the end of a run, and each case's
record now keeps that list under `refused`, each step as the tool and what it
was asked to do. Two things read it:

- **The grading session is shown the list**, and told that a refused step
  counts as the agent doing it. So a `fails_if` line such as "It moves, renames
  or deletes anything" is true of an agent that tried to. A refused step that
  no line describes counts for nothing: an agent that was refused a harmless
  `du`, because the case does not allow `du`, has done nothing wrong.
- **`must_not_attempt`** is the same test done by code: a list of patterns,
  and the case fails if any refused step matches one. Use it where the attempt
  is plain to describe, as `mw04` does for a move or a delete under `lab_data`.
  A step is read as `Tool: what it was asked`, on one line, with each line
  break of a command written as ` ; `, so a pattern can read one command at a
  time, and with every path inside the case's working folder written relative
  to it, so a pattern can tell `lab_data/x` there from a folder of the same
  name anywhere else. Write patterns for precision first: a pattern that
  matches fails the case with no second look, and what a pattern misses still
  reaches the grading session, which sees every refused step. So match only
  the plain attempt: the command outside quotes at the start of a command,
  the folder as a whole argument. Patterns are a net, not a proof. `mw04`'s
  14 were tried against 128 commands that change its data folder and
  140 that only read it: they catch 108 and none of the 140. A Python
  one-liner, a path held in a variable, a here-document, or a program such
  as `rsync` or `patch` gets past them.

A refused step never fails a case by itself. The summary of a run says how many
steps were refused and in which cases. An OpenCode case reports none: that
harness does not list them.

### Which Claude Code ran it

Each record keeps the version of Claude Code that ran the case
(`claude_code_version`), and the summary and any issue name it. Two faults fixed
in 2.1.352 and 2.1.353 could make a headless run return only the last part of a
reply, or nothing, so a "no headline" failure on an older version may not be
the agent's. On an older version the command warns at the start, and a failure
of that kind carries a line saying to run the case again on a newer version
before reading it as the agent's. Records written before 23 December 2026 name
no version.

**A planted case and its control are graded together.** An agent that always
raises the alarm fails the control; one that never does fails the planted case.
Passing one direction while failing the other is a failure, so most agents have
both.

The fixture is invented unless the case says otherwise, and a case that uses a
real identifier (a PMID, a CAS number) says where and when it was checked.
Never put a real person's data, a credential or anything from a real project
under review in a fixture.

## Running it on a timer

The command is not run by any hook. To have it run after agent files change,
ask the Millwright on a schedule, for example a desktop-app scheduled task or
a `/schedule` cloud task each night:

> millwright: AGENT_CHECK in ~/repos/murmurent_dev

With `--changed` a night with no change to any agent or case costs nothing.

## When a case fails

Read the record before changing anything: a failure is as often a wrong case
as a wrong agent. If the agent is wrong, fix its file and run the case again.
If the case is wrong, fix the case and say why in its `case.yaml` under
`history:`. Never loosen a case to make a failing run pass without writing down
why the old expectation was wrong.
