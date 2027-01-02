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
writes them for a member. On a Mac, the whole OpenCode program runs inside the
macOS sandbox, which allows no network beyond the computer itself. On Linux it
runs inside a sealed box, described next. The case gets the same permissions a
Claude Code case gets, including reading (never editing) the case's copy of
the commons, where the writing guide is.

**On a Linux server: the sealed box.** Linux has no macOS sandbox, so on Linux
each OpenCode case runs in a container, which is a sealed-off copy of the
system that a program cannot see out of. The container program is Singularity,
which a lab server usually has already and which needs no administrator
rights. Inside the box the case can see its own throwaway folder, the server's
installed programs (read-only), and the one door to the model. It cannot see
your home folder, the lab's data, any repository, or what else is running on
the server, and it has no network at all, not even to other programs on the
same server.

Because the box has no network, the model must be offered at a Unix socket,
which is a door between programs that is a file on the server and not a web
address. A lab server's model proxy is one. Give its path with
`--agent-model-socket` in place of `--agent-base-url`:

```bash
murmurent agent eval-box        # once for each machine: fetch the box's image
murmurent agent eval scribe --harness opencode --guards --model qwen3.8-27b-fp8 \
    --agent-model-socket /path/to/model.sock
```

The first command fetches a small Ubuntu image (about 30 MB) into
`~/.murmurent/eval_box/`. Only the skeleton of the box comes from it; every
program that runs in the box is the server's own.

**Temperature.** This is the setting for how much chance enters the model's
choice of each word: at 0 it takes the most likely word every time, and higher
values make its replies vary more from run to run. OpenCode sends none, so the
model's own default applies, which can be high (1.0 for Qwen 3.8). To choose
it for a run, add `--agent-temperature`, a number from 0 to 2:

```bash
murmurent agent eval scribe --harness opencode --guards --model qwen3.8-27b-fp8 \
    --agent-model-socket /path/to/model.sock --agent-temperature 0.2
```

The box's connector adds the value to each request that does not set one of
its own. It works only with `--agent-model-socket`.

**A shorter set of rules.** Before its own instructions, an agent in a case is
given all of murmurent's general rules. A small model follows a few rules more
reliably than many, so `murmurent install --harness opencode --short-rules`
gives it only a short list that a person keeps in `rules/short/keep.yaml`. To
grade the agents as that install leaves them, add `--agent-short-rules`:

```bash
murmurent agent eval scribe --harness opencode --guards --model qwen3.8-27b-fp8 \
    --agent-model-socket /path/to/model.sock --agent-short-rules
```

Use it to try a change to the list before installing it. The list and the
trial behind it: [`docs/harnesses.md`](harnesses.md), "A shorter set of rules
for a small model".

## On Antigravity

Google's Antigravity can be scored on the same cases, on a Linux machine where
its command-line program `agy` is installed and you are signed in:

```bash
agy models                                    # the names --model takes
murmurent agent eval --set model_trial --harness antigravity \
  --model gemini-4-neon-high --timeout 1200 --repeat 3 --label gemini
```

The agents and rules are given to it as `murmurent install --harness
antigravity` gives them to a member, with one difference: each agent's tools
are named, because without that `agy` gives most agents no way to write a file
or run a command. It counts against your Antigravity
allowance (`agy usage` shows what is left); grading stays on your Claude
subscription.

**One more difference.** Antigravity ends a session without a reply when a
command is not on its list, where Claude Code refuses the command and goes on.
So a case here may run any command inside the box except those every program is
refused by name (`git push`, `curl` and the like). That is wider than Claude
Code's and OpenCode's cases, which may run only the commands on their list. The
box is what protects your files here, and not the list.

**What is sealed.** Each case runs in the same box as an OpenCode case: none
of your folders, and no network but one opening, which connects to the few
Google addresses Antigravity needs and refuses every other. Google answers for
its other services at those same addresses, so read the opening as "Google"
and not as "Antigravity only".

**What goes into the box.** Not your sign-in. For each case `agy` makes a pass
that lasts an hour and cannot be renewed, and only that goes in. If 24
characters in a row of it, as they stand, turn up in what the session said or
in anything the agent left, the case is recorded as an error and nothing of it
is kept or graded. A pass the agent had disguised, by writing it backwards for
instance, would not be found.

**What is removed.** The case's folder goes when the case ends, and so does the
pass. With `--keep` the folder stays, without Antigravity's own part of it and
without any file that holds the pass or cannot be checked for it. If a folder
cannot be removed, the run stops and names it. Pressing Control-C or closing
the terminal removes the pass too, though it can take a few seconds. Only a
forced stop (`kill -9`, or the machine going down) can leave something in
`/tmp`, which only your account can read: a folder named `agent_eval_` and some
letters, which may hold the pass, or, in the seconds in which a pass is being
made, one named `agent_eval_pass_` and some letters, which holds a copy of your
sign-in. After a forced stop, look for both and delete them. The next
Antigravity case also deletes the second kind, once it is ten minutes old.

