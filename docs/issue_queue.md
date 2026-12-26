# The shared issue queue

A project member who has time to spare can let their own Claude Code session
work on an issue that a project member has marked ready. The work is done in a
separate copy of the repository and comes back as a **draft pull request** (a
proposed change that cannot be merged until someone marks it ready) with a
short standard report. A different person reviews it. The queue never merges
anything.

There is no queue server. The queue is the issues on GitHub: four labels and
four kinds of comment. Each computer reads them and decides for itself.

This page describes what is built today, which is the part a member drives by
hand. The reasons behind each choice, and the steps not built yet, are in the
[build plan](issue_queue_plan.md).

## What it protects against, and what it does not

Read this before relying on it.

- **The work is done in your own Claude Code session, with your GitHub
  access.** Murmurent cannot take that access away. The queue is a set of
  commands that follow a convention, and a guard hook (a check Claude Code
  runs before a tool call) that refuses the plain ways a session could break
  the convention. Like every hook in murmurent, it stops an agent's mistake.
  It does not stop a session that sets out to get round it, and it is not a
  security perimeter (see "What the guard hook does not stop").
- **The wall is on GitHub.** The default branch must require a pull request
  with an approving review, and the member whose session did the work does not
  approve it. `murmurent queue status` checks for that rule and stops without
  it.
- **What a stamp proves.** A ready stamp says that an account with write
  permission looked at exactly this title and text. It does not prove the task
  is a good idea, and it does not make the text safe: the session is told the
  text is someone else's words and describes a task, and nothing more.
- **What the push check proves.** Before a branch is pushed, every commit on
  it is read for secrets, for this computer's own names, and for changes to
  the files that decide what runs on other people's computers. It reads text.
  It does not run the code, and it does not judge whether the change is right.
  That is the reviewer's job, with the inspector.
- **What nothing here stops.** A session that ignores its instructions can
  still run `git push` or `gh` itself, because it has your access. A person at
  a plain terminal can do anything. A program a session writes and runs is not
  seen by the hook. A session can also change files outside its worktree,
  among them the copy of murmurent that the check itself runs from, when
  murmurent is installed from a folder the session can write to. A session
  that sets out to can also post a ready stamp itself, because a stamp is a
  comment and the session has your access to GitHub. The review rule on
  GitHub is what stands between any of these and the default branch. Signing
  each stamp with the member's murmurent identity key would close the forged
  stamp. That is not built.
- **Every write to GitHub has so far been tried only against a stand-in.** The
  first real run, on a test repository with a review rule, has not been done.

## Before you start

Run this in the repository:

```
murmurent queue status
```

It answers `RUN` or `STOP`, with every reason. It answers `RUN` only when all
of these hold:

1. The repository's `.murmurent.yaml` **on the default branch on GitHub** says
   `queue: on`. A switch in your local copy that is not merged does nothing.
2. The default branch requires a pull request with at least one approving
   review before merging.
3. The repository's sensitivity is `standard`: the most sensitive of its own
   marker and of every project that lists it. `protected` is always refused.
   A project record that cannot be read, a record whose repository address
   cannot be read and may be this repository, or a computer with no lab
   records, counts as a stop, never as `standard`. A record lists this
   repository when its address holds `github.com` and then the repository's
   owner and name, whatever a person pasted round it: the page's address in
   a browser (`.../tree/main`, `?tab=...`, `#readme`), a markdown link, a
   line of `git remote -v`, a comma, a character nobody can see.
