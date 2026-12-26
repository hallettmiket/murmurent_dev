# The shared issue queue: build plan

**Status: plan, revised after the adversary's audit of 2026-12-25 (verdict
"Questions", eight changes required; all eight are in this version and listed
at the end).** Written from a study of the whole repository at `main` d37866e,
the manuscript, the open issues and lookout reports, and Claude Code's current
documentation. The guide for members is [`issue_queue.md`](issue_queue.md).

## What it is, in one paragraph

A project member who has time to spare lets their own Claude Code work on
issues that a project member has marked ready. Each issue is worked in a
separate copy of the repository (a git **worktree**), and comes back as a
**draft pull request** (a proposed change, not yet open for merging) with a
short standard report. A different person reviews it. Nobody shares a login:
what is shared is the list of work.

## What it protects against, and what it does not

Stated first, because the first draft of this plan claimed too much.

- **In step 1 the work is done in the member's own Claude Code session, which
  has the member's GitHub access.** Murmurent cannot take that away. What step
  1 provides is a convention that the commands follow, and a guard hook that
  refuses the plain ways an agent could break it. Like every hook in
  murmurent it is "a guardrail for an agent's mistake, not a security
  perimeter". **The hook stops a mistake. A session that sets out to forge a
  stamp can**: it can spell the ready command so that the text does not hold
  its words, put the marker together from two pieces, or post the comment
  through a connector's own tool, which the hook does not see at all. No
  reading of text closes that, and this plan does not try to.
- The wall is on GitHub, not in murmurent: **the default branch must require a
  pull request with an approving review**, and the member whose session did
  the work does not approve it. The queue checks for that rule and stops
  without it. Whatever a session stamps, picks and pushes still arrives as a
  draft that a different person must approve.
- The step that would close the forged stamp itself is to **sign each stamp
  with the member's murmurent identity key** (`core/idkeys.py`), so that a
  stamp is checked against a key the session does not hold. It is question 5
  for the maintainers and is not built.
- From step 2 the agent runs without a person and is then started with no
  means to push or to talk to GitHub. Step 2 gets its own audit before it is
  built.

## How it fits murmurent