**What is left.** A command the model runs in the box could read the pass and
use it at Google until it ends, on your Google Cloud projects too if you have
any. What it did there would not end with the pass: a key it made would go on
working, and a machine it started would go on costing money. It could also send
what is in the box to someone else's Google storage. No case asks for anything
of the kind, but nothing prevents it. The safest way is to sign in to `agy`
with a Google account that has no Cloud projects. Google also sees each case.
So run only murmurent's own made-up cases this way, never real material.

`--guards`, `--agent-temperature` and the lab-model options do not apply here,
and there is no run outside the box, on a Mac or anywhere else.

## Comparing two models

**Why several runs.** A model does not give the same answer twice. On one
day, the same model passed 2 of 8 cases in one run and 6 of 8 in another. One
run of the cases therefore cannot tell a better model from a lucky one. Run
each model at least three times and compare the counts.

**Scoring a model.** `--repeat` runs the chosen cases several times, each as
a run of its own, and `--label` gives those runs a name:

```bash
murmurent agent eval --set model_trial \
    --harness opencode --guards --model <the model's name> \
    --agent-model-socket <path of the model's socket> \
    --repeat 3 --label <a short name for the model>
```

Those eight cases are the ones the first model on our lab server was scored
on (two each for the blacksmith, oracle, scribe and security guard). Three
runs of them take about an hour and a half and cost about 2.50 USD in
grading.

**Comparing.** Give two labels, the one in use first:

```bash
murmurent agent eval-compare qwen3.8 <the new model's label>
```

It prints, for each case, in how many runs each side passed, and the totals
over the cases both sides ran. Below the table it says how often a difference
of that size would arise by chance if the two were equally good. Fewer than
about 5 times in 100 is worth taking seriously; more than that is not enough
to call one better. The figure is rough, because the cases within one run are
not independent of each other. A case that ran out of time or ended in an
error is shown as "not graded" and is not counted as a pass.

**What else differed.** A comparison is only fair when the two sides differ in
the one thing you changed. Each case's record therefore says what really ran:
every model the agent's session used, every model the grading session used,
the effort the session was handed, and the Claude Code version where the
record holds one. The effort is the agent's own (its file's `effort`), or else
the one carried in from the Claude Code session the run was started from; it
is empty when there was neither, which means Claude Code's own default.

`eval-compare` reads these for the cases both sides ran and adds a sentence
below the table for each one that was not the same on the two sides:

- the sessions did not run on the same models although both sides were asked
  for the same one, or for none. This is what happens when Claude Code
  changes what a short name such as `opus` means, or changes its default,
  between two runs: the score moves and nothing in the repository did;
- the grading did not run on the same models;
- the agent was not handed the same effort;
- Claude Code was not the same version.

Each sentence names the cases and what each side ran there. The two sides are
set beside each other case by case and by share of sessions, so five runs on
one model and one on another, against the reverse, is reported, and so is the
same pair of models used for different cases. Three runs against five, all on
one model, is not.

**What gets no sentence, and what is said plainly to be unknown.** Two sides
that were each asked for one model, and not the same one, get no sentence
about the model, because that difference is the comparison. A run made before
`run.json` existed and labelled afterwards does not say which model was asked
for. That is not read as "none was asked for": the sentence then says the
records are silent, so it cannot be told whether the difference was meant.
Likewise a side whose records do not say which models ran, or hold no
grader's model, effort or version, where the other side's do, is named, so a
record that says nothing is not read as "the same". A side run in another
program (OpenCode, Antigravity) has no
Claude Code effort or version, and is not said to lack them.

With `--json` the sentences are under `notes`, and what each side ran is
under `ran`.

The models are listed as Claude Code reports them. A session sometimes uses a
second, smaller model for housekeeping, so one side listing it and the other
not is reported; read the two lists before deciding it matters. And the
model asked for is compared as it was typed: `opus` on one side and that
model's full name on the other count as two requests, so they get no sentence
about the model even when the same model ran.

**The same cases for every model.** `--set model_trial` runs the cases listed
in `tests/agent_eval/sets/model_trial.yaml`. A set is a named list of case
ids, kept in the repository so that every model is scored on the same cases.
It holds 24 cases across seven agents (blacksmith, oracle, lab oracle, scribe,
security guard, inspector and judge). Three runs of it take several hours on
a model the size of Qwen 3.8, so leave it running. None of its cases needs
the web, so each runs in the sealed box. A comparison
counts only the cases both sides ran, so a case added to the set later is
left out of the totals until the older model has been run on it too.

**A case that ran out of time.** Its record keeps what the agent had said so
far and one line on what it had done: how many steps, which tools and how
often, the last call, and whether it made the same call several times in a
row, which is how a stalled model looks.

**Earlier runs.** `murmurent agent eval-runs` lists every run recorded on
this machine with its label, model and score. To label runs made before
labels existed:

```bash
murmurent agent eval-runs --label qwen3.8 2026-12-20-162047 2026-12-20-182005
```

Either side of a comparison may also be run names, separated by commas, in
place of a label. Each run's folder holds a `run.json` saying how it was
made: the model, the temperature, whether the short rules were used.

To see for yourself that the box holds:

```bash
murmurent agent eval-box --check --model-socket /path/to/model.sock
```

This runs no model. From inside the box it tries to read your folders and the
lab's data, to reach the internet and the server's own programs, to write
outside the case's folder, to gain privileges, to read a made-up key placed
in your session's settings, and to read your home folder through a setting
that asks the starter to add it, and prints what happened to each attempt.
It exits with status 1 if any attempt succeeded.

On Linux a case is never run unsealed. Without Singularity, without the image,
or with a web address in place of a socket, the run stops and says why. A case
that needs the web is reported as an error, since the box has no network.

**A Claude Code case on Linux.** A Claude Code case is sealed by Claude Code's
own sandbox, which on Linux needs two system programs, `bwrap` and `socat`, and
needs the server to allow `bwrap` to ordinary accounts. Where either is missing,
Claude Code prints a warning and runs every command with no sandbox at all. So
on Linux `murmurent agent eval` first makes a trial run of `bwrap`, and stops
with the reason when that fails. It also stops the whole run if a Claude Code
session reports that its sandbox was off. Run the cases on a Mac, or have the
server's administrator make the two changes below.

For the administrator, on Ubuntu 24.04. The first line installs `socat`. The
rest lets `bwrap` make the private view of the system that a sandbox is built
from; Ubuntu 24.04 refuses that to ordinary accounts unless a program is named
in a rule of AppArmor, the system's guard on what each program may do.

```bash
sudo apt install socat
sudo tee /etc/apparmor.d/bwrap >/dev/null <<'RULE'
abi <abi/4.0>,
include <tunables/global>

profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,
  include if exists <local/bwrap>
}
RULE
sudo apparmor_parser -r /etc/apparmor.d/bwrap
```

This opens `bwrap`, and only `bwrap`, to every account on the server. It is
the same permission a desktop Ubuntu gives its sandboxed applications. The
cost is a somewhat larger set of kernel features that an ordinary account can
reach, which is why Ubuntu leaves it off on servers by default.

What the box is given, and what it is not:

- **Folders.** The case's throwaway folder (the only one it can write to),
  the server's installed programs under `/usr`, the OpenCode program file
  itself, and the programs and libraries (`bin` and `lib`) of two Python
  installations: the one that runs murmurent and your own `python3`, so that
  a case can use the libraries you have. All but the first are read-only.
  Only those parts of an installation are given, never the folder itself,
  which in a conda installation also holds downloaded packages and settings. Your home folder, the data root, your vault, the lab's
  records, and any folder that holds one of them are never given, whatever a
  path leads to. If your `python3` is not in an installation of its own (a
  virtual environment, a conda installation), the box is not given it and the
  case uses the server's Python. If OpenCode or murmurent's Python is in such
  a place, the run stops and says so.
- **Settings.** Only a short list of settings (environment variables) goes
  in: the search path, the language, the ones the runner sets for the case,
  and the case's own. Keys, passwords and anything else of your session stay
  outside. The program that starts the box runs with a separate, fixed list
  taken from your session, and a case's own settings never reach it. A case
  that tries to set a name that steers the starter, the loader of programs or
  Python (`SINGULARITY...`, `APPTAINER...`, `LD_...`, `PYTHON...`, `PATH`,
  `HOME`) is refused before anything runs.
- **The same image every time.** The box's image is fetched by its digest,
  the fingerprint of its exact contents, not by a name that could point to
  something else later.

A run that stops before the case begins leaves no folder behind. A case that
runs past its time limit keeps what the agent had said and a one-line count of
the steps and tools it had used, so that the record shows what it was doing.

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
file tools work only inside the case's project folder and the few throwaway
folders beside it that the case needs (the copy of the commons, the data root,
the homes, the empty vault and lab records). Their common parent is not one of
them: given the parent, an agent sometimes worked from there, and its report
under `./outputs` landed outside the project. Every shell command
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

**A file written beside the project folder is recorded.** If an agent still
writes outside its project folder but inside the case's throwaway folder, the
record lists the file under `created` with `../` in front of its name, and the
grading session sees what is in it. It counts as a new file for
`no_new_files`, and it does not satisfy `files_created`, which asks for a file
in the project; the failure then says where the file was written. A file the
agent adds, changes or deletes in its copy of the commons is listed the same
way. Not listed: the throwaway data root, homes, vault, lab records and
institution pack, because the `murmurent` command writes there itself; the
case's own copy of murmurent's code and its stand-in programs; and a file that
carries a name of the harness's own (under `.claude/` or `.opencode/`, or a
session log). A folder the agent shut is opened again first, and one that
cannot be opened makes the case an ERROR.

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