4. The repository is not both public and above `standard`.
5. `gh` (GitHub's command-line program) is signed in as an account with write
   permission on the repository.

One thing `status` cannot always see: a classic branch protection rule can be
read only by an administrator of the repository. For anyone else GitHub
answers "not found", and `status` then stops and says so. A ruleset (the newer
kind of rule, under Settings, Rules) is readable by every member, so use a
ruleset for the review rule.

## Turning the queue on

```
murmurent queue on
```

This writes `queue: on` into `.murmurent.yaml` in your copy, keeping the
file's comments, and creates the four labels on GitHub. It takes effect when
the file is merged into the default branch through a reviewed pull request.
`murmurent queue off` writes `queue: off` the same way.

The setting can also be a block:

```yaml
queue:
  enabled: on
  needs_person_paths: ["exp/shared/", "*.sql"]
  review_not_enforced_ok_by: '@pi'
  sensitive_ok_by: '@pi'
```

- `needs_person_paths`: more paths that stop a push until a person has looked
  (see "What stops a push").
- `review_not_enforced_ok_by`: lets the queue run without a review rule on the
  default branch. `status` prints a warning on every run. Use it only on a
  repository where review is kept by habit and the PI has agreed.
- `sensitive_ok_by`: lets the queue run in a `restricted` repository. It must
  name the project's lead or the lab's PI, and is checked against the lab's
  records.

## Marking an issue ready

Only a person does this, in a terminal:

```
murmurent queue ready 42
```

For each issue it:

1. Refuses a title or text that holds characters a person cannot see, or that
   is longer than 20,000 characters. `--long` lifts the length limit only.
   The characters refused are: control characters other than a new line and a
   tab, every character Unicode marks as ignorable when text is shown
   (zero-width characters, direction overrides, variation selectors, tag
   characters and the like), private-use characters, and every code point
   Unicode has not assigned.
2. Prints the title and text as plain characters, exactly as a session would
   be given them. Parts the website hides are printed and marked
   `[hidden on the website]`: HTML comments, collapsed sections, `script`,
   `style` and `template` blocks, a comment written as a link definition, the
   title inside a link, and the text that stands in for an image. Every link
   and image is listed, among them links defined on a line of their own and
   mail addresses. They are not followed and are not part of what you approve.
3. Asks `Mark ready? [y/N]`.
4. Posts the stamp: a comment holding the date and a fingerprint of exactly
   the title and text it showed, and adds the label `mm-ready`.

The fingerprint is the SHA-256 (a fixed-length summary that changes when any
character changes) of the title and text. **Any later edit to the issue
undoes the stamp.** Stamp it again after reading the new text.

The queue is for small, well-described issues. A stamp approves the task. It
is not the design note that shared code needs; the session writes that, and
the reviewer reads it at the top of the pull request.

A stamp counts only when:

- GitHub says its author has write or admin permission on the repository;
- the comment was never edited;
- its hidden line stands in the comment's ordinary text. A line inside a code
  block (fenced or indented) is an example and counts for nothing, and
  neither does a hidden line longer than 2,000 characters;
- where the lab's roster knows the GitHub usernames of the project's members,
  its author is one of them. Where the roster does not know the stamper's
  username, the stamp is accepted on GitHub's write permission alone and
  `list` says so beside the issue.

## Seeing the queue

```
murmurent queue list
murmurent queue show 42
```

`list` shows the issues under five headings: ready, claimed (and until when),
needs review, needs a person, and not ready. An issue with no valid stamp is
shown by its number and the reason only. Its title is an outsider's text and
is not shown to a session. Both commands only read. `--json` prints the same
facts for a program.

`list` finds an open issue in three ways: it carries one of the four labels;
or a comment with a queue marker was posted or changed on it in the last 30
days; or this computer has a record of picking it. So an issue whose label
was taken off by hand still shows. What `list` does not find is an open issue
with no label whose last queue comment is older than 30 days and that this
computer never picked. `murmurent queue show <issue>` reads any issue by its
number.

Words that came from GitHub are printed with every character a person cannot
see replaced by its number, such as `<U+001B>`, so that an issue's text
cannot move the cursor or hide a line on your terminal.

The comments are the record, and the labels only mirror them. If GitHub fails
between a comment and its label, `list` says the labels are out of step, and
the next command that changes the issue (`ready`, `pick`, `renew`, `release`
or `submit`) sets them right.

## On the dashboard

The [dashboard](dashboard.md) has a panel named **The shared issue queue**. It
shows the queue and it holds the switch. **It starts no session, no agent and
no job**, and it never marks an issue ready, takes one or sends anything to
GitHub. Those stay commands that a person types.

- **Project**: a selector on top chooses one project. Its repositories on
  this computer are listed below it. A repository that no project lists
  appears under its own name.
- **Turn on and Turn off**: one button for each repository. It writes
  `queue: on` or `queue: off` into `.murmurent.yaml` in your copy, as
  `murmurent queue on` and `off` do. The page asks first. Nothing is
  committed or pushed, so the setting takes effect only when you commit the
  file and it is merged into the default branch through a reviewed pull
  request. The button does not create the four labels; `murmurent queue on`
  in a terminal does.
- **The state**, in words beside the button: "On" when the queue may run;
  "Off" when your copy does not turn it on; "Not working yet" when something
  else is missing, with each reason in plain words. **Technical details**
  holds the reasons as `murmurent queue status` gives them.
- **Each repository once.** If this computer has several copies of a
  repository, the panel shows one: a full copy before an extra working folder
  made with `git worktree`, then the folder named after the repository. The
  others are listed under it. If any copy is marked protected, the repository
  is shown as protected.
- **Three columns**, shown once the issues have been read: "Ready to work
  on", "Being worked on" (which account has the issue, and until when) and
  "Waiting for review". Each issue is a card with its number, its title and a
  link to it on GitHub. A ready card shows the command that takes it,
  `murmurent queue pick <n>`, to type in a session opened in that repository.
  While the queue may run, the first column moves gently. If your system asks
  for reduced motion, nothing moves.
- **Under the columns**: issues waiting for a person, and how many open issues
  are not yet marked ready, with the command a project member types in a
  terminal to mark one, `murmurent queue ready <n>`.

What the panel leaves out or changes:

- A title is shown on one line of at most 120 characters. Any word in it that
  holds a web address, a file path or an `@` is replaced by `[removed]`. The
  link opens the issue, where the title stands in full.
- An issue with no valid stamp is counted and never shown, as in `list`.
- A submitted card shows the pull request's number only when this computer
  submitted the issue. Otherwise it links to the issue, whose page on GitHub
  shows the pull request that names it.
- A protected project is named with that reason and nothing else.
- What this computer knows is worked out on every request: the switch, and
  what the lab's records say about the project (its sensitivity, who allowed
  what). If the records change, the kept copy of GitHub's answer is dropped
  and GitHub is asked again.