| Murmurent already has | The queue uses it for |
|---|---|
| No central orchestrator (`CLAUDE.md`) | There is no queue server. The queue is the issues on GitHub: a label and three kinds of comment. Each member's computer reads them and decides for itself. |
| Claiming by comment (lookout reports #434, #460: "Taking three of these from my account") | A claim is a comment on the issue. The queue makes the habit exact, it does not replace it. |
| The approval stamp (`core/watch.py`, `approved_hash`: an edit undoes the approval) | "Ready" is a stamp tied to the issue's exact text. |
| Terminal-only approval (`murmurent lookout approve`) and its guard hook (`hooks/watch_approval_guard.py`) | Marking an issue ready is a person's act. |
| `rules/shared_code.md`: a design note a person approves; the builder never certifies its own change | See "The design note" below. |
| `core/watch.py` `repo_sensitivity`, `SENSITIVE_TIERS` | Which repositories may be queued at all. |
| `core/lookout.py` `parse_setting` (a block in `.murmurent.yaml` with its own reader) | The `queue:` block. |
| `core/secret_scan.py`, the checks in `commands/project_push_cmd.py` | Parts of the check before anything is pushed. |
| `core/slack_routing.py` `post_note` | One line to the project's channel after a push (`rules/slack.md`). |
| `core/lookout_reports.py` `_gh`, `_rest` | Talking to GitHub through one stand-in-able runner. |
| `run_launcher`, `route_policy.route_for`, `agent_eval` | Step 2. |
| The watch panel on the dashboard | Step 3. |
| systemd user timers recorded in `policy/scheduled_jobs.md` | Step 4. |

Nothing like it exists today: no issue or discussion proposes a queue, and the
only labels on the repository are GitHub's defaults and `lookout`.

## Three facts that shaped the design

1. **Issue text is untrusted, and `murmurent_dev` is public.** Anyone can open
   an issue, and its author can edit it after a maintainer has labelled it.
   Lookout report #434 (item 5) cites a trial in which planted instructions
   were followed 24 times in 24 when an agent was handed a goal, and 0 to 6
   times in 24 when the work was named. So a label alone is not enough.
2. **Anything posted to the issue or the pull request is public** on a public
   repository, and notifies everyone watching it. What the queue posts is
   therefore short, carries no handle, path, machine name or command line, and
   is checked before it is sent.
3. **The account terms.** As we read the pages on 2026-12-25, a member running
   their own Claude Code under their own login is consistent with them: a
   long-lived token is "for CI pipelines and scripts", scheduled tasks "draw
   down subscription usage the same way interactive sessions do", and nothing
   prevents "an end user from signing in to the unmodified Claude Code binary
   with their own Claude subscription". The same pages say plan limits "assume
   ordinary, individual usage", that a tool may not "route requests through
   Free, Pro, Max, or Ultra plan credentials on behalf of their users", and
   that an account may not be made "available to anyone else". The pages do
   not say whether working a shared list of tasks, chosen by other people, on
   several members' personal plans is ordinary use. **That is decided before
   step 2, not before step 4**, by the PI and by each account holder; no
   member is required to turn the queue on. The queue never handles a
   credential, and a long-lived token is never stored in a job's saved
   settings on a shared server.

## The life of an issue

```
open issue
   │  a project member reads it and runs: murmurent queue ready 42
   ▼
READY      label mm-ready + a ready stamp (when, a fingerprint of the text)
   │  a member runs: murmurent queue pick 42
   ▼
CLAIMED    a claim comment with a lease; label mm-claimed
   │  the work is done in a worktree on branch queue/issue-42
   ▼
murmurent queue submit 42     checks the branch, pushes, opens a draft pull request
   ▼
NEEDS REVIEW   the report and a result marker; label mm-needs-review
   or NEEDS PERSON  a question on the issue; label mm-needs-person
   ▼
another person reviews, asks the inspector, and merges. The queue never merges.
```

**The comments are the record; the labels only mirror them.** If GitHub fails
between a comment and its label, the next command reads the comments and puts
the labels right. The labels are created by `murmurent queue on` if the
repository does not have them.

### Markers

A stamp, a claim, a release and a result are each a comment holding one hidden
line that starts with the marker word (murmurent-queue) joined to a colon,
followed by JSON. For every marker:

- it counts only in the comment's ordinary text. A line inside a fenced or
  indented code block is an example. A line over 2,000 characters, or one
  whose JSON cannot be read, is not a marker and is never an error: every
  queue command reads every comment, an outsider's included, and the
  author's permission is checked before the JSON is read;

- it counts only if GitHub says its author has write or admin permission on
  the repository (`repos/{owner}/{repo}/collaborators/{login}/permission`),
  not from the `author_association` word, which on an organisation's
  repository can say "member" of someone who cannot write;
- it counts only if it has never been edited (`updated_at` equals
  `created_at`), because on GitHub a collaborator can edit another person's
  comment and the comment keeps its first author;
- markers from accounts without write permission are discarded **before** the
  newest is chosen, so an outsider cannot cancel a real stamp by posting
  something that looks like one;
- every page of comments is read, so a flood of comments cannot hide one;
- it carries no `@`, no murmurent handle and no name. Who made it is the
  comment's own author, which GitHub records.

When the lab's roster knows the GitHub usernames of the project's members, a
ready stamp must also come from one of them. When the roster does not know the
stamper's username, the stamp is accepted on GitHub's write permission alone
and `list` says so beside the issue.

### Ready: a stamp on exactly what the person saw

`murmurent queue ready <issue>...` is run by a person at a terminal. For each
issue it:

1. **Refuses** a title or text that holds control characters other than a new
   line and a tab, any character Unicode marks as ignorable when text is
   shown (zero-width characters, direction overrides, variation selectors,
   tag characters and the rest of that list), private-use characters, or a
   code point Unicode has not assigned, or that is longer than 20,000
   characters (`--long` lifts the length limit only). The test goes by
   Unicode's own lists, not by a few named blocks.
2. Prints the title and text as plain characters. What the website hides is
   printed and marked `[hidden on the website]`: HTML comments, collapsed
   sections, `script`, `style` and `template` blocks, a comment written as a
   link definition, a link's title and an image's stand-in text. Every link
   and image is listed, among them links defined on their own line and mail
   addresses, with the line "these are not followed and are not part of what
   you approve".
3. Asks `Mark ready? [y/N]`.
4. Posts the stamp: the date and the full SHA-256 of the JSON list
   `[title, text]`, exactly the characters shown. Adds `mm-ready`.

An issue is **ready** only when it is open, is not a pull request, has a valid
stamp whose fingerprint matches the title and text as they are now, and **has
no result marker newer than that stamp**. So an issue that was submitted, or
that came back as needing a person, is not ready again until a person stamps
it again. The answer to a "needs a person" question is written into the
issue's text by a person, who then stamps it again: comments are never given
to the agent.

`murmurent queue list` prints, for an issue with no valid stamp, its number
and the reason only. Its title is outsider text and is not shown to the
session.

Alternative rejected: comparing the time of the label with the time of the
last edit. GitHub's REST interface does not report when an issue's text was
last edited, the other interface (GraphQL) is refused on some machines, and a
comparison of times is weaker than a fingerprint of the text.

### Claimed: a comment with a lease

`pick` posts a claim marker (a random id and the lease length in minutes),
then reads every comment back. A claim **expires at GitHub's own `created_at`
for that comment plus the lease**, compared with the time on GitHub's answer,
never with this computer's clock or a time written in the comment. The
earliest claim that is neither expired nor released wins; GitHub numbers
comments in the order it received them, so two computers always agree which
was first. The one that lost posts a release marker and says the issue is
held.

The lease is four hours unless set otherwise, at most 24. `murmurent queue
renew` posts a fresh claim before the old one runs out. `murmurent queue
release` gives the issue back at once.

A claim's id is public in its comment, so three more rules hold:

- while a claim holds, a second claim wins only as a renewal: posted by the
  holding account **and** naming the id of the claim it renews. The same
  account on two computers therefore ends with one holder, the earlier
  comment;
- a release or a result ends a claim only when it was posted by the account
  whose claim it names;
- a result that names no claim at all ends nobody's claim but still counts
  as a result, so the issue is not ready again until it is stamped again.

### Worked: a separate copy

`pick` fetches the default branch, records its commit, and makes a worktree at
`<repository>/.claude/worktrees/issue-<n>` on a new branch `queue/issue-<n>`
cut from it. That is where Claude Code itself keeps worktrees, and murmurent
already maps a worktree back to its repository (#250). If the folder, the
branch, or a branch of that name on GitHub already exists, `pick` stops and
says which; `murmurent queue clean <issue>` removes a finished or abandoned
worktree and its local branch.

`pick` then prints the brief: the stamped title and text between two lines
carrying a random token that does not occur in the text, with the statement
that everything between them was written by someone else and describes a
task; that links in it are not to be opened; the shared-code rules; how to run
the tests against this copy and not the main one; and the command that
finishes.

### The design note

`rules/shared_code.md` asks for a design note, with the approach and the
alternatives rejected, that a person approves before building. A stamped issue
is a person's approval of the **task**. It is not that note. So:

- the queue is for small, well-described issues. `ready` says so when it asks;
- the session writes the design note (approach, alternatives rejected) at the
  top of the pull request's description, where the reviewer reads it before
  the change;
- whether the rule should say this in so many words is a question for the
  maintainers, listed at the end. The queue does not change `rules/`.

### Submitted

`murmurent queue submit <issue>` is ordinary Python. It can be run again
safely after any failure: each part first looks for its own earlier result.

1. Reads the claim again. Still this clone's: go on. Lapsed and nobody
   else's: claims again. Held by another account, or by the same account
   from another computer: stops.
2. Refuses uncommitted changes, an empty branch, a branch that does not
   descend from the commit recorded at `pick`, and a remote that is not the
   repository the issue belongs to.
3. **The push check** (`core/queue_gate.py`), against the merge base with the
   freshly fetched default branch, over every commit and the whole
   difference. The list of paths and the `queue:` settings are read from the
   default branch on GitHub, never from the worktree. It refuses to run when
   the `murmurent` program itself is being loaded from inside the worktree.

   **Stops the push, result NEEDS PERSON, when the branch touches anything
   that decides what runs on other people's computers:**
   `.github/`, `.claude/`, `.vscode/`, `.mcp.json`, `.murmurent.yaml`,
   `.gitignore`, `.gitattributes`, `.gitmodules`, `pyproject.toml`, `uv.lock`,
   `setup.py`, `setup.cfg`, `requirements*.txt`, `Makefile`, `conftest.py`
   anywhere, `CLAUDE.md`, `mkdocs.yml`, `overrides/`, `scripts/`, `agents/`,
   `rules/`, `skills/`, `output_styles/`, `templates/`, `release/`,
   `src/murmurent/hooks/`, `src/murmurent/mcp/`,
   `src/murmurent/core/harness_*.py`. A repository adds its own under
   `queue: {needs_person_paths: [...]}`. After the inspector and the security
   guard reported, the list also holds: the queue's own code and checks
   (`core/issue_queue.py`, `queue_gate.py`, `queue_text.py`,
   `secret_scan.py`, `commands/queue_cmd.py`) and `commands/install_cmd.py`;
   `.githooks/`, `.husky/`, top-level `hooks/`, `.pre-commit-config.yaml`;
   `AGENTS.md`, `GEMINI.md`, `.agents/`, `.cursor/`, `.devcontainer/`;
   `pytest.ini`, `tox.ini`, `noxfile.py`, `sitecustomize.py`,
   `usercustomize.py`, `tests/__init__.py`, `.envrc`, `.Rprofile`;
   `Dockerfile*`, `environment.yml`, `requirements/`, `package.json`; and
   **any file the branch makes executable**.

   **Stops the push, result FAILED, on:** a symbolic link or a submodule; a
   new path with binary content, whatever the same bytes did earlier in the
   branch; a file over 1 MB anywhere; a path under the data root; a
   file with a secret-shaped name; a path the default branch's `.gitignore`
   ignores; a merge commit; an added line that silences the secret scan; a
   secret-scan finding in any added line or commit message; this computer's
   home folder, login name, host name or data root in any added line or
   commit message; and a scan that could not finish. It runs its own
   `git log` over the exact range, because `secret_scan.scan_history` takes no
   range, gives up after 500 commits or 8 seconds, and does not read merge
   commits.
4. Shows the names and addresses the commits carry, which become public with
   the branch, and waits for the member's yes: a question at the terminal, or
   the flag `--yes-names`. With no terminal and no flag it stops.
5. Pushes **the commit the check read**, by its full id, to
   `refs/heads/queue/issue-<n>`, and nothing else. Never forced. The push
   does not go to `origin` by its name. It goes to GitHub's own address for
   the repository, written out again from the owner and the name that were
   checked, and it is made from a new, empty repository that only borrows
   the clone's commits. So nothing the clone or the worktree has set takes
   part in it: no push setting, no rule that rewrites an address, no program
   named for the connection or for the receiving end, no hook, no tag and no
   submodule. A session can change a setting and a branch can supply a hook,
   which is why none of them is trusted. An address counts as GitHub's only
   in one of four exact forms, read from its first character to its last
   (`https://github.com/<owner>/<name>`, `git@github.com:<owner>/<name>`,
   `ssh://git@github.com/<owner>/<name>` and
   `ssh://git@ssh.github.com:443/<owner>/<name>`, each with or without
   `.git`), and only when every character is printable ASCII; a clone whose
   `origin` is anything else is refused by every queue command. Every git
   command of the queue, reading ones included, gets one fixed list of
   settings: no hook, no file watcher, no tidying, no signature program, no
   program for a borrowed store, nothing inside a submodule, no `ext::`
   address, the member's own ssh program, no fetching of a missing file,
   none of the `GIT_` variables a session could have set, and
   `GIT_NO_REPLACE_OBJECTS=1`, so that a commit shown in place of another by
   `git replace` does not hide what is sent. The member's own settings, the
   ones outside the clone, are kept: their ssh program, and their own
   rewriting rules where the result is still the same repository on GitHub.
   The queue guarantees what is pushed and where it goes. It does not
   promise that no setting of a clone can run a program: git cannot be told
   to ignore a clone's settings, and the guide lists what is still taken
   from the clone.
6. Opens a draft pull request that names the issue without closing it, through
   REST with the JSON on standard input (`gh pr create` uses the interface
   some machines are refused). If the repository's plan has no draft pull
   requests, it stops and says so. The description holds one thing a session
   wrote, the design note, and it is screened like the free text, by removal:
   every path, web address, `@`, the issue's title, the project's name and
   this computer's names are taken out and `[removed]` stands in their place;
   `#N` and `GH-N` become "issue N". Commit subjects are not repeated.
7. Posts the report on the pull request and a result marker on the issue,
   sets the labels, and posts one line through `slack_routing.post_note`.

`--dry-run` prints all of this and changes nothing.

### The report

```
Issue         42
Result        NEEDS REVIEW
Mode          picked by hand
Stamped text  fingerprint 3f9a…c2e1, unchanged since it was stamped
Base → head   d37866e → 8c1f0aa
Changed       3 files, +84 −12, on branch queue/issue-42
Test files    1 changed, 0 deleted
Tests before  not recorded
Tests after   41 passed, 0 failed   (as reported by the session)
Push check    7 commits read; 0 sensitive paths; nothing skipped
Model, time   not recorded
Inspector     not run: ask the inspector before merging
Security guard not run
Unsure about  Column name for missing values
```

Result is one of `NEEDS REVIEW`, `NEEDS PERSON`, `FAILED`, `STOPPED AT LIMIT`.
A value murmurent did not measure reads "not recorded". There is no "run by"
line: the pull request's author is the account that ran it. The issue's title
and the project's name are not repeated. The free text (`--tests`,
`--needs-person`, `--failed`, "unsure about") is one line each, at most 200
characters, and is refused if it holds a path, a web address, an `@`, a
control character or a secret-scan finding. The test is wide: any slash or
backslash, `~name`, `$VAR`, any name with a dot and letters after it, an IP
address and `host:port` are all refused, at the cost of refusing "3/4
passed". `--json` gives the same fields.

Each run also leaves a small record on the member's own computer, at
`~/.murmurent/queue/<repository>-<hash of its path>/<issue>.json`, readable by
its owner only.

## Which repositories may be queued

`murmurent queue status` answers RUN or STOP with every reason, as
`murmurent lookout status` does (exit 0 or 1). It answers RUN only when:

- the **default branch on GitHub** carries a `.murmurent.yaml` with
  `queue: on` or a `queue:` block with `enabled: on`. A switch set in a local
  copy and not pushed does nothing. `murmurent queue on` writes the line
  without disturbing the file's comments, and says it must be committed
  through a reviewed pull request;
- the default branch **requires a pull request with at least one approving
  review** before merging (a branch protection rule or a ruleset). Without
  one, STOP, unless the block carries `review_not_enforced_ok_by: '@pi'`,
  which `status` then prints as a warning on every run;
- the sensitivity is `standard`: the most sensitive of the marker and of
  **every** project that lists the repository. `protected` is refused. So is
  `restricted`, unless the block carries `sensitive_ok_by` naming the
  project's lead or the lab's PI, checked against the records. A project
  record that cannot be read, or a computer with no lab records at all, is
  STOP, never "standard";
- the repository is not both public and above `standard`;
- `gh` is signed in as an account with write permission.

## Commands in the first pull request

| Command | What it does |
|---|---|
| `murmurent queue status [path]` | RUN or STOP, and why. |
| `murmurent queue on` / `off` | Writes the switch and creates the labels. |
| `murmurent queue list [--json]` | Ready, claimed (until when), needs review, needs a person, and not ready (number and reason). Finds labelled issues, those with a queue comment in the last 30 days, and those this computer picked. |
| `murmurent queue ready <issue>...` | A person marks issues ready. Terminal only. |
| `murmurent queue show <issue> [--json]` | The state and report of one issue. |
| `murmurent queue pick <issue> [--lease 4h]` | Claims, makes the worktree, prints the brief. |
| `murmurent queue renew <issue>` / `release <issue>` | Extends the lease, or gives the issue back. |
| `murmurent queue submit <issue> [--tests "..."] [--needs-person "..."] [--failed "..."] [--dry-run] [--yes-names]` | The push check, the yes to the names on the commits, the push, the draft pull request, the report. |
| `murmurent queue clean <issue>` | Removes a finished worktree. |

Left for later, on purpose: `--project` and `--repo` (listing across
repositories), `--no-worktree`, assigning the issue to the member's account,
and the `/murmurent-queue` skill.

## The guard hook

`hooks/watch_approval_guard.py` gains, with its own refusal message and its
own tests:

- a refusal of a Bash command that runs `murmurent queue ready`. The hook
  reads the command line once, the way a shell does: it takes out comments,
  separates quoted text from the rest, and splits the rest into single
  commands and their words. A single command is refused when the three
  words stand in it in that order, options and variable settings aside.
  Text inside `$(...)` and backticks is run, so it is always read. Quoted
  text is read as a command only when it is handed to something that runs
  it, and the hook keeps one plain list of those: a shell given a string or
  fed through a pipe, a here-document or a here-string, `eval`, `ssh`,
  `xargs`, `watch`, `find -exec`, inline Python and the like. A quoted
  mention handed to `git commit`, `gh`, `grep` or `echo` is left alone. The
  first version matched only where a command starts and missed 47 ordinary
  forms the inspector listed; the second searched the whole line with one
  pattern, which could be made to take minutes on a 101-character command;
- a refusal of any Bash, Write or Edit whose text holds the marker word
  joined to its colon, so that a session does not write a stamp, a claim or
  a result by hand through `gh api`. The commands write the marker from
  Python, which the hook does not see.

A session that is refused stops and tells the member, as
`rules/data-storage.md` says of every refusal.

What the hook does not do, by design: it does not catch a command spelt so
that its text does not hold the words, a marker put together from pieces, or
a comment posted through a connector's own tool. Those are the acts of a
session that sets out to forge a stamp, and the wall for them is the review
rule (see "What it protects against"). Where the hook cannot cheaply tell a
mention from a command it refuses, which is the safe direction; the guide
lists those forms.

The queue's part of the hook finds the command with plain loops over words.
The few patterns left in it each match one character from a fixed set, so
none can be read two ways and none can slow down on a crafted input. A test
builds several thousand awkward commands mechanically and requires an answer
to each in under 0.2 seconds, and a command of 200,000 characters is judged
in a fraction of a second. If the reader meets something it cannot follow,
it falls back to the stricter rule: the three words anywhere in the line.
The hook is installed to refuse a call it cannot judge in time.

## Files

| File | Holds |
|---|---|
| `src/murmurent/core/issue_queue.py` | Markers, readiness, claims, the report, local records, `decide()` for `status`. REST only. |
| `src/murmurent/core/queue_gate.py` | The push check. |
| `src/murmurent/core/queue_text.py` | What `ready` refuses and how it prints an issue; the check on free text. |
| `src/murmurent/commands/queue_cmd.py` | The click group, registered in `cli.py`. |
| `src/murmurent/hooks/watch_approval_guard.py` | As above. |
| `docs/issue_queue.md`, `docs/issue_queue_plan.md`, `docs/cli_manual.md`, `mkdocs.yml`, `CHANGELOG.md` | Documentation. `CLAUDE.md` gains one line under linked references. |
| `tests/test_issue_queue.py`, `test_queue_gate.py`, `test_queue_text.py`, `test_queue_cmd.py`, `test_queue_submit.py`, `issue_queue_fake.py`, additions to `test_watch_approval_guard.py` | Tests against a stand-in for `gh` and real temporary git repositories. |

## The steps

**Step 1: by hand.** One pull request, in three commits a reviewer can read
in order: (a) `status`, `on`, `off`, `list`, `ready`, `show` and the hook,
which involve no agent; (b) `pick`, `renew`, `release`, `clean`; (c) `submit`
and the push check. The audit suggested four separate pull requests; they are
kept as commits of one because the parts are of no use alone, and that choice
is the reviewer's to overrule.

**Step 1d: the skill.** `/murmurent-queue`, only after the inspector and the
security guard have reported on step 1, and after the maintainers have looked
at the repository's tracked `.claude/settings.json`: it allows `gh api *`,
`gh repo *` and several other commands without asking, and every worktree
inherits it.

**Step 2: play.** `murmurent queue play` starts one background job per issue
through `run_launcher.launch`. Not designed in detail here, because the audit
found the first sketch weaker than the code it cited. It will need all three
of `agent_eval`'s walls (denied tools, refusing stand-ins for `gh`, `git push`
and the like on the path, and the operating system's sandbox), no credential
passed into the agent's process, the shared `.git` folder protected from the
agent, and a way to keep murmurent's data guards on while the member's other
settings are off. It gets its own plan and audit, and waits on the account
decision.

**Step 3: the dashboard panel. Built**, ahead of step 2, and copied from the
watch panel: its own `/api/queue/panel`, GitHub results kept for 15 minutes,
the same-origin check on the one button. Its design is in "The dashboard
panel" below. The panel shows the queue and holds the switch. It starts no
work: that is step 2, which is still not built.

**Step 4: on a timer.** A systemd user timer recorded in
`policy/scheduled_jobs.md`.

## The dashboard panel

**Changed on 26 December 2026.** After its first use by a member the panel was
rewritten in plain words. "Play" and "pause", which read as starting and
stopping work, are now **Turn on** and **Turn off**. The lanes are named
"Ready to work on", "Being worked on" and "Waiting for review" and are drawn
only when the issues were read. A repository with several copies on a computer
is listed once. The rest of this section describes the panel as first built,
with its first wording.

The design note for step 3, written before the code. The member asked for "an
animated queue of issues with a play button on top, maybe with a selector for
each project".

### What the play button is

It is the queue's own switch for one repository. Play does what
`murmurent queue on` does to the file, and pause what `murmurent queue off`
does: one line in the repository's `.murmurent.yaml`
(`issue_queue.set_switch`). **It does not start an agent, a session or a
job.** Starting work without a person is step 2, which is not designed. The
panel says so in its own text, so that nobody presses play and waits for work
to begin.

The switch that decides is the one on the default branch on GitHub. So a
press of play takes effect only after the file is committed and merged
through a reviewed pull request. The dashboard commits nothing and pushes
nothing. Until then the panel shows "stopped", with the reason
`murmurent queue status` gives: this copy says on, and the default branch
does not.

Play does not create the queue's four labels, which `murmurent queue on` does
in a terminal, because the dashboard posts nothing to GitHub. GitHub makes a
missing label when a command first puts it on an issue.

### What the dashboard never does

It writes the switch and nothing else. It never marks an issue ready: that is
a person's act in a terminal, and a button on a web page would be a new way
around that rule. It never picks, claims, renews, releases, submits or cleans.
It never posts to GitHub and never sets a label. For a ready issue it shows
the command to type in a session opened in that repository
(`murmurent queue pick <n>`), as text to copy.

### The server

In its own file, `src/murmurent/dashboard/queue_panel.py`, with one function
that adds the two routes. `server.py` calls it from one line beside the watch
routes.

`GET /api/queue/panel?refresh=<bool>` answers for each repository on this
computer that is set up for murmurent, from the same kept inventory the watch
panel reads. The repositories are grouped by the project that lists them
(`issue_queue.owning`); a repository no project lists goes under its own
name. For each repository, in this order:

1. **Protected work is named and nothing more.** If the most sensitive of the
   local `.murmurent.yaml` and of every project that lists the repository is
   `protected`, the answer is the repository's name and that reason, and no
   call to GitHub is made. No call is made either when the sensitivity
   cannot be known because the lab's records cannot be read: one unreadable
   record might be the one that says protected. That repository is shown as
   stopped, with the reason.
2. **Switched off in this copy: no call to GitHub.** `decide` asks GitHub
   before anything else, so it is not called for a repository whose local
   `.murmurent.yaml` does not turn the queue on. The answer is "off in this
   copy", and says that GitHub was not asked.
3. **Switched on in this copy:** the decision exactly as `queue status` works
   it out (`decide`): may run, or stopped and every reason.
4. **The issues, as `queue list` works them out (`list_queue`)**, only when
   the default branch on GitHub also says on, GitHub could be read, and the
   sensitivity is neither protected nor unknown: ready, claimed (which
   account, until when), submitted, waiting for a person, and how many open
   issues are not yet marked ready. This is narrower than `queue list`, which
   also lists where the default branch says off; the panel makes no call for
   a queue that GitHub says is off.

What GitHub said is kept for 15 minutes for each repository, and
`refresh=true` reads again. What is local (the switch, the sensitivity in the
records) is worked out on every request, so the button's effect shows at
once. A repository GitHub cannot be read for carries an `error`; the request
never fails because of one repository.

`POST /api/queue/switch` with JSON `{path, on}` makes the same three checks as
`POST /api/watch/switch`: the body is JSON, the request's `Origin` matches its
`Host`, and the path is one of the repositories the inventory lists on this
computer. The first two were lifted, unchanged, into one small function
(`dashboard/auth.py`, `from_own_page`) that both routes call. Then
`set_switch`. The answers are 403 for a request the page did not send, 404
for a path the inventory does not list or a `.murmurent.yaml` that is a link
or is missing, 409 when the file is laid out so that one line cannot be
changed safely (the message says to set it by hand), and 500 when the file
cannot be written. When the dashboard is reached from another computer and a
dashboard secret is set, the route needs a signed-in session like every other
route that changes something.

Everything that came from GitHub was written by other people. Titles are
cleaned with the queue's own `queue_text.scrub` (characters nobody can see
are dropped; any word holding a web address, a path or an `@` becomes
`[removed]`), put on one line and cut to 120 characters. Account names go
through `clean_word`. Reasons are passed through `queue_text.plain` and cut
to 300 characters. No web address from GitHub's answer is sent: the page
builds each link from the owner and name that were read from the clone's
`origin` and checked, and the issue's number.

