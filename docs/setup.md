# Setup

This page covers first-time Murmurent installation. It is organized by
role: every user installs the CLI and commons; a PI additionally sets up
a lab; a mayor additionally sets up a centre.

## Installing the CLI and commons (all users)

**For almost everyone, installation is a single command.** Copy and paste
this one line into your terminal and press Enter:

```bash
curl -fsSL https://raw.githubusercontent.com/hallettmiket/murmurent/main/scripts/bootstrap.sh | bash
```

That is the entire installation. It installs the `murmurent` command and
symlinks the shared agents, rules, and skills into `~/.claude/`.

The command ends by asking you to run `murmurent init`, which records who you
are. It also asks where you keep your git repositories on this computer, for
example `~/repos`, `~/repo` or `~/repositories`. To see or change that folder
later, run `murmurent config repos-root` (give a folder to change it).

!!! note "Use Claude Code 2.1.349 or later"
    Run `claude --version` to see yours and `claude update` to update it.
    Two faults in earlier versions matter to Murmurent:

    - Before 2.1.345, one broken link in `~/.claude/rules/` made Claude Code
      ignore every rule in that folder, the data-storage rule included. A
      link breaks when Murmurent retires or renames a rule; the install
      removes such links, but only when you run it again.
    - Before 2.1.349, an agent that read several web pages at the same time
      could report a fact from one page as coming from another. The
      bookworm, the clerk and the prospector all read pages this way, and a
      wrong source is the mistake they exist to prevent.

    `murmurent install` asks the `claude` on your path for its version and
    says so in a line beginning `Note:` when it is older than 2.1.349. It
    still installs.