- Refresh reads GitHub again only when the request comes from the dashboard's
  own page, and not within 30 seconds of the last read. A page on another
  site that makes your browser ask gets the kept copy.
- A project is found from the clone's origin in the older address forms too
  (https with a user name in front, say), so a protected project that lists a
  repository by its address is still recognised.
- Names of projects and repositories are cleaned and cut like text from
  GitHub. A `<` in a title reads as written unless it could open a tag,
  where a look-alike character stands in for it.
- The button cannot turn the queue on for protected work, or for a
  repository whose sensitivity cannot be read because the lab's records
  cannot be read. The page shows no button for protected work, and the server
  refuses the request too. Turning it off is always allowed.

**When GitHub is asked.** Only for a repository whose own copy turns the
queue on. For a repository that is off in your copy the panel says "off" and
does not ask, so if the default branch says on and your copy is behind, pull
first. The issues are read only when the default branch also says on.
GitHub's answer is kept for 15 minutes; **Refresh** reads it again. The
switch in your copy is read every time the page loads.

**From another computer.** When the dashboard is reached over a tunnel and a
dashboard secret is set, the button needs a signed-in session, like every
button that changes something. Reading the panel does not, like the rest of
the dashboard.

## Taking an issue

```
murmurent queue pick 42
```

`pick` checks that the queue may run, that the issue is ready, and that no
folder or branch for it already exists. Then it:

1. Fetches the default branch and notes its commit.
2. Posts a **claim**: a comment that holds the issue for four hours
   (`--lease 2h` sets another length, at most 24 hours). It then reads every
   comment back. The earliest claim that has not run out wins, by GitHub's own
   clock and GitHub's own order of comments, so two computers that claim at
   once agree on one holder. The one that lost gives its claim back and says
   the issue is held.
3. Makes a **worktree** (a second working copy of the same repository) at
   `<repository>/.claude/worktrees/issue-42`, on a new branch
   `queue/issue-42` cut from the fetched commit.
4. Prints the brief for the session.

The brief holds the stamped title and text between two lines that carry a
random token, with the statement that everything between them was written by
someone else and describes a task. It also holds the shared-code rules, how to
run the tests against this copy, and the commands that finish.

A claim that is not renewed runs out by itself, and the issue returns to the
queue. To keep it longer, or to give it back at once:

```
murmurent queue renew 42 --lease 4h
murmurent queue release 42
```

Three rules keep one holder:

- Every claim has its own random id. A renewal names the claim it renews, so
  only the clone that holds the issue can extend it. The same GitHub account
  picking on a second computer does not take the issue over: the earlier
  claim holds, and the second computer is told the issue is held by this
  same account from elsewhere.
- A release or a result ends a claim only when it was posted by the account
  that holds it. A claim's id is visible in its comment, so naming it proves
  nothing.
- A result that names no claim at all (written by hand, or its claim comment
  was deleted) ends nobody's claim, but the issue is not ready again until a
  person stamps it.

## Doing the work

Work in the worktree, on its branch. Three things matter:

- **Write the design note as the body of your first commit message**: the
  approach, and the alternatives rejected. `submit` puts it at the top of the
  pull request, where the reviewer reads it before the change.
- **Run the tests against this copy.** A package installed in editable mode
  from the main copy is imported from the main copy whatever folder you stand
  in, so a bare `pytest` can test the main copy and pass while the worktree is
  broken. The brief gives the commands for the repository at hand. For
  murmurent itself: `uv run --extra dev pytest -q` from inside the worktree.
- **Commit, and do not push.** `submit` pushes after its checks.

## Finishing

```
murmurent queue submit 42 --tests "41 passed, 0 failed" --dry-run
murmurent queue submit 42 --tests "41 passed, 0 failed"
```

Run it with `--dry-run` first. It shows everything that would be pushed and
posted, and the names the commits carry, and changes nothing on GitHub. A
submission that the push check stops ends the run, so it is worth looking
first.

Run `submit` with your usual `murmurent` command, not with one started from
the worktree (such as `uv run murmurent` inside it). It refuses to run when
murmurent itself is loaded from the copy it is about to check, because the
branch could then have changed the check.

`submit` does these in order:

1. **Reads the claim again.** Still this clone's: it goes on. Run out and
   nobody else's: it claims the issue again. Held by another account, or by
   your own account from another computer: it stops, and your work stays in
   the worktree.
2. **Refuses a branch that is not ready to go**: changes that are not
   committed, a branch with no commit, a branch that does not descend from the
   commit noted at the pick, or a push that would go to another repository.
   Nothing is posted; fix it and run `submit` again.
3. **Runs the push check** on every commit of the branch and on the whole
   difference from the default branch (see below).