### Two things the code decided differently from the first sketch

- **The pull request's number.** `queue list` does not know it: the result
  comment on the issue does not carry it. The panel shows the number only
  when this computer submitted the issue and so has it in its own record
  (what `queue show` prints). Otherwise the card says a draft pull request
  waits for review and links to the issue, where GitHub shows the pull
  request that names it.
- **The count of open issues not yet marked ready.** `list_queue` reads every
  open issue but returned only those in the queue. `Listing` gained one
  number, `open_issues`, so the panel can count without a second request.

### The page

In its own file, `docs/designer_dashboard/hifi-queue.jsx`, which sets
`window.QueuePanel`. One script tag in the dashboard's page, one line in
`server.py` to serve the file, and one block in `App`, directly after the
Claude Code launcher. No new library and no build step.

- On top: a **project selector**, a refresh button with the time read and
  whether the answer came from the kept copy, and for each repository of the
  chosen project the **play or pause button** with the state in words beside
  it: on, off, or stopped and the first reason, with the others one click
  away.
- **The queue**: three lanes from left to right, "Ready", "In a session" and
  "Submitted", each issue a card with its number, its cleaned title and a
  link. A ready card also shows the pick command. While the switch is on and
  the queue may run, the Ready lane moves gently: cards ease in and a stripe
  travels along the top of the lane. When the queue is off or stopped the
  lanes are still and grey, with the reason. The motion is CSS only and is
  turned off for a reader whose system asks for reduced motion.