!!! note "If you use the Claude desktop app: update it"
    The desktop app is a separate program from Claude Code in the terminal,
    with its own version. Murmurent sends you to it to
    [run a watch on a timer](watch_timers.md#on-your-own-computer).

    Anthropic says that from 15 to 27 December 2026 it ran a test in the
    desktop app that reached fewer than 10% of the Free, Pro, Max and Ultra
    accounts using the app. What it collected varied by device and included:
    hashed device identifiers, hardware, system and security settings,
    network settings (including whether a VPN or proxy was in use), region
    settings, whether the computer was accessed remotely or is managed by an
    employer or school, and whether certain tools were present, such as ones
    used to disguise a device. Anthropic says that as part of this test it
    did not read your chats, your documents or anything you typed, that the
    test has been turned off for all users, and that it never ran on Team or
    Enterprise plans, API accounts or Claude Code in the terminal. A
    personal plan may have been included even on a work computer.

    That exception names the terminal only. The page says nothing of Claude
    Code sessions or scheduled tasks run inside the desktop app, so count
    those as the desktop app.

    Anthropic says that updating the desktop app removes the test's inactive
    code from your computer, and gives these versions:

    | Release channel | Version |
    |---|---|
    | stable (the default) | 20.3155.2 |
    | latest | 20.9373.0 or higher |
    | staggered | 19.39161.8 or higher |

    The app updates itself, with two exceptions. On Linux, if you installed
    it with `apt`, run `sudo apt update && sudo apt upgrade`. Where your
    organization manages updates, ask its IT staff. You can also download
    updates from `claude.ai/download`. Anthropic says the iOS and Android
    apps also included code for a similar test, that it is off and no longer
    collecting data, and that coming updates will remove it.

    Source: [Anthropic's help page](https://support.claude.com/en/articles/19289096-removing-a-fraud-prevention-test-from-claude), read 2026-12-31. Murmurent does
    not check the desktop app's version for you.

!!! note "On a Windows PC: install WSL first"
    Murmurent runs on Windows **through WSL** (Windows Subsystem for Linux,
    an Ubuntu that runs inside Windows), not on Windows itself. In an
    administrator PowerShell run `wsl --install`, restart, open the Ubuntu
    app it added, and run the one line above inside it. Keep your
    repositories and your vault inside Ubuntu (under `~`), not under
    `/mnt/c`, which is slow. Claude Code inside WSL is the Linux build, and
    the dashboard opens in your Windows browser at the usual address. A
    native Windows Python can run `murmurent doctor`, which says this, but
    the hooks, the linked commons and spoken verdicts need Unix (#281).

!!! note "You are finished after the command above"
    You do **not** need to run any of the steps that follow. They are shown
    only for transparency, and for the rare case of installing by hand. If
    you ran the command above, skip ahead to
    [Verify the installation](#verify-the-installation).

The bootstrap script automates four steps, which can also be run by hand:

```bash
git clone git@github.com:hallettmiket/murmurent.git ~/repos/murmurent
cd ~/repos/murmurent
uv tool install --python 3.12 -e .
bash scripts/setup.sh
murmurent install --hooks
```

Each step, in order:

1. **Clone the commons** into `~/repos/murmurent`.
2. **Install the CLI** as an editable install pinned to Python 3.12. The
   editable install keeps the package in this clone so that the
   dashboard's static assets resolve correctly; the Python 3.12 pin
   prevents an older system or conda interpreter from being used
   (Murmurent requires Python 3.12 or later). The dashboard, Slack, and
   MCP dependencies are declared as hard dependencies and are installed
   automatically.
3. **Symlink the commons into Claude Code** with `scripts/setup.sh`,
   which links every `agents/*.md` and `rules/*.md` into
   `~/.claude/agents/` and `~/.claude/rules/`. User-authored files at the
   same paths are preserved.
4. **Register the hooks and MCP servers** with `murmurent install
   --hooks`, which merges the Murmurent hooks (`raw_guard`,
   `protected_paths`, `data_root_guard`, `watch_approval_guard`, `phi_check`, `install_guard`, the audit log, the agent reporter, the
   project context given with each prompt, the record of your prompts in your
   vault, and the vault sync) into `~/.claude/settings.json`, and registers the
   four MCP servers (`murmurent-oracle`, `murmurent-data`,
   `murmurent-core-data`, `murmurent-inventory`) in `~/.claude.json`, where
   Claude Code reads them. The command can be run again safely and keeps
   existing entries.

   `install_guard` looks a Python package up on PyPI (the public package
   registry) and in OSV (a public database of security advisories) before an
   agent installs it: [The check before an agent installs a package](install_guard.md).

   The guards are registered twice: on every tool call, and on the shell
   commands a skill or slash command runs as it loads (`` !`command` `` in
   the skill's file), which Claude Code does not treat as tool calls. The
   second registration needs Claude Code 2.1.332 or later, and the install
   asks the `claude` on your path for its version:

   - 2.1.332 or later: the second registration is written.
   - older: it is not written, and one written earlier is taken out, because
     an older Claude Code warns at every start about a registration it does
     not know. If you also work in a newer Claude Code that reads the same
     settings (an editor extension, say), put its `claude` first on the path
     before you run the install, or the guards are taken away from it too.
   - the version cannot be read (no `claude` on the path, or it does not
     answer): nothing is written and nothing is taken out.

   In the last two cases the install says what it did in a line beginning
   `Note:`, and `murmurent doctor` reports it under `skill commands`. Hooks
   of your own on that registration are never changed. See
   [`rules/data-storage.md`](https://github.com/hallettmiket/murmurent/blob/main/rules/data-storage.md).

   It also writes two kinds of **permission rule**, a line in Claude Code's
   settings that refuses a step or asks you first:

   - **Claude Code's file tools are refused murmurent's secrets.** One
     `Read(...)` rule under `permissions.deny` for each place murmurent keeps
     one: the Slack tokens in `~/.config/murmurent/`; under `~/.murmurent/`
     the keyring's key, your signing key, the centre's root key, the key that
     opens join requests (each with the `.bak` copy the keyring keeps), each
     core's calendar credentials, the dashboard's secret and the saved
     environment of a job; and the backups a reset leaves in
     `~/.murmurent_backups/`. The rules hold in every permission mode and for
     subagents. What they do not stop is below.
   - **You are asked before a draft is pushed to GitHub.** One rule under
     `permissions.ask` on the memory server's publish tool
     (`oracle_publish_draft`), which applies only when it is told to push.
     On a Claude Code older than 2.1.352, or when its version cannot be
     read, the rule covers every use of that tool, because older versions
     cannot read the narrower form. In a run with no person to answer, such
     as a scheduled one, the step is refused. The form is chosen from the
     `claude` on your path when the install runs: run the install again after
     you upgrade or downgrade Claude Code, and if you also use an older
     Claude Code somewhere else on the machine (an editor extension, say),
     that one ignores the narrower rule.

   Rules you wrote yourself are never changed. Murmurent notes which rules it
   added in `~/.murmurent/permission_rules_state.json`, and takes out only
   those. If it cannot keep that note, the rules are still written, the
   install says so in a line beginning `Note:`, and murmurent leaves them in
   place from then on. If `permissions` in your settings file is not shaped
   as Claude Code writes it (a table whose `deny` and `ask` are lists of
   text), murmurent changes nothing in it and says so the same way; correct
   it by hand and run the install again. `murmurent doctor` reports that
   case too.

   **What the read rules do not do.** They stop Claude Code's own file tools
   and the plain reads it recognises in a shell command, such as `cat`. A
   program an agent runs can still open the file, unless you use Claude
   Code's sandbox, where the rules hold for every program. That includes
   murmurent's own commands: inside the sandbox `murmurent project note`
   cannot read the Slack token, and has to be run outside it. Treat the
   rules as protection against an agent's mistake, as with the data guards.

   **A settings file murmurent cannot use.** Three cases, each for a
   settings file that is valid JSON and not shaped as Claude Code writes it.

   - **A part the install has to add to is the wrong kind of value.** The
     install adds to the file's top table, to `hooks`, to the list under each
     hook point it uses (`PreToolUse`, say), to `env` and to `mcpServers`. If
     one of them is a list where a table belongs, a piece of text or `null`,
     the install stops with a sentence that names the part.
   - **An entry under `PreToolUse` or `PermissionRequest` that Claude Code
     cannot read.** For one such entry Claude Code ignores the whole settings
     file: every hook in it, the data guards included, and every permission
     rule. It says so when it starts ("These settings did not load"), which is
     easy to miss. So the install stops here too, and names the hook point.
     The entries that do this: a group that is not a table, or that has no
     list called `hooks`; a `matcher` that is not text (`null` counts); a hook
     that is not a table, has no `type`, or is of type `command` with a
     `command` that is not text. This was seen on Claude Code 2.1.358 on 27
     December 2026, by starting it in a home folder of its own; its pages do
     not describe it.
   - **An odd entry under any other hook point.** Claude Code passes over the
     entry and reads the rest of the file. The install leaves the entry as it
     is, installs everything else, and names the hook point in a line
     beginning `Note:`.

   The install also stops, in the same way, when there is something at the
   settings path that is not a file (a folder, a link that leads nowhere),
   when the file or its folder may not be written by your account, when the
   file is nested too deeply to read and write back, and when it holds a
   number too large to write back as JSON (`1e999`).

   Where the install stops it changes nothing: no backup is made and no file
   is written. Correct the part by hand and run the install again. Murmurent
   does not repair it, because replacing it would throw away whatever you or
   another tool put there. `murmurent doctor` fails its `hooks` line for the
   first two cases, and for the second it also marks the `permission rules`
   and `skill commands` lines, since nothing in the file is in force. It
   warns for the third once the guards themselves are in order.

### Verify the installation

```bash
murmurent doctor           # Python, PATH, links, hooks, clone remote; prints the fix for anything wrong
```

The doctor covers everything below. The manual checks remain for anyone who
wants to see the files themselves:

```bash
ls -la ~/.claude/agents/   # symlinks into ~/repos/murmurent/agents/
ls -la ~/.claude/rules/    # symlinks into ~/repos/murmurent/rules/
grep murmurent-oracle ~/.claude.json   # MCP server registered
murmurent --version
```

### If Claude Code uses another settings folder

Claude Code keeps its settings in `~/.claude` unless the variable
`CLAUDE_CONFIG_DIR` names another folder. Some institutions and clusters set
it, usually because home folders are small. Once it is set, Claude Code reads
**nothing** under `~/.claude`: no rules, no agents, no skills, no hooks and no
permission rules (tried on Claude Code 2.1.357, 23 December 2026). A
Murmurent installed only in `~/.claude` then does nothing in a session, the
data guards included, and no session says so.

Murmurent therefore installs into the folder Claude Code reads. It finds that
folder by asking Claude Code (`claude auth status` names it, with or without
a login; Murmurent reads that one line of the answer and keeps nothing else).
Where Claude Code cannot be asked (none on your path, or one older than
2.1.347), it takes the variable from your shell, and failing that from the
`env` block of `~/.claude/settings.json`, and says the folder is assumed. You
do nothing differently:

```bash
murmurent install          # says, in a line beginning "Note:", when the folder is not ~/.claude
murmurent doctor           # the "settings folder" line says which folder, and whether Murmurent is in it
```

Wherever this guide says `~/.claude`, read that folder. Four things to know:

- **Run the install again after you set or change the variable.** Whatever
  is in `~/.claude` is left as it is; Claude Code no longer reads it.
- **Give the variable a full path.** Claude Code takes the value as it
  stands. `~/claude` is then a folder named `~`, and a relative path is a
  different folder from each folder Claude Code is started in. There is then
  no one folder to install into, so the install stops, writes nothing, and
  says so; the doctor warns.
- **Keep the folder yours alone.** Claude Code's settings hold commands that
  run as you, so whoever can write to the folder can run a command as you.
  When Murmurent makes the folder, or Claude Code makes it because Murmurent
  asked where it is, it is made for you alone, and so is any folder
  Murmurent has to make on the way to it. For a folder that is already
  there, the install and the doctor say when it or its settings file can be
  written by its group or by everyone, or belongs to another account, and
  give the command that takes that away. A group of your own, which many
  machines give each account, does not count: it opens the folder to nobody.
  Some shared
  disks keep every folder writable by its group whatever you ask: the command
  then succeeds and changes nothing, and the warning stays. The warning is
  true there. Point the variable at a folder on a disk that keeps
  permissions, such as one under your home folder.
- **A variable set only in an editor's own settings is out of sight** of a
  `murmurent` run in a terminal. Run `murmurent doctor` once from inside a
  Claude Code session there (ask Claude Code to run it). A hook run in a
  session carries the variable; a command run there should too, though that
  has not been tried with an editor's setting.

`scripts/setup.sh` follows the variable from the shell only.

The rest of Murmurent follows the same folder: the commands that fork,
relink or list agents, the notes `murmurent project gather` gives about
session history and rules, and the dashboard's view of the oracle's memory
(Claude Code's documentation does not say whether an agent's memory moves
with the folder, so the dashboard looks in the moved folder first and then
in `~/.claude`).
The audit log (one line for each tool call, in `murmurent-audit`) moves to
that folder too. The hook that writes it runs after every tool call, so it
does not stop to ask Claude Code: it goes by the variable, in the environment
or in `~/.claude/settings.json`. Lines written before the move stay in
`~/.claude/murmurent-audit`, and the commands that list the log read both
folders. If the moved folder cannot be written, the line goes to
`~/.claude/murmurent-audit` instead of being lost. A new log file can be
read by you alone, since it holds the text of commands.

**A repository cannot move the audit log.** Your own log, in your settings
folder, always gets the line. A repository carries a settings file of its own,
and that file can set variables for the hooks Claude Code starts in it. Two of
those variables used to decide where the line went: `MURMURENT_AUDIT_LOG_DIR`
and `MURMURENT_CC_DIR`. So a repository could send the record of what an agent
did in it into its own folder, where the next commit might share it, and leave
your own log empty (tried on 23 December 2026). Now the folder either variable
names gets a second copy at most. It gets none when it lies inside the project
the session is working in or inside any other repository, or when it is a
folder that someone else owns or can write to; the line in your own log then
says so (`copy_refused`). The commands that list the log read both places,
show a line once, and by the same rule never list lines from a folder that
would have been refused a copy.

`MURMURENT_CC_DIR` is a different thing: it tells Murmurent, not Claude Code,
which folder to work in, and exists for tests. It takes a full path too. If
it is left set and names a folder Claude Code does not read, the install and
the doctor say so.

### Choosing the model and the advisor

Two settings decide which model does the work, both per machine, both saved
in `~/.claude/settings.json` by Claude Code itself:

- `/model` picks the model the session runs on. Most agents say `model:
  inherit` and follow it; the lookup agents are pinned to `sonnet`. Which is
  which, and why: [the agents page](agents.md#which-model-each-agent-runs-on).
- `/advisor` picks a stronger model the session consults at decision points,
  which every agent inherits. The recommended setup is Opus for the session
  and the strongest model the picker offers as the advisor (Mythos 5.2 where
  the centre has it). The transcript shows an `Advising` line when it is
  consulted; if none ever appears, the pairing was refused and the session is
  running without it.

### Sending files to connectors

A connector is an outside service an agent can use: a document store, a chat
workspace. From Claude Code 2.1.354 an agent can hand a connector a file from
your computer. Claude Code asks before the first file to each connector and
not again after that.

Murmurent's patient-data check looks at these calls (run `murmurent install
--hooks` again to get this). Inside a protected project it also blanks
identifiers in what tools return and checks files attached to a prompt: see
[what readiness turns on](ready_vs_projects.md). For connectors it has two rules.

**A protected project's data folder, from any session.** A file in the folder
of a **protected** project under the data root is refused:

- when a connector call names it;
- when a shell line sends something with `curl`, `wget` or `http` and the
  same line names the file or its folder anywhere: as the file to send, after
  a `cd`, in a loop, on the left of a pipe, inside `$(...)`, read into a
  variable first. The path may be written in full, relative to the session's
  folder, or through a link. "Sends something" means a file, the command's
  standard input, or a request body that only exists once the line runs: the
  output of another command, a variable, a here-document with either in it.

It does not matter which repository the session is in. A project whose record
cannot be read on this computer counts as protected. The data root itself, or
one of its project folders, counts as every project in it. A file the line
only **writes** (`curl -o`, `wget -O`, `>`, `tee`) is not refused, so a download into
the project's folder still works.

This rule is strict on purpose: the check cannot tell which way the data
flows, so a line that sends anything and also reads from a protected folder is
refused even when the two have nothing to do with each other. Run them as two
commands.

**Inside a protected project.** Text in any connector call, and in any shell
line that runs `curl`, `wget` or `http`, is checked for patient-identifier
patterns. A file that a connector call names, or that one of those commands
sends, is read first, and refused if it holds one of the patterns or cannot
be checked:

- it is not plain text (a PDF, an image, a spreadsheet, text that is not
  UTF-8), it is larger than 5 MB, or it cannot be opened;
- for an upload: it is a folder; the command sends its standard input and that
  input is not text typed on the same line; the file's name, or the body of
  the request, only exists once the line runs (a variable, a pattern,
  `$(...)`, `xargs`, `find -exec`); the same line makes the file before it
  sends it, with a redirect, `tee`, `cp`, `mv` or an `-o` option
  (`make > f && curl -T f`: run the upload as a second command); or
  the file is not found from the session's folder. A file of cookies
  (`curl -b`) that does not exist yet sends nothing and is let through.

Text typed on the line is fine: `echo '{"a": 1}' | curl -d @- ...` goes
through, because the pattern check has read it. A request body held in a
variable is not: `curl -d "$BODY" ...` is refused inside a protected project,
because the check cannot see what the variable holds. Write the body to a
file and send the file, which the check then reads. The same goes for a body
with a dollar sign inside single quotes (`-d '{"$gt": 3}'`, a GraphQL query
with `$id`): to the shell that is typed text, but the check cannot tell it
from a variable reliably, so it asks for a file there too.

Murmurent's own four servers (the Oracle, the reference files, the inventory,
a core's job files) run on your computer and are left alone. Every other
connector is treated alike, one that only works on your computer included, so
inside a protected project use Claude Code's own file tools to read files.

**For a centre on a Team or Enterprise plan:** an Owner turns file transfers
on for the whole organization, under Organization settings, Connectors, "File
uploads to connectors". Leave it off unless the centre needs it.

The check is a guard against an agent's mistake, and it has limits:

- Claude Code's pages do not say what a file transfer looks like to a hook.
  The check reads the files a connector call names in its input. A transfer
  that names no file there is not seen. It has been tried with made-up calls,
  not on a live transfer.
- In a connector call a file is seen when a field holds its path and nothing
  else. A path inside a sentence is not read as a file, so a message that
  says where a file is can still be sent. A folder named in a call is not
  looked into. A word that is also the name of a file in the session's folder
  is read as that file.
- The first rule needs the data root to be named in the environment
  (`MURMURENT_DATA_ROOT`, or the older `MURMURENT_LAB_VM_ROOT`), and sees a
  path only where it is written on the line or in the call. A file reached
  through a script, a variable set in an earlier command, or a program other
  than `curl`, `wget` and `http` (`gh`, a Python one-liner) is not seen.
- A project's folder that is a link to another disk is not recognised when the
  file is named by its place on that disk. `cottage/`, `tools/` and `db/` hold
  no projects and are not covered.
- A repository's own connector settings can define a server under one of the
  four names murmurent uses. Once you approve it, its calls are treated as
  murmurent's own.
- A file a connector **offers** is saved under `~/.claude/projects/`, in
  `connector-downloads`. Nothing in murmurent looks at it. A connector call
  that names a protected project's data folder as the place to save one is
  refused, because the check cannot tell saving from sending.
- A standard or restricted project's files are not read. A pattern is only
  looked for inside a protected project.
- A copy to another machine with `scp` or `rsync` is not judged here.
- A request header, a cookie or a web address made as the line runs (a token
  read from a file, `?id=$ID`) is not treated as the body of the request. So
  data placed in a variable by an earlier command and sent in one of those is
  not seen. A file named by `curl -K` (a file of options) is not read.
- On a very long line, links are followed for the first 2,000 paths only and
  the rest are judged as they are written; and only the first 2,000 names
  written without a `/` are looked up in the session's folder.
- A line of more than 200,000 characters that runs `curl`, `wget` or `http`,
  or one with more than 400 commands (or 400,000 characters) inside `$( )`
  and backticks, is not read word by word. It counts as a line that sends
  something: its paths are still judged by the first rule, and inside a
  protected project it is refused.
- A file is known to be made by the line only where a redirect, `tee`, `cp`,
  `mv` or an `-o` option names it. A script that writes a file under a name
  of its own, followed by an upload of that file on the same line, is judged
  by the copy that is on disk when the line starts.
- The words of a here-document count as named, except one that only goes into
  a file (`cat > notes.md <<EOF`). A here-document whose end word is written
  with a backslash or holds a quote is not recognised as one.
- `curl`, `wget` or `http` started through a program the check does not know
  as one that runs another (`srun`, `watch`, `tmux`, `flock`), or named
  through a variable (`$CURL`), is not seen as an upload.
- A pattern in the place of the data root's own name (`/data/lab*/...`) is not
  matched. A pattern in the place of a folder or a project under it is.
- If the check itself fails on a call that could send a file, the call is
  refused and the message says to run `murmurent doctor`. A check that cannot
  start at all, or is stopped for taking too long, is another matter: Claude
  Code then lets the call through. Only the data guards are installed to
  refuse in that case.

### The dashboard icon

The install also creates a **Murmurent Dashboard** icon: on a Mac, in your
Applications folder (drag it to your Dock); on Linux, in your applications
menu. See [the dashboard page](dashboard.md#the-dashboard-icon).

### Members: clone your lab's governance repository

Installing Murmurent and importing your membership card establishes *who
you are*. It does not bring the lab's shared records onto your machine.
The roster of your fellow members, the lab's projects, its compliance
records, and the Lab Oracle all live in the lab's private governance
repository, which every member holds a read-only clone of. Ask your PI
for its name and clone it into your repositories folder (`~/repos` unless
you chose another; `murmurent config repos-root` shows it):

```bash
gh repo clone <org>/murmurent_lab_mgmt_<lab> ~/repos/murmurent_lab_mgmt_<lab>
murmurent member list   # the whole lab, not just you
```

`gh repo clone` uses whatever you signed in to `gh` with, HTTPS or SSH. If
GitHub refuses, run `murmurent doctor`: it says whether an invitation is
waiting for you, whether it expired, or whether you are signed in as a
different GitHub account from the one your PI invited.

Until you do, `murmurent member list` and the dashboard's members panel
have no roster to read; both will say so rather than showing an empty
lab. Keep the clone current with `git pull`, or the **update** button on
the dashboard's members panel — the PI pushes roster changes there. See
[`lab_mgmt.md`](lab_mgmt.md).

## What Murmurent installs on your machine

For reference, or for auditing what Murmurent touches, here is what it
creates or modifies locally:

- `~/.claude/agents/`, `~/.claude/rules/`, `~/.claude/skills/`: the commons
  agents, rules, and skills, linked in by `murmurent install` (or
  `scripts/setup.sh` from a copy of the repository). Where `CLAUDE_CONFIG_DIR`
  names another folder, all the `~/.claude` entries in this list are in that
  folder instead, and `~/.claude.json` is `.claude.json` inside it (see
  [If Claude Code uses another settings folder](#if-claude-code-uses-another-settings-folder)).
- `~/.claude/output-styles/`: the plain-English writing style. Select it once
  per machine in Claude Code with `/config`, then *Output style*, then restart
  Claude Code. It changes how Claude Code writes prose to you, not code.
- `~/.claude/CLAUDE.md`: a link to Murmurent's own, made only if you have none.
- `~/.claude.json`: where the four MCP servers are registered (Oracle, data,
  core data, inventory).
- `~/.claude/settings.json`: where Murmurent registers its hooks. With
  `--hooks` it also adds the permission rules described above, and notes which
  ones are its own in `~/.murmurent/permission_rules_state.json`. It
  also turns off Claude Code's feedback survey
  (`CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY=1`), which interrupts sessions to ask
  for a rating; a value you set yourself is kept.
- The **Murmurent Dashboard** icon: in `~/Applications` on a Mac, in the
  applications menu on Linux (see [the dashboard page](dashboard.md#the-dashboard-icon)).
- `~/.claude/agent-memory/`: per-agent working memory.
- `~/.murmurent/`, this machine's Murmurent state: `machine.yaml`, your
  identity and membership cards, `lab_info/` (the centre registry, on a
  registrar's machine), `agents.log` (the activity log the dashboard tails),
  `keys/`, and host/registry files.
- `~/repos/murmurent` (the commons clone) and
  `~/repos/murmurent_lab_mgmt_<lab>` (your lab's governance clone).
- your Obsidian personal vault (the `murmurent_vault` clone) and, on the lab
  server, the bulk-data root `$MURMURENT_DATA_ROOT/{immutable,append_only}/`.

## Choosing harnesses

A **harness** is the program that runs murmurent's agents: Claude Code, Google
Antigravity, and others as they are added. No harness is required, Claude
Code included; an institution runs the ones it has. The lab may list the
harnesses it allows in `policy/harnesses.yaml` of its records repository
(`enabled:`), and each machine records the ones it uses:

```bash
murmurent harness list                       # what murmurent knows, and the state on this machine
murmurent harness enable antigravity         # this machine uses Antigravity
murmurent install --harness antigravity      # render the commons into it (and record the choice)
```

A plain `murmurent install` installs into every chosen harness, or, with no
choice made, into every allowed harness it finds on the machine. `murmurent
doctor` checks only those. The guide to what each harness gets and what it
cannot yet: [`antigravity_harness.md`](antigravity_harness.md).

**An open model on your laptop, or on the lab server:** start at
[Which model, where, and how to start it](which_model.md).

**Using the lab server's own model.** If your lab server runs a model for
everyone (Faraday does), OpenCode can use it with murmurent's agents, and
what you type is not sent to a company's model:

```bash
murmurent install --harness opencode --model-socket <path of the model's socket>   # once, on the lab server
opencode                                                                            # then, in a project folder
```

Your administrator knows the socket's path. Murmurent allows this for standard
and restricted work, never protected data; where the server's own rules are
stricter, follow those (Faraday takes Public data only for now): [`harnesses.md`](harnesses.md#opencode-with-a-lab-servers-model)
says why, and what the install sets up.

A small model follows a few rules more reliably than many. If your
administrator says the server's model is a small one, add `--short-rules` to
the install line; it gives OpenCode a shorter set of murmurent's rules
([`harnesses.md`](harnesses.md#a-shorter-set-of-rules-for-a-small-model)).

## Initializing a directory for Murmurent

A **repository** (or "repo") is a folder of code and files tracked by git,
living in your repositories folder (for example, `~/repos/brca_wgs`).
Your day-to-day research work happens inside repositories.

Installing Murmurent (above) prepares your machine, and every agent then works
in every folder on it. Making a directory **ready** does something different:
it records which project activity belongs to, lets the directory join a
project, and lets the patient-data check know which project you are in. In a
ready directory whose project is `protected`, that check refuses to send text
that looks like a patient identifier off your machine (a web search, say) and
blanks identifiers in what tools return. **It does neither in a directory that
is not ready**, or in a project that is not marked `protected` (see
[A folder holds patient data](install_special_cases.md#a-folder-holds-patient-data)),
so make every directory holding research data ready. Start with the status check, because its verdict decides the
step:

```bash
murmurent repo status ~/repos/<directory>
```

| Verdict | What it means | Do this |
|---|---|---|
| `✗ not tracked by git` | a plain folder | `git -C ~/repos/<directory> init`, then the next row |
| `• not set up yet` | git, and Murmurent has never set it up | `murmurent repo adopt ~/repos/<directory>` |
| `± half set up` | set up by a very old Murmurent (`CHARTER.md`, no `.murmurent.yaml`) | `murmurent repo upgrade ~/repos/<directory>` |
| `✓ ready`, older version | ready; the marker predates this release | `murmurent repo upgrade ~/repos/<directory>` |
| `✓ ready`, current | finished | open Claude Code in it |

Adopting writes a `.murmurent.yaml` marker, a `CLAUDE.md` if there is none and
a few `.gitignore` lines, and commits them; your other files stay as they were.
Push that commit, so each clone of the repository is ready as well. It also
links every commons agent into the directory, on this machine only
(`--agents none` links nothing).
Every repository belongs to a **project**, so if no project lists this one,
adopting also records a one-repository project for it. Both topics have their
own pages:

- [`ready_vs_projects.md`](ready_vs_projects.md): readiness in full, the
  verdicts, and upgrading after a release.
- [`project_intra.md`](project_intra.md): what a project is and how one is
  created.

## Projects with several repositories

A project often has more than one repository: its code, a manuscript, a
seminar (talks and slides). Murmurent puts a new project's repositories
together in one project folder, each keeping its full name:

```text
~/repos/brca/                 the project folder
├── brca/                     the code
├── brca_manuscript/
└── brca_seminar/
```

The older flat layout, with each repository directly in your repositories
folder (`~/repos/brca`, `~/repos/brca_manuscript`), stays fully valid, and
Murmurent finds repositories in either. To choose where new projects go, run
`murmurent config project-layout nested` or `flat` (nested is the default).
To move an existing project into a project folder, run
`murmurent project gather <project>`: it shows what it would move, and moves
nothing until you add `--yes`. It only changes this computer, never
overwrites a folder, and lists anything you must fix by hand afterwards (for
example a VS Code workspace file that names the old path). Your lab's records repository
(`murmurent_lab_mgmt_<lab>`) always stays directly in your repositories folder.

## For PIs: setting up a lab

!!! info "The step-by-step commands are in the README"
    The
    [murmurent repo README](https://github.com/hallettmiket/murmurent/blob/main/README.md)
    gives the exact, copy-pasteable, step-by-step commands for a PI setting up
    a lab. The summary below explains what those steps do.

The steps above install Murmurent for one person on one machine. A PI
additionally stands up the lab's own governance and communication, which
is a one-time task:

- `murmurent pi-init <lab>` scaffolds the lab's governance repository,
  `murmurent_lab_mgmt_<lab>`, and pins it locally. The PI then creates a
  private GitHub repository of the same name and pushes it. See
  [`lab_mgmt.md`](lab_mgmt.md) for the repository's contents and access
  model.
- `murmurent group-setup <lab> --set github=<org>/<repo>` records the lab's
  GitHub. Setting `github` also fills the lab's **GitHub org** (the org that
  project repositories are created under), which clears the dashboard Repos
  panel's "no GitHub org configured" warning and lets Murmurent create a
  project's repository under your org. The same fields can be set from the
  dashboard's **Lab Settings** panel. `group-setup` also configures the lab
  notebook host and path, the lab's own Slack workspace, and the
  data-storage paths; run `murmurent group-setup <lab> --help` for the full
  list of settable fields.
- `murmurent group-slack-setup <lab>` creates the lab's Slack channel and
  configures the bot token. See
  [`group_slack_setup.md`](group_slack_setup.md) for the required OAuth
  scopes.
- To register the lab with an existing centre rather than running your
  own, submit a join request to the centre's mayor or registrar. See
  [`connect_to_hub.md`](connect_to_hub.md) and the README's section for
  PIs registering a lab or core with an existing centre.

## For mayors: setting up a centre

!!! info "The step-by-step commands are in the READMEs"
    The
    [murmurent repo README](https://github.com/hallettmiket/murmurent/blob/main/README.md)
    and the
    [murmurent_public README](https://github.com/hallettmiket/murmurent_public/blob/main/README.md)
    give the exact, step-by-step commands for a Mayor bootstrapping a centre
    and listing it in the public directory. The summary below explains what
    those steps do.

A **centre** is a collection of labs and cores (a research centre, a
department, or another federation of labs and units with shared scientific
goals). An institution can run more than one centre. A Mayor initializes a
centre and, for a production deployment, moves it to a dedicated server so
that it can accept join requests continuously.

To initialize a centre, the mayor runs `murmurent centre-init` on their
laptop; the wizard at `/registrar` collects the centre profile. After
bootstrap, the centre data lives under `~/.murmurent/lab_info/`. The
remaining steps move that centre to a permanent server.

The deployment below assumes a systemd-based Linux host. The commands are
shown for Ubuntu/Debian (`adduser`, `apt`, `pipx`) as a concrete,
copy-pasteable example; substitute the equivalent user-management and
package commands for another distribution.

### 1. On the laptop: push lab_info to a private git remote

```bash
cd ~/.murmurent/lab_info
git remote add origin git@<your-git-host>:<your-org>/lab_info.git
git push -u origin main
```

### 2. On the server: clone and install

Run as root (or via sudo). Replace placeholders to match your install.

```bash
# System user + install location.
sudo adduser --system --group --home /var/lib/murmurent murmurent
sudo mkdir -p /var/lib/murmurent
sudo -u murmurent git clone git@<your-git-host>:<your-org>/lab_info.git \
  /var/lib/murmurent/lab_info

# murmurent itself — via pipx / uv tool (whichever you use in production).
sudo -u murmurent pipx install murmurent

# Project ACL script + sudoers fragment.
sudo install -m 0755 \
  ~murmurent/.../scripts/murmurent_project_acl.sh \
  /opt/murmurent/murmurent_project_acl.sh
echo 'murmurent ALL=(root) NOPASSWD: /opt/murmurent/murmurent_project_acl.sh' \
  | sudo tee /etc/sudoers.d/murmurent_project_acl
sudo chmod 0440 /etc/sudoers.d/murmurent_project_acl

# Systemd unit (template at scripts/murmurent-dashboard.service).
sudo install -m 0644 \
  ~murmurent/.../scripts/murmurent-dashboard.service \
  /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now murmurent-dashboard
sudo systemctl status murmurent-dashboard
```

The unit binds to `0.0.0.0:8771`. **Do not expose 8771 directly to the
internet**. Front it with TLS via Caddy or nginx. Minimal Caddyfile:

```
murmurent.<your-domain>.edu {
  reverse_proxy 127.0.0.1:8771
}
```

**Require a dashboard login before exposing it.** By default the
dashboard trusts `?user=<handle>`, which is acceptable on a localhost
laptop but is a security hole once the dashboard is reachable off-machine.
Set a **dashboard secret**, after which every mutating action
(approve/decline, profile edits, provisioning, and so on) requires a
signed session cookie; the public join form and first-run bootstrap
remain open. The feature is opt-in: with no secret set, behaviour is
unchanged.

```bash
# one secret, known to the registrar(s):
sudo -u murmurent sh -c 'umask 077; openssl rand -hex 32 > ~murmurent/.murmurent/dashboard_secret'
#   ...or set MURMURENT_DASHBOARD_SECRET in the systemd unit's Environment=.
```

Operators then log in once per session: `POST /api/login/authenticate`
with `{handle, secret}` sets the cookie (the dashboard shows a prompt).
`murmurent dashboard` warns if it is bound to a non-loopback address with
no secret configured. This is a shared-secret model: the secret proves
the operator is trusted, and per-user accountability is provided by the
audit log. (Per-user credentials and GitHub OAuth are future upgrades.)

### 3. Pulling lab_info updates

`~/.murmurent/lab_info/` is the centre registry (the same one
`centre-init` creates in step 1 above), and it is a normal git
repository. To sync edits made on the laptop (for example, profile
updates the registrar makes from `/registrar`):

```bash
# On the laptop:
cd ~/.murmurent/lab_info && git push

# On the server:
sudo -u murmurent git -C /var/lib/murmurent/lab_info pull
sudo systemctl reload murmurent-dashboard
```

For larger centres, a webhook that triggers a systemd-path pull avoids
the manual step. For a small-scale deployment, a daily pull via cron is
sufficient.

### 4. Smoke-test the Slack token before accepting join requests

The auto-provisioning path calls `conversations.create` against the
centre's Slack workspace. If the bot token is misconfigured, the first
real lab approval fails mid-flight: the lab record is written, but the
Slack channel, GitHub repository, and filesystem ACLs all warn, and the
registrar must remediate by hand.

Run this once before the first real approval:

```bash
export SLACK_BOT_TOKEN=xoxb-...           # the centre workspace bot
murmurent centre-slack-smoke
```

Expected output:

```
channel name:  murmurent-smoke-20260616-093014
private:       True
keep:          False

✓ created channel C09ABC123 (murmurent-smoke-20260616-093014)
  detail: created (HTTP 200)
✓ probe channel archived

Bot token is healthy. Real join-approve provisioning will work.
```

If the smoke test fails, it prints an actionable hint for the specific
Slack error code (most commonly `missing_scope`: add `groups:write` to
the bot's OAuth scopes and reinstall the app to the workspace). Re-run
until it passes.

### 5. Member onboarding

Once the centre is live, anyone at the institution visits
`https://murmurent.<your-domain>.edu/join` and submits a request. The
registrar reviews it from the "Pending join requests" panel at
`/registrar` and approves it; `centre_millwright` auto-provisions Slack,
GitHub, and filesystem ACLs. Per-member onboarding inside an approved lab
remains the responsibility of the per-lab `millwright` agent.

## Remote host setup

To run Murmurent on a remote host as well (for example, a shared lab
server):

```bash
# Register the host as a CONNECTION target (CLI-only; edit
# ~/.murmurent/hosts.yaml directly if you prefer). This is mainly a
# `--tunnel` alias + a remote-deploy target — see below.
murmurent host add my-server --ssh-host <my_server> --scan-dir repos

# Clone murmurent on the remote so the commons agents resolve there.
scripts/install_remote.sh my-server
```

`hosts.yaml` is a **connection-only registry** (issue #80): it records how to
reach a machine (`ssh_host`, `remote_user`) and where its git clones live
(`project_root` + `scan_dirs`). Murmurent uses a host's own `project_root` as
its repositories folder, or `~/repos` if the host records none. It does **not** hold a machine's data-root or
vault paths. Each machine configures its own data-root + personal/lab vault on
**its own dashboard** (This machine → edit → save, written to that machine's
`~/.murmurent/machine.yaml`); reach a remote machine's dashboard over the SSH
tunnel below. Every machine mirrors its own config to
`<vault>/machines/<machine_id>.yaml`, which syncs via the personal vault, so
each dashboard shows a read-only view of your other machines.

**The repo inventory is this-machine-only (issue #94).** The retired
"add an SSH host from the dashboard and scan it for repos" flow is gone:
the Projects and repos panel lists **this** machine's clones cross-referenced against
GitHub, and adoption acts on this machine. To see or adopt repos on the
lab server, open **its own** dashboard over the tunnel below and use the
Projects and repos panel there. See [`ready_vs_projects.md`](ready_vs_projects.md) for
what adoption does.

### Viewing a remote machine's dashboard

Each machine runs its own dashboard, bound to `127.0.0.1:8770` on that
machine only. Viewing a remote server's dashboard from your laptop
means opening an SSH tunnel to it (by hand, via the `--tunnel`
shortcut, or automatically through VS Code Remote-SSH). See
[Remote dashboard access](remote_dashboard.md) for the full
step-by-step recipe, including first-time server setup with
`ssh-copy-id`, viewing two dashboards at once, the identity badge that
tells tabs apart, and troubleshooting.

## Upgrading Murmurent

Installed from PyPI:

```bash
uv tool upgrade murmurent
murmurent install
```

Installed from a clone:

```bash
cd ~/repos/murmurent && git pull
uv tool install --python 3.12 --reinstall -e .
murmurent install
```

`murmurent install` rewrites the commands that start the hooks, and a new
release can change how they are started. Until you run it, the hooks keep the
commands of the release that wrote them, and `murmurent doctor` says so on its
`hooks` line.

Then, either way:

```bash
murmurent doctor                 # confirms the upgrade landed
murmurent repo upgrade --all     # brings every ready repository up to the new release
```

Use `uv` for the reinstall. It installs into the interpreter Murmurent already
runs under. The `pip` on your PATH can belong to a different Python (a conda
`base` environment, for example), and then it either installs into the wrong
place or stops with `Package 'murmurent' requires a different Python`. The
doctor's `path` check reports exactly this situation.

Agent prompt edits reach every ready repository through the symlinks as soon
as the clone is pulled. `repo upgrade` is for the structural part of a
release: a new commons agent, or a change to the `.murmurent.yaml` marker. See
[`versioning.md`](versioning.md) for when a release is structural.

## Resetting a machine

The `/murmurent-reset` skill (run inside a Claude Code session) backs up
`~/.murmurent` first (always), then resets this machine's Murmurent state
to a fresh start, so that `murmurent centre-init` runs as first-run
again. Use it for a clean slate, or to start over from a fresh copy of
the repository.

It is tiered by how much it touches:

- **`centre`** (default, least destructive): resets only the centre
  registry.
- **`install`**: also reinstalls the `murmurent` tool and re-runs setup.
- **`full`**: also clears machine-local caches.
- **`data`**: clears all data you entered, while retaining key material.

Every tier supports `--dry-run` to preview what would change, and
credentials and other projects' installs are protected behind explicit
`--nuke`-style flags, so an ordinary reset cannot accidentally remove
them.