4. **Shows the names and addresses the commits carry, and waits for your
   yes.** They become public with the branch. At a terminal it asks
   `Push the branch with these names? [y/N]`. With `--yes-names` it prints
   them and goes on; that flag is your statement that you have read them, so
   read them in the `--dry-run` first. With no terminal and no flag it stops
   and nothing is pushed. If one is an address you do not publish, change the
   commits and submit again.
5. **Pushes the one commit the check read**, to the branch `queue/issue-42`
   and nowhere else. Never forced: if that branch on GitHub already holds
   someone else's commits, the push fails and so does `submit`. A commit that
   lands on the branch after the check is not pushed, and `submit` says so.
6. **Opens a draft pull request** that names the issue without closing it.
7. **Posts the report** on the pull request and on the issue, sets the label
   `mm-needs-review`, and posts one line to the project's Slack channel.

It can be run again after any failure. Each part first looks for its own
earlier result, so nothing is posted twice.

**What the queue guarantees about the push.** Two things, and no more:

1. What is pushed is the commit the push check read, and nothing else.
2. It goes to GitHub's own address of the repository, an address the queue
   builds itself.

It does not promise that no setting of a clone can run a program. git has no
switch that makes it ignore a clone's settings, so the queue switches off the
ones listed below and no others. This matters less than it sounds: a session
that can write a clone's settings can already run any program as you, with or
without the queue. It is a limit of step 1, and "Known limits" says what is
still taken from the clone.

**How the push is made.** Not from the clone. It is made from a new, empty
repository in a temporary folder, which borrows the clone's commits and has
one address: GitHub's own, put together from one of four beginnings written
in the queue's code and the owner and name that were checked. No text out of
the clone's address goes into it. The push names the commit and the branch
itself, takes no tag and no submodule with it, and runs no git hook (a
program git runs at a push), your own pre-push hook included; the push check
has already read every commit.

Your own settings still apply, as they do to any push of yours: the file in
your home folder (`~/.gitconfig`) and the computer's. That is where your
password helper, your ssh key and a rule such as "use ssh for GitHub" live.
git's answer to "where would this push go" is read once more under them, and
`submit` stops if the answer is not the repository on GitHub.

**Which addresses are GitHub's.** The queue reads an address whole, from its
first character to its last, and takes only these forms:

```
https://github.com/OWNER/NAME.git
git@github.com:OWNER/NAME.git
ssh://git@github.com/OWNER/NAME.git
ssh://git@ssh.github.com:443/OWNER/NAME.git
```

The `.git` at the end may be missing, and capital letters are read as small
ones. Anything else is not GitHub's: another computer whose path ends in
`github.com/OWNER/NAME`, a folder on this computer, `http://`, an address
with a name in front of `@github.com` over https, a short name from your ssh
settings in place of `github.com`. An address holding any character outside
plain ASCII (the letters, digits and signs of an English keyboard) is refused
before anything else reads it, so a host spelt with a look-alike letter, a
dotless i say, is not taken for GitHub. Every address of `origin` has to be
one of the four forms and name the same repository, for a fetch and for a
push, or no queue command runs in the clone; the message lists the four.
`git remote get-url --all origin` shows what it is now, and
`git remote set-url origin <address>` changes it.

**The queue's git commands.** Every git command the queue runs in or against
your clone, the fetch, the push and the ones that only read (the push check
among them), gets the same fixed list, whatever the clone's settings say:

| What is switched off | The setting |
|---|---|
| the clone's git hooks | `core.hooksPath` pointed at nothing |
| a program the clone names for watching files | `core.fsmonitor=false` |
| tidying after a command, and the program a clone can name for it to ask | `gc.auto=0`, `maintenance.auto=false` |
| handing a signed commit to the clone's signature program when commits are read | `log.showSignature=false` |
| a program the clone names to list a borrowed store of commits | `core.alternateRefsCommand` emptied |
| fetching or checking out inside a submodule | `fetch.recurseSubmodules=false`, `submodule.recurse=false` |
| an address that names a program to run (`ext::`) | `protocol.ext.allow=never` |
| the clone's program for the ssh connection | `core.sshCommand` set to your own (below) |
| fetching a file the clone does not hold, while reading | `GIT_NO_LAZY_FETCH=1` |
| one commit shown in place of another by `git replace` | `GIT_NO_REPLACE_OBJECTS=1` |

Also, none of the `GIT_` variables left in the shell is passed on, apart from
the ones that say where your own settings file is, how a password is asked
for and which certificates are trusted. `GIT_SSH_COMMAND` is one of those
left out. If you rely on it to reach GitHub, put the same text in your own
settings instead: `git config --global core.sshCommand "<the command>"`.

The program for the ssh connection is the one your own settings name, or
plain `ssh`. The queue asks git for it in two places only, your settings file
and then the computer's, each from outside any repository, and never reads a
listing that holds the clone's values. The clone's value is not simply
emptied, because git cannot connect at all with an empty one, and members
with two accounts on GitHub name their key in their own settings. The value
is handed to git byte for byte, also when it is not UTF-8 (a key in a folder
whose name has an accented letter in an older encoding).