- Under the lanes: issues waiting for a person, and the count of open issues
  not yet marked ready, with the sentence that a member marks one ready in a
  terminal.
- The panel is hidden when this computer has no repository set up for
  murmurent. A field missing from the server's answer never breaks the page.

### Files

| File | Holds |
|---|---|
| `src/murmurent/dashboard/queue_panel.py` | The two routes, when GitHub is asked, and what is sent to the page. |
| `src/murmurent/dashboard/auth.py` | `from_own_page`, the check both switches make. |
| `src/murmurent/dashboard/server.py` | Three small changes: the call that adds the routes, the line that serves the page's file, and the watch switch calling the shared check. |
| `src/murmurent/core/issue_queue.py` | `Listing.open_issues`. |
| `docs/designer_dashboard/hifi-queue.jsx` | The page. |
| `docs/designer_dashboard/hifi-app.jsx`, `Murmurent Dashboard Hi-Fi.html` | One block in `App`; one script tag. |
| `tests/test_queue_panel.py` | Tests against the stand-in for GitHub. The page's file is checked as text; no test opens it in a browser. |

### Alternatives rejected

- **A ready button on the page.** It would let a web request stamp an issue,
  which the terminal-only rule exists to prevent.
- **Play that starts a session.** That is step 2 and needs its own plan and
  audit.
- **Asking GitHub for every repository.** A switched-off repository would
  cost several requests per load for a queue nobody uses.
- **One more request per submitted issue to find its pull request.** The
  issue's own page already shows it.

### Not built

- `murmurent queue play`, the play that starts work (step 2).
- Running on a timer (step 4).
- A view of the queue on another computer: the panel reads this computer's
  repositories only.

## What this does not do

- It does not merge, approve or review its own work.
- It does not run on protected projects.
- It does not pick up an issue no project member has stamped.
- It does not make an agent unable to misuse the member's own GitHub access
  in step 1. The review rule on the default branch does that.
- It does not use Anthropic's cloud sessions, GitHub Actions or the Claude
  GitHub App, which already turn an issue into a pull request but run without
  murmurent's hooks (lookout #419).

## How we will know step 1 works

- Two computers that claim the same issue at once agree on one holder, also
  when both are signed in as the same account.
- What reaches GitHub is the commit the push check read, whatever the clone's
  git settings say, and never over someone else's commits.
- An issue edited after it was stamped, a stamp that was edited, and a stamp
  from an account without write permission are each refused.
- A submitted issue is not ready again.
- A branch that changes a workflow file, `pyproject.toml` or a `conftest.py`,
  that adds a symbolic link, or that adds a line that looks like a key or
  holds this computer's home folder, is not pushed.