One case is not covered. If your settings choose a key only for clones under
one folder (an `includeIf "gitdir:..."` block), the queue does not see it,
because it asks from outside any repository, and it uses the program your
settings name for everywhere, or plain `ssh`. Name the key in
`core.sshCommand` outside such a block, or in your ssh settings, if the
queue's fetch and push are to use it.

The fetch names GitHub's address itself and not `origin`, so that what the
clone has set for `origin` (a program to ask for on the other side, a helper
program) does not apply to it. Two things follow that you may notice:

- **`origin/<default branch>` does not move.** The queue notes the fetched
  commit for its own use and leaves your clone's picture of `origin` as your
  last `git fetch` left it. The "ahead" and "behind" counts that `git status`
  shows for your own branches stay as they were until you fetch yourself.
- **A rule that rewrites an address** (`url.<x>.insteadOf`) still applies, so
  the queue reads the address after the rewriting, with the same reader, and
  stops when it is no longer GitHub's own.

**A clone that holds only part of the files** (made with `--filter`). The
queue does not fetch a missing file for you, because that fetch would run
under the clone's own settings for `origin`. A command that needs a missing
file stops and says so. Fetch the files yourself in the clone, or use a clone
made without `--filter`, and run the command again. A git that cannot be told
not to fetch is not used on such a clone at all. git has to know
`GIT_NO_LAZY_FETCH` for that: version 2.45 does, and so do older versions
that carry the same fix, such as the 2.43.0 that Ubuntu ships. The queue does
not go by the number; it finds out by trying once.

**Files kept with Git LFS** (large-file storage). LFS uploads a file's
content through a pre-push hook, and the queue's push runs no hook. A pull
request made by the queue for a branch that adds such files will hold the
small pointer files with no content behind them. Push such a branch yourself.

**The pull request's description** holds one thing a session wrote: the
design note, which is the body of the branch's first commit message. Before
it is posted, every file path, web address, `@`, the wording of the issue's
title, the project's name and this computer's own names are taken out of it,
and `[removed]` stands where each was. A number such as `#12` or `GH-12`
becomes "issue 12", so the note cannot link or close another issue. The
subjects of the commits are not repeated in the description: GitHub lists the
commits on the pull request itself, and they are public with the branch.

### What stops a push

**A person takes it from here (result `NEEDS PERSON`)** when the branch
touches a file that decides what runs on other people's computers:

- settings of GitHub, of agent programs and of editors, in any folder:
  `.github/`, `.claude/`, `.agents/`, `.cursor/`, `.vscode/`,
  `.devcontainer/`, `.mcp.json`, `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`;
- git's own files and hooks, in any folder: `.gitignore`, `.gitattributes`,
  `.gitmodules`, `.githooks/`, `.husky/`, `.pre-commit-config.yaml`, and
  `hooks/` at the top;
- what is installed and what a test run or a shell loads without asking, in
  any folder: `pyproject.toml`, `uv.lock`, `setup.py`, `setup.cfg`,
  `requirements*.txt`, `environment.yml`, `package.json`, `Makefile`,
  `Dockerfile*`, `conftest.py`, `pytest.ini`, `tox.ini`, `noxfile.py`,
  `sitecustomize.py`, `usercustomize.py`, `.envrc`, `.Rprofile`, and
  `requirements/` and `tests/__init__.py` at the top;
- murmurent's own: `.murmurent.yaml`, `mkdocs.yml`, `overrides/`, `scripts/`,
  `agents/`, `rules/`, `skills/`, `output_styles/`, `templates/`, `release/`,
  `src/murmurent/hooks/`, `src/murmurent/mcp/`,
  `src/murmurent/core/harness_*.py`;
- the queue's own code and checks: `src/murmurent/core/issue_queue.py`,
  `queue_gate.py`, `queue_text.py` and `secret_scan.py` there,
  `src/murmurent/commands/queue_cmd.py`, and `install_cmd.py`, which installs
  the hooks;
- the repository's own `needs_person_paths`;
- **any file the branch makes executable**, new or old. A change of that kind
  adds no line, so it would otherwise show as an empty change.

A file that was touched in one commit and put back in a later one still
counts. The comparison ignores capital letters.

**The run fails (result `FAILED`)** when the branch holds any of:

- a symbolic link or a submodule;
- a new file with binary content in any commit, also when a later commit
  removes it or the same bytes were in the branch before under another name;
- a file over 1 MB in any commit;
- a path under the data root, or in a folder named `immutable`,
  `append_only`, `raw` or `refined`;
- a file with a secret-shaped name, such as `.env` or a key file;
- a path that the default branch's `.gitignore` ignores;
- a merge commit;
- a line that silences the secret scan;
- anything the secret scan finds, in an added line or a commit message;
- this computer's home folder, login name, host name, murmurent handle or
  data root, in an added line or a commit message;
- a host name of this computer in the name or address a commit is signed
  with.

A scan that could not finish also fails the run. It never counts as a pass.

The list of paths, the `queue:` settings and the `.gitignore` are read from
the default branch on GitHub, never from the worktree, so a branch cannot
loosen the check that judges it. Only the `.gitignore` at the top of the
repository is used.