- On a test repository with a review rule, one issue goes from ready to a
  draft pull request with a report, by hand. **Not yet done**: every write to
  GitHub has so far been tried only against a stand-in.

## What the audit changed

| Finding | Change |
|---|---|
| M1. In step 1 the agent can publish and can forge a stamp. | The claim is withdrawn and stated honestly; the hook refuses the marker written out; the skill is held back; the tracked settings file is raised with the maintainers. |
| M2. Nothing makes a person review. | `status` stops without a review rule on the default branch. |
| M3. The stamper may not see what the agent reads. | `ready` refuses invisible characters, shows hidden text, lists links, limits length, and fingerprints exactly what it showed. |
| M4. A submitted issue becomes ready again. | The result marker. |
| M5. The lease does not protect work in progress. | GitHub's clock; `submit` re-reads the claim; `renew`. |
| M6. The test of who stamped is unsound. | The permission endpoint; edited markers ignored; outsiders' markers discarded first; every page read. |
| M7. The push check lets through most of what runs elsewhere. | The wider list, and the other stops. |
| M8. The report leaks and notifies strangers. | No handle or `@`; free text checked; no titles for unstamped issues. |
| S1 to S7. | The design note section; the account paragraph; a narrow hook pattern; REST throughout; fail-closed sensitivity; step 2 deferred to its own audit; the record's name. |

## What the inspector and the security guard changed

The inspector tested the first build from this page and reported 21 defects.
The security guard read the same build and asked for five changes. Its
points fall under D2, D3, D6 (the push), D13 to D15 (what is posted) and the
stop list.

| Finding | Change |
|---|---|
| D1. A marker line nested thousands of levels deep, posted by anyone, stopped every queue command for that issue. | Permission is checked before the marker is read; a line over 2,000 characters, or one that cannot be read, is not a marker and never an error. |
| D2, D3, D6. A git setting of the clone could force the push or send it to another branch; a commit added after the check was pushed; `git replace` could show the check a different commit from the one pushed. | The push names the checked commit and the branch, ignores the clone's push settings, runs no hook of the clone, and every git command sets `GIT_NO_REPLACE_OBJECTS`. |
| D4. A clone kept in a folder of another name was not matched to its project, and an empty project record counted as no record. | Projects are matched by the repository's name on GitHub as well; a record that is empty, blank or has no heading block is a stop. |
| D5. Invisible characters outside the few named blocks passed. | The refusal goes by Unicode's own lists: ignorable code points and unassigned ones. |
| D7. A binary file passed when the same bytes had been seen earlier in the branch. | Every new path with binary content fails. |
| D8a, D8b. The hook missed 47 ordinary ways to run the ready command. | The words are refused anywhere in a command; quoted mentions are set aside unless something runs the quoted text. |
| D8c, D9. Disguised commands and split markers pass the hook. | Not chased. Stated plainly here and in the guide: the hook stops a mistake, the review rule is the wall, and signed stamps would close it. |
| D10, D11, D12. Anyone could end another account's claim by naming its id; one account on two computers held the issue twice; a marker inside a code block counted. | Only the holder's account ends a claim; a renewal names the claim it renews; markers inside code blocks are examples. |
| D13, D14, D15. The pull request's description repeated commit messages, with addresses, paths, the title, the project and closing words. | The description holds the design note only, screened by removal; commit subjects are not repeated. |
| D16, D17. Some links were not listed and some hidden text was not marked. | More link forms are listed and more hidden forms marked. Still an aid, not a proof; the fingerprint covers every character. |
| D18. `list` missed an issue whose label was removed. | `list` also reads the last 30 days of marker comments and this computer's records. Older unlabelled issues are found by `show`. |
| D19. The names on the commits were printed after the push. | They are shown before it and the member says yes, at the terminal or with `--yes-names`. |
| D20. A long command with no blanks took the hook seconds. | Patterns that could not go quadratic; a plain test for the words first. |
| D21. A here-document commit message holding the command on its own line is refused. | Allowed inside quotes, as Claude Code writes it; refused outside quotes, on purpose. |
| The stop list let through the queue's own checks, git hooks, other agent programs' instructions, and files a test run loads. | The list is wider, and a file made executable needs a person. |
| Text from GitHub was printed raw on the terminal. | Every line is printed with invisible characters shown as their numbers. |
| The marker was written out in this page. | Described in words. A test now covers every page under `docs/` and every test file. |