In both cases nothing is pushed. The report on the issue gives counts only.
The paths and the findings are printed on your own terminal, and nowhere
else. The work stays in the worktree for a person to look at.

A short login name that is also an ordinary word (`tim`, say) will stop a
branch that uses the word. That is the safe direction; a person then pushes
the branch by hand.

### When only a person can decide, or it cannot be done

```
murmurent queue submit 42 --needs-person "Should missing values be NA or blank?"
murmurent queue submit 42 --failed "The writer has no place for extra columns"
```

Either one posts the question or the reason with the report on the issue,
sets the label `mm-needs-person`, and pushes nothing.

A person answers by **writing the answer into the issue's text** and stamping
the issue ready again. Comments are never given to a session. Before the issue
is picked again on the same computer, remove the old worktree with
`murmurent queue clean 42 --discard`. The earlier work is not carried over:
`--discard` removes commits that were never pushed, so push the old branch by
hand first if you want to keep it.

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

- `Result` is `NEEDS REVIEW`, `NEEDS PERSON` or `FAILED`.
- A value murmurent did not measure reads "not recorded". The tests line is
  what the session said, and is marked so. Nothing here ran the tests.
- There is no "run by" line: the pull request's author is the account that
  ran it.
- Nothing the queue posts carries a murmurent handle, an `@`, a path, a web
  address, a host name, the issue's title or the project's name. On a public
  repository every post is public and notifies everyone who watches it. The
  commits themselves are not a post of the queue: their messages are read for
  secrets and for this computer's names, and are otherwise public as written.
- The free text (`--tests`, `--unsure`, `--needs-person`, `--failed`) is one
  line each, at most 200 characters. It is refused if it holds a path, a web
  address, an `@`, a character a person cannot see, something that looks like
  a secret, or one of this computer's own names. The test is wide on purpose:
  **any slash or backslash** reads as a path, so `3/4 passed` and `and/or`
  are refused (write "3 of 4 passed"), and so does `$HOME` or `~name`; any
  name with a dot and letters after it (`bit.ly`, `results.csv`), a number
  like `10.0.0.1` and `host:8080` read as an address.
- `--json` prints the same fields for a program.

## Reviewing a queued pull request

The reviewer is a different person from the member whose session did the
work.

1. Read the design note at the top of the description. If the first commit
   had no body, the description says there is no design note. Ask for one.
2. Read the report. Check that the stamped text is unchanged, and how many
   test files were changed or deleted.