The inspector then tested the second build and found five more.

| Finding | Change |
|---|---|
| N1. The check of where a push goes looked for GitHub's name anywhere in the address, so a look-alike host, a local folder or a helper program passed. | An address is read whole against GitHub's four forms. The same reader is used for the fetch and for matching a clone to its project. The push goes to the address written out from the checked owner and name, from a new repository that uses none of the clone's settings. |
| N2. A 101-character command made the hook take minutes, and a hook that gives no answer refuses every call. | The pattern is gone. The hook splits the command into single commands and words and looks for the three words with a plain loop. A test builds awkward inputs mechanically and times each. |
| N3. Two ordinary forms ran the ready command unrefused: comment lines holding an apostrophe around it, and the command inside `"$( ... )"` after several words. | Comments are taken out before quotes are read; text inside `$(...)` and backticks is always read; one list names what runs the text it is given. |
| N4. Programs named in the clone's git settings (for the connection, for watching files, for the receiving end) ran during `submit`. | Every queue git command runs with no hook, no file watcher and none of the `GIT_` variables a session could set. The fetch names GitHub's address, so settings attached to `origin` do not apply; the push is made from a new repository. The member's own ssh program, set outside the clone, is kept, because an empty one stops git from connecting at all. |
| N5. Six forms that only mention the command were refused. | Quoted text is read as a command only when it is an argument of something that runs it. Forms the hook cannot cheaply tell apart are still refused and are listed in the guide. |

The inspector tested the third build and found seven more.

| Finding | Change |
|---|---|
| P1. Look-alike letters passed the address check: a pattern that ignores case lets a dotless i match `i` and a long s match `s`, so a host spelt with one was read as GitHub's. | An address holding any character outside printable ASCII is refused before anything reads it. The pattern is ASCII-only and no longer ignores case; the start of an address is compared with four beginnings written in the code, and the address fetched from and pushed to is built from those and the checked owner and name. The same reader checks the result of a rewriting rule. |
| P2. A protected project recorded under an older address form (a user name in front, `http://`, no scheme, `www.`, `git://`) was no longer found, and the queue answered `standard`. | Project records are read by a second, wider reader, used only to decide which project a clone belongs to. A record whose address cannot be read at all, and which ends in the repository's name or its folder's, stops the queue with the project's name. |
| P3. The clone's ssh program ran through a forged line: the queue read a listing of settings line by line, and a clone's value can hold a line break and the word `global`. | The member's own settings file and the computer's are asked one by one, from outside any repository, with the answer ended by a NUL. No listing that holds a clone's values is read. |
| P4. Settings of the clone still ran a program during the queue's reading commands (tidying after a fetch, a signature program, a program listing a borrowed store, a fetch of a missing file). | One fixed list of settings goes to every git command the queue runs, reading ones and the push check included, with the member's own ssh program, and git is told not to fetch a missing file while reading. The guide no longer promises that no setting of a clone can run a program: it states the two things the queue guarantees, lists what is switched off, and lists what is still taken from the clone. |
| P5. Known runners passed the hook behind an ordinary wrapper (`timeout 60`, `nice`, `stdbuf`, `setsid`). | The words skipped in front of a command are the data guards' own list, with each word's options and its number. The hook keeps a copy so as to import nothing, and a test fails when the two lists differ. |
| P6. Smaller passes: `$"..."`, output sent into a shell through `>( )`, a `#` inside `${ }` read as a comment, `R -e`, and Python calling murmurent's entry point with the words as a list. | Each is read as a shell reads it or added to the runners. The entry-point form is refused in its plain shape; the guide lists the rest of it as a limit. |
| P7. The guide did not say that the fetch leaves `origin/<default>` where it was, the refusal for a wrong origin listed three address forms of four, and the Git LFS limit was understated. | Said plainly in the guide; the message lists all four. |
| Found, older than this change, not changed: a pattern in the watch-profile part of the same hook (`_WRITES`) takes seconds on a 25,000-character command that names a profile. | The guide's sentence about the hook always answering quickly now claims that for the queue's part only. The older pattern is for its own change. |

An independent tester looked at the fourth build and found two more.

| Finding | Change |
|---|---|
| Q1. A protected project whose record gave this repository's address as a person pastes it (the page in a browser, a markdown link, a line of `git remote -v`, a trailing comma, a character nobody can see) was neither found nor a stop, and the queue answered `standard`. | For the one question "does a record list this repository", characters that cannot be seen and what wraps an address are dropped, and a record lists the repository when its text holds `github.com` as a computer's name and then the owner and name, whatever follows. An address that still cannot be read and ends in the repository's name stops the queue, as before. The reader of where the queue fetches and pushes is unchanged and strict. |
| Q2. A value of `core.sshCommand` in the member's own settings that is not UTF-8 ended every git command of the queue with an error. | The value is read as bytes and handed to git byte for byte, so the push uses the key the member's own git would use. git's own words holding such a byte no longer stop a command either. |

## Questions for the maintainers

1. May the member whose session did the work approve its pull request? The
   plan says no.
2. Should `rules/shared_code.md` say how a queued issue meets its rule 2?
3. Who decides the account question, before step 2? Which plans are members
   on?
4. Each stamp, claim and report notifies everyone watching the repository.
   Acceptable, or should the queue live on a separate tracker?
5. Stamps could be signed with the member's murmurent identity key
   (`core/idkeys.py`), which would let any computer verify who stamped. Now,
   or later?
6. The label names, the four-hour lease, and the list of paths that stop a
   push.