3. Ask the [inspector](agents.md#inspector) to test the change, as
   [Code work](code_work.md) describes for all shared code.
4. Mark the pull request ready and merge it, or send it back.

The pull request says `Refs #42`, which links the issue without closing it.
Close the issue yourself when the work is merged.

## Cleaning up

```
murmurent queue clean 42
```

This removes the issue's worktree and its local branch. It refuses while the
issue is still claimed on this computer, and while the worktree holds changes
that were never committed or commits that were never pushed. `--discard`
removes them anyway.

## The record on your computer

Each picked issue leaves a small file at
`~/.murmurent/queue/<repository>-<hash of its path>/<issue>.json`, readable by
you alone: the claim, the branch, the worktree, the commit it started from,
and after `submit` the report. `murmurent queue show 42` prints it. `submit`
needs it, so an issue is submitted from the computer and the clone that
picked it.

## The guard hook

`murmurent install --hooks` installs a guard that refuses two things inside a
Claude Code session:

- a Bash command that would run `murmurent queue ready`. Marking an issue
  ready is a person's act;
- any Bash command, Write or Edit whose text holds the queue's marker written
  out (the word murmurent-queue joined to a colon), so that a session does
  not write a stamp, a claim or a result by hand.

A session that is refused stops and tells you. It does not try another way.

**How the hook reads a command.** It reads the command the way a shell does,
once, from left to right. It drops comments, sets quoted text apart from the
rest, and splits the rest into simple commands (at `;`, `&&`, `|`, a new line,
a bracket) and each simple command into words. It then looks for the three
words in order among the words of one simple command. Options (words that
begin with a dash) may stand between them. A word spelt with quote marks or a
backslash inside it (`'ready'`, `re\ady`) is the same word.

The hook also reads, as commands of their own:

- whatever stands inside `$( )` or back quotes, also inside double quotes or
  a here-document (text handed to a command between `<<EOF` and `EOF`),
  because a shell runs it wherever it stands;
- quoted text that is handed to a **runner**, a program that runs the text it
  is given. The runners the hook knows are kept in one list in
  `src/murmurent/hooks/watch_approval_guard.py`: a shell (`sh`, `bash`, `zsh`,
  `fish` and others, by name or by path, also behind `env` or `sudo`);
  `eval`, `source` and `.`; `ssh`, `su`, `sg`, `script`, `expect`, `tmux`,
  `screen`, `watch`, `at`, `parallel`, `flock`, `alias`, `trap`; a language
  given code on the command line (`python -c`, `perl -e`, `node -e`,
  `Rscript -e`, `R -e`) or left to read its code (`python -`, a
  here-document); `env -S` and `sudo -s`; a git alias, `git rebase --exec`,
  `git bisect run`, `git submodule foreach`;
- a here-document or a here-string (`<<<`) that a runner reads;
- everything in front of a pipe into a runner, back to the start of the
  command, because what is piped may have been put in a variable or a
  function on an earlier line. Output sent into a runner through `>( )`, as
  in `tee >(bash)`, counts as such a pipe.

A runner is found behind a word that only starts another command: `nice`,
`timeout 60`, `stdbuf -oL`, `setsid`, `nohup`, `sudo`, `env` and the like,
with the word's own options and its number. The list of those words is the
one the data guards use (`_WRAPPERS` in `src/murmurent/hooks/_shell.py`), and
a test fails when the two lists differ.

In code that something runs, the hook also refuses the program's name
followed, anywhere later, by the other two words side by side. That is how
code names them when it calls murmurent's own entry point with a list of
words (`cli(['queue', 'ready', '42'])`).

Inside `${ }` a blank ends no word and a `#` begins no comment, and `$"..."`
is read as `"..."`, as a shell reads them.

**What is allowed.** A quoted sentence that only mentions the ready command,
in a command that runs none of its text: a commit message, a search pattern,
a line of an issue comment. This includes the form Claude Code itself writes
for a commit message, `git commit -m "$(cat <<'EOF' ... EOF)"`, also when the
message quotes the command or holds an apostrophe; a search through
`find ... -exec grep`; a search whose results go on to `xargs`, `grep` or
`python -c`; and a line that mentions the command in one simple command and
uses `ssh`, `tmux` or `python -c` in another.

**Mentions that are refused**, because the hook cannot tell them from a
command without more than a reading of text. Each is the safe direction:

- the words with no quote marks round them (`echo murmurent queue ready`);
- a mention inside the text a runner is handed
  (`ssh server 'git log --grep "..."'`, `bash -c '...'`);
- a mention anywhere in a command line that later pipes into a shell, or
  sends output into one through `>( )`;
- inside text a runner is handed, the program's name with the other two
  words side by side anywhere after it, even with other words between;
- a mention in a here-document that a shell or a bare `python` reads;
- a mention in the same simple command as a word that is a runner's name,
  unless the command is one that never runs its arguments (`git`, `gh`,
  `grep`, `rg`, `echo`, `printf`, `cat`, `sed`, `awk` and a few more);
- a mention inside back quotes within double quotes, which a shell does run;
- a mention after a quote mark that is never closed;
- a mention in a command line whose commands sit inside one another more
  than 40 deep, or in one so full of runners inside runners that its text
  would have to be read many times over;
- a quoted mention that comes after about 40 lines which each pipe into
  `ssh`, `bash` or `python`. Every such pipe makes the hook read again what
  stands before it, and past a set amount of reading it refuses. Split a
  script that long into two commands;
- `env -u bash git commit -m "<a mention>"` and the like, where the value of
  an option is itself a runner's name. The hook does not know which options
  take a value, so it takes the word `bash` for the command.

To write such text, use the Write tool, or put the sentence in quotes in a
command of its own.

**The queue's part of the hook always answers, and quickly.** The hook runs
before every Bash, Write and Edit call, and a call it does not answer is
refused. The queue's reading is one pass whose time grows in step with the
length of the command, and the queue's part holds no pattern that can be
matched in more than one way. A test builds several thousand awkward commands
and requires each answer in a fraction of a second. This is claimed for the
queue's part only. The older part of the same hook, which guards the watch
profiles, has a pattern that takes seconds on a command of 25,000 characters
that names a profile; it was there before the queue and is not changed here.

### What the guard hook does not stop

The hook reads the text of a tool call. It stops a mistake. **A session that
sets out to forge a stamp can**, and nothing that reads text will change
that:

- A command can be spelt so that its text does not hold the three words:
  through a variable (`$M queue ready`, or `eval "$x"` after `x=...`), a
  pattern the shell fills in (`rea{d,}y`), words joined inside inline code
  (`'re' + 'ady'`), an encoding, or words handed over in pieces
  (`echo ready | xargs murmurent queue`).
- Code can call murmurent's own entry point in ways no reading of text
  settles: the two words built in a variable, taken from a file, or passed
  to a function of the queue by another name. The plain form, the program's
  name and then the two words side by side in a list, is refused.
- A program can be written to a file and then run. The hook does not read
  files.
- A program that is not on the runner list can run text in its own way:
  `awk` with `system()`, `sed` with its `e` command, `make`, an editor's
  command option, a git setting that names a program.
- The marker can be put together from two pieces: by the shell, by an escape
  in a JSON file, or by two edits of the same file.
- A comment posted through a connector's own tool (a GitHub connector, say) is
  not seen at all. The hook is installed for Bash, Write and Edit.
- The hook does not see what a program does once a session has started it.

Two forms a session would write with no ill intent used to pass, and were
found by the inspector and closed: the command between two comment lines
that each hold an apostrophe (`# don't forget`, the command, `# that's all`),
and the command inside `"$( ... )"` with several words in front of it, as in
`out="$(cd repo && ... murmurent queue ready 42)"`. A word spelt with a pair
of empty quote marks or a backslash inside it used to pass too, and is now
read as the same word.

The wall is the review rule on the default branch: whatever a session
stamps, picks and pushes still arrives as a draft pull request that a
different person must approve. The step that would close the forged stamp
itself is to sign each stamp with the member's murmurent identity key, so
that a stamp is checked against a key the session does not hold. That is not
built.

## Known limits

- `list` does not find an unlabelled issue whose last queue comment is older
  than 30 days, unless this computer picked it (see "Seeing the queue").
- The free-text test refuses ordinary phrases that hold a slash or a dotted
  name. That is the safe direction.
- The hidden-text marks and the list of links follow the common ways GitHub
  hides or links text. They are an aid to the person reading, not a proof
  that nothing is hidden; the fingerprint covers every character either way.
- The names on the commits are shown and agreed to, not checked against any
  list. A session can pass `--yes-names` itself; the brief tells it not to,
  and the names are in the `--dry-run` for you to read first.
- The queue works only in a clone whose `origin` is one of GitHub's own four
  address forms (see "Finishing"). A clone that reaches GitHub through a
  short name from your ssh settings, or with a user name in an https
  address, has to be given one of those addresses first.
- A project record may give a repository's address in an older form (a user
  name in front, `http://`, no scheme) or as a person pasted it (see "Before
  you start"); those count as listing the repository. A record whose address
  cannot be read at all, and which ends in this repository's name or its
  folder's, stops the queue with the project's name, because the project may
  be protected. Write the address in the record in the first form above. An
  address on another computer that does not end in the repository's name is
  taken for another repository.
- A key that your git settings choose only for clones under one folder
  (`includeIf "gitdir:..."`) is not used by the queue (see "Finishing").
- `GIT_SSH_COMMAND` in your shell is not used by the queue. Put the command
  in your own git settings (`git config --global core.sshCommand ...`).
- A pull request made by the queue holds Git LFS pointer files with no
  content behind them (see "Finishing"). A pre-push hook of your own does
  not run for the queue's push either.
- The fetch does not move `origin/<default branch>` in your clone.
- The push is made from a new repository that borrows the clone's commits.
  This was tried with an ordinary clone, a shallow one (`--depth`) and one
  that holds only part of the files (`--filter`), and each pushed.
- **What is still taken from the clone or from your shell** by the queue's
  git commands, because git offers no way to ignore a clone's settings and
  the queue switches off only the list in "Finishing": a password helper
  (`credential.helper`) and a program that asks for a password
  (`core.askPass`, `GIT_ASKPASS`); a proxy and the other `http.` settings,
  `http.sslVerify` and `GIT_SSL_CAINFO` among them; a program the clone
  names to convert a kind of file when it is checked out; a rule that
  rewrites an address (read and checked, as above); the place of your own
  settings file (`GIT_CONFIG_GLOBAL`); and any setting a later version of
  git adds. Each runs or applies only if someone wrote it into the clone's
  settings or the shell, and a session that can do that can already run a
  program as you. What is pushed and where it goes do not depend on any of
  them.
- The route over https has not been tried against a real server, only the
  route over ssh against a stand-in. Every write to GitHub has so far been
  tried only against a stand-in.

## What is not built yet

- A skill that takes an issue and works it without being told each step.
- `murmurent queue play`, which would start sessions without a person, with
  no means to push or to talk to GitHub. It has its own plan and audit to
  come.
- Limits on how much a run may use, and the `STOPPED AT LIMIT` result.
- Running on a timer.
- A play button that starts work. The button on the dashboard is the
  queue's switch and starts nothing (see "On the dashboard").
- Listing across repositories, and assigning the issue to the member's
  account.

## The commands

| Command | What it does |
|---|---|
| `murmurent queue status [path]` | `RUN` or `STOP`, and every reason. Exits 0 or 1. |
| `murmurent queue on` / `off` | Writes the switch into `.murmurent.yaml`; `on` also creates the labels. |
| `murmurent queue list [--json]` | The queue, by state. Reads only. |
| `murmurent queue ready <issue>... [--long]` | A person marks issues ready. Terminal only. |
| `murmurent queue show <issue> [--json]` | One issue's state, and its report if this computer picked it. |
| `murmurent queue pick <issue> [--lease 4h]` | Claims the issue, makes the worktree, prints the brief. |
| `murmurent queue renew <issue> [--lease 4h]` | Holds the issue longer. |
| `murmurent queue release <issue>` | Gives the issue back at once. |
| `murmurent queue submit <issue> [--tests "..."] [--unsure "..."] [--needs-person "..."] [--failed "..."] [--dry-run] [--yes-names] [--json]` | The push check, your yes to the names on the commits, the push, the draft pull request, the report. Exits 1 when the check stops the branch or the names are not agreed to. |
| `murmurent queue clean <issue> [--discard]` | Removes the worktree and the local branch. |
