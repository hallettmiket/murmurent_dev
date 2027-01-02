# Making a repo Murmurent-ready

A **repo** (repository) is a folder of code and files tracked by git,
living in your repositories folder (`~/repos` unless you chose another;
`murmurent config repos-root` shows it). Your day-to-day research work
happens inside repositories.

A **Murmurent-ready** repo is a git clone Murmurent has registered, by
writing a `.murmurent.yaml` marker at its root. This page covers how to make
a repo ready, check its status, and upgrade it after a release.

**Every repository is part of a project.** A project is the unit Murmurent
works with: its record lists its repositories, its data folders, its members
and its state. Making a repository ready also puts it in a project when it is
in none; see [Every repository is in a project](#every-repository-is-in-a-project)
below. How a project with several members is set up is in
[`project_intra.md`](project_intra.md).

A project often owns several repos, each with a role: `code`, `manuscript`,
`seminar` (talks and slides), `data` or `infra`. On your machine they can sit
together in one project folder, for example `~/repos/brca/brca`,
`~/repos/brca/brca_manuscript` and `~/repos/brca/brca_seminar`, or each
directly in your repositories folder. Murmurent finds them either way; see
[Projects with several repositories](setup.md#projects-with-several-repositories).

## What readiness does and does not do

**It does not give you the agents.** `murmurent setup` (run by `murmurent
install`) links the whole commons into `~/.claude/agents/`, and Claude Code
loads those in *every* directory on the machine. Every agent is therefore
available in every folder, ready or not. Documentation that said otherwise was
wrong, and this section exists because that error survived several rewrites.

What readiness does buy, all of it keyed on that marker file:

1. **The PHI check can run.** In a ready folder whose project is `protected`,
   `hooks/phi_check.py` inspects outbound tool calls
   (`WebFetch`, `WebSearch`, `Bash`) for patient identifiers (health-card and
   medical-record numbers, SINs, a name adjacent to a date of birth) and
   refuses a call that carries one. In a `standard` or `restricted` project it
   lets them through. The tier is the one in the project's record: see
   [A folder holds patient data](install_special_cases.md#a-folder-holds-patient-data). It also blanks those numbers in what a
   tool returns, before the model reads them (see "What a tool returns"
   below). It resolves the project by walking up for the marker
   (`core.repo.find_project_repo`) and returns early when there is none: *"not
   inside a project repo → no PHI context to guard"*. In a folder that is not
   ready, **the check does nothing**, apart from the one rule on protected data
   folders described next. This is the reason to make a folder
   ready, and the only one that can cost you something real.

   In a project whose sensitivity is `protected`, it also looks at every
   call to a connector (an outside service an agent can use), and at a file
   such a call names or `curl` uploads: the file is read first, and refused
   if it holds one of those patterns or cannot be checked. One rule does not
   depend on readiness: a file in a protected project's folder under the data
   root is refused from any folder, when a connector call or an upload
   command names it. Details and limits:
   [Sending files to connectors](setup.md#sending-files-to-connectors).

   **What a tool returns.** In a project whose sensitivity is `protected`,
   the check reads the result of every tool call. Each health-card, record
   and social insurance number it finds in the text of a result is replaced
   by `[REDACTED-PHI]`, and the result is sent back to Claude Code in place
   of the original, with a note beside it that says how many were blanked
   and of which kind. Numbers that touch or overlap share one
   `[REDACTED-PHI]`. Nothing else in the result changes.

   **What is blanked is narrower than what is refused before a call.** A
   refusal or a note costs little when the check is wrong. A blank changes
   what the model reads, so it is kept for what passes one more test:

   - a health-card or social insurance number is blanked only when its
     **check digit** holds. The last digit of a social insurance number and
     of an Ontario health number is worked out from the others (the Luhn
     test), so every real one of those passes, and of numbers written at
     random one in ten does. Three columns of a table of
     numbers (`101 102 103`) are therefore left alone nine times in ten,
     and blanked the tenth time;
   - a record number is blanked only when it has a digit in it, so a name
     in a program or a heading (`mrn_lookup`, `MRN column`) is left alone.

   What has the shape and fails the test is left as it is, and the note
   says how many there were.

   **The blank must not reach a file.** The model holds `[REDACTED-PHI]`
   where the number was, so a file it writes back from what it read would
   lose the number for good. In a protected project the check therefore
   refuses a `Write`, `Edit`, `MultiEdit` or `NotebookEdit` that would add
   `[REDACTED-PHI]` to a file. An edit that keeps a `[REDACTED-PHI]`
   already in the text it replaces is allowed, since that one is in the
   file. It also refuses any shell command that has the text in it, as
   written or with backslashes (`\[REDACTED-PHI\]`), and any call to a
   connector whose input has it. The ways a command can write a file are
   too many to list, and the check cannot know which of a connector's
   tools write one, so both are refused whatever they do: a command that
   only searches for the text is refused too, and the model is told to use
   its own search tool. To change a line that holds an identifier, do it
   by hand, or have the model change the lines around it. Two things
   follow that are worth knowing. The model cannot edit a line by quoting
   it when the line holds a blanked number, because its copy no longer
   matches the file. And the refusal reads the text of a call, so it does
   not see a file rewritten by a command that never spells the text out: a
   script the model writes that copies what one file holds into another,
   or a command that sends a blanked file's text on through a pipe. This refusal needs the
   check to be registered for the file-writing tools: run
   `murmurent install --hooks` once after updating (`murmurent doctor` says
   so until you have).

   It does not reach everything:

   - **A call that ends in an error is not blanked.** A command that exits
     with a failure (a search that finds nothing, a failing test) is one.
     Claude Code hands such a result to a check that may add a note and may
     not replace anything, so the model reads the error text as it is.
   - **A date near a name is flagged, not blanked.** The note says one was
     seen. The check takes any capitalised word near a date for a name, so
     blanking on it would remove most dates from what the model reads.
   - **Only text is blanked.** A picture or a PDF file that a tool reads
     goes to the model as it is, whatever is written in it.
   - **Some numbers are not found.** The patterns want the groups of a
     number to be separated by spaces or hyphens, so one written with none
     (`health_card,1234567897`, `sin,123456782`, `HC 1234567897AB`) is
     missed, with no blank and no note. Data files often store them this
     way. The patterns also want a number to start at the beginning of a
     word, so one written straight after a letter or an underscore
     (`pt_1234-567-897`) is missed. A record number written with a colon
     (`MRN: 12345678`) is missed as well. All three hold for the check
     before a call too. A number in the name of a field of a result, as
     opposed to its value, is flagged in the note and not blanked.
   - **A health number from another province may not be blanked.** The
     check digit test is the one for social insurance numbers and Ontario
     health numbers. A number of the same shape that another province
     checks another way fails it nine times in ten, and is then counted in
     the note and left as it is.
   - **A real number written wrongly is not blanked.** A health-card or
     social insurance number with a mistyped digit fails the check digit,
     so it is counted in the note and left as it is.
   - **Only what a tool returns.** The output of a command you run yourself
     with `!` reaches the model without passing this check.
   - **If the check itself fails, nothing is blanked.** A check that
     crashes, cannot start or takes too long is passed over by Claude Code,
     and the model reads the original with no note. This check is not one
     of the guards that refuse a call when they break.
   - **It changes what the model reads.** The command has already run, and
     Claude Code's own record of the call keeps the original. What the
     model then writes is another matter: see "The blank must not reach a
     file" above. An output too long to show is saved by Claude Code to a file
     as it was; the preview the model gets is blanked, and the file is
     blanked in turn when a tool reads it.
   - **Claude Code only**, version 2.1.121 or later (tried on 2.1.358). An
     older version ignores the replacement, and the model reads the
     original. On Antigravity and OpenCode the check refuses calls and
     blanks nothing.

   The same check looks at what is attached to a prompt, in a project whose
   sensitivity is `protected` only. A file attached to a message goes to the
   model as it is, so:

   - a prompt with an attached **document** (a PDF, say) is refused, and the
     message says why. As of Claude Code 2.1.348 the check is told that a
     document is attached but is given no file to read, so it cannot be
     checked;
   - an attached **image** is read with `tesseract`, a program that finds the
     text in a picture, when that program is installed. The prompt is refused
     if the text holds one of the patterns above;
   - an image that cannot be read is refused too: no `tesseract` on the
     machine, Claude Code did not save the image as a file, the file is very
     large, or reading it failed or took too long. The message says which.

   Three limits. This needs Claude Code 2.1.348 or later; an older one does
   not say what is attached, and the check then does nothing. A file you name
   by its path in the prompt (`@notes.pdf`) is not an attachment and is not
   seen by this check. And reading the text in an image finds typed
   identifiers only: a photograph of a person, or handwriting, passes, and
   the reader can misread a digit, so an image that passes is not proven free
   of identifiers. If the check itself cannot start, or Claude Code stops it
   for taking too long, the prompt goes through.
   Projects that are `standard` or `restricted` are not affected. Run
   `murmurent install --hooks` again to get the check.
2. **The audit log attributes activity to a project.** `hooks/audit.py` names
   the project the same way; without a marker the entry is recorded without it.
3. **The repo is found as part of its project.** `core.cert_projects` finds a
   project's code repo through the marker, and stamps one if a legacy
   `CHARTER.md` repo is being migrated, so the repo stays discoverable.
   Commands run inside the repo, such as `murmurent project status`, use it to
   work out which project you are in.
4. **The repo can declare itself protected.** `sensitivity: protected` in the
   marker (or `clinical`, the former name) makes `core.personal_audit` treat it
   as holding patient data
   regardless of what the project registry says. That is all it does: the line
   does **not** turn on the patient-data check, which goes by the project's
   record (see [A folder holds patient data](install_special_cases.md#a-folder-holds-patient-data)).
5. **It appears as ready** in `murmurent repo list` and the dashboard's Repos
   panel.

Note what is *not* on that list: the read-only guarantees on the governed data
directories (`hooks/raw_guard.py`, `hooks/protected_paths.py`) are keyed on
paths, not on readiness, so they apply everywhere.

## The per-repo `.claude/agents/` directory

`adopt` creates this directory and, for a repository with no marker yet, links
every commons agent into it, as the dashboard's Make ready does; `--agents a,b`
links only those, and `--agents none` links nothing. Since access comes from
`~/.claude/agents/` regardless, a repo's own copies do exactly one thing:
**Claude Code prefers a directory's own agent file over the machine-wide one**,
so a link here pins that agent, for this repo, to whatever it points at.

That is occasionally useful — pinning one project to a particular version of an
agent — and twice a liability:

- **The links are absolute paths to one machine.** Git stores
  `.claude/agents/oracle.md` as a symlink whose content is, for example,
  `/home/mike/repos/murmurent_dev/agents/oracle.md`. Commit it, and on a
  colleague's machine — different home directory, or Murmurent installed from
  PyPI with no clone at all — every one of those links dangles. The portable
  record is the marker's own `agents:` list, which `repo adopt`/`repo upgrade`
  read to recreate the links locally. To stop the links being committed, `adopt`
  names each one in a block at the end of the repo's `.gitignore`, and both push
  commands leave them out. A file you wrote yourself in `.claude/agents/` is not
  a link: it is never replaced, and you commit it as usual.

  If links were committed before this, `murmurent repo status` lists them and
  prints the repair: stop tracking them with `git rm --cached`, commit and
  push, then everyone else runs `murmurent repo upgrade <repo>` straight after
  their next pull to re-create their own links.
- **A wrong link is silent.** A repo whose links point into a second Murmurent
  clone runs a different version of those agents from the rest of the machine,
  with no error. `murmurent repo status` reports this as a `follows commons`
  line, and the `UserPromptSubmit` hook warns in-session.

If you would rather pin nothing to a repo, run `adopt` with `--agents none`
and leave the directory empty; every agent still works there from
`~/.claude/agents/`.

## Start here: any directory

The same procedure covers a brand-new folder, a repository you have worked in
for years, and one that an older Murmurent release set up. Ask first, because
the verdict decides the step:

```bash
murmurent repo status ~/repos/<directory>
```

| Verdict | What it means | Do this |
|---|---|---|
| `✗ no such folder` | the path is wrong | check the path |
| `✗ not tracked by git` | a plain folder | `git -C ~/repos/<directory> init`, then the next row |
| `• not set up yet` | git, and Murmurent has never set it up | `murmurent repo adopt ~/repos/<directory>` |
| `± half set up` | set up by a very old Murmurent (a `CHARTER.md` but no `.murmurent.yaml`) | `murmurent repo upgrade ~/repos/<directory>` |
| `✓ ready`, bootstrapped by an older version | ready, set up by an earlier release | `murmurent repo upgrade ~/repos/<directory>` |
| `✓ ready`, current version | finished | open Claude Code in it |

Murmurent tracks a directory through git, so the plain-folder row comes first:
`repo adopt` on a folder without a `.git/` directory stops and says so. The
directory has to live in your repositories folder, directly or inside a
project folder, which is where the inventory looks.

Adopting writes the two things readiness consists of, the `.murmurent.yaml`
marker and the `.claude/agents/` symlinks, and leaves every other file as it
was. Commit both, so each clone of the repository is ready as well. If no
project lists the repository, adopting also writes a project record for it in
the lab records repository; see the next section.

## Adopting a repo

You make a repo ready with:

```bash
murmurent repo adopt <path> [--lab <slug>] [--agents a,b] [--host <name>]
```

This is the same action as the dashboard Projects and repos panel's **Make ready** button.
Parameters:

- `<path>`: the local path to the git clone (e.g. `~/repos/brca_wgs`).
- `--lab <slug>`: the owning lab's short registry name (its "slug,"
  e.g. `example_lab`). Defaults to this machine's lab.
- `--agents a,b`: a comma-separated list of which commons agents to link
  (e.g. `bookworm,blacksmith`). Left out, a repository with no marker yet
  gets every agent in the commons, which is what the dashboard's Make ready
  picks too; a repository that already has a marker keeps its picks.
- `--host <name>`: which machine to act on. `local` (default) is this
  laptop; any other value is a registered remote machine (see `murmurent
  host list`), acted on over SSH.
- `--no-commit`: leave the marker and the `CLAUDE.md` stub uncommitted.

### Readiness travels with the clone

Make ready commits what it wrote that belongs in the repository, and only
that: `.murmurent.yaml`, the `CLAUDE.md` stub, and the `.gitignore` lines that
keep the agent links out. Anything else you had staged is left as it was. Push,
and every clone of the repository is ready: on a second machine, `murmurent
install` (or `murmurent reconcile`) finds the marker, links the agents from it,
and registers the clone by name, with nothing to type. If the commit cannot be
made (no git identity set, say), make ready prints the exact command to run.

Which murmurent release linked a repository is a fact about one machine, so it
is kept on that machine (`~/.murmurent/repo_bootstrap.yaml`), not in the
committed marker. Older markers carry a `bootstrap_version` line from the days
when it was; that line is now left exactly as it is, so two machines on
different releases no longer push it back and forth.

A push from a machine that has no bot token for the lab posts no note, and
`murmurent project note` says so with the fix: `murmurent group-slack-setup
<lab>` once on that machine.

## Every repository is in a project

Each repository belongs to at least one project. When you adopt a repository
that no project lists, Murmurent writes a project record for it, with you as
lead and only member, in the lab records repository (the lab's shared
management repository). Adopting it again changes nothing. If the repository
later joins a real project, for example through the dashboard's New Project or
`murmurent project add-repo`, that one-repository project is archived (kept,
not deleted), whatever it was called.

### A repository in several projects

A repository may be listed by more than one project: a manuscript that a
collaboration project shares with the lab's own project, say, or a pipeline two
studies both run. Then:

- **A note about the repository goes to every project's channel** (a release
  note after a push, a job notice). `murmurent project channels` lists every
  repository in more than one project, so nobody is surprised.
- **Its data stays with its home project**, the project that listed it first.
  The other projects read that project's data folders: `add-repo` writes them
  under their `reads_from` for you, so the folders are never offered to those
  projects for clean-up. To move the data to the project you are adding, pass
  `--home`; nothing moves otherwise.
- **The PI or the project's lead** is who can add or release a repository, on
  the command line as in the dashboard.

```bash
murmurent project add-repo brca_paper ~/repos/brca/brca_manuscript --role manuscript
murmurent project add-repo brca_paper brca_manuscript --home     # make brca_paper the data's home
murmurent project release-repo brca brca_manuscript             # brca no longer lists it
murmurent project add-repo brca ~/repos/brca/brca_figures --create-remote   # new clone: make it a GitHub repo too
```

**A brand-new repository.** Members get access to a repository through its
GitHub remote, so a clone that has none yet gives them nothing. `add-repo
--create-remote` creates a private `<org>/<repo>` on GitHub (`<org>` is the
lab's `github_org` in `lab.md`), sets the clone's `origin`, pushes the current
branch, records the remote on the project, and grants every certified member
access at once. Without the flag, add-repo tells you the clone has no remote
and how to fix it. The dashboard's add-repository form has the same choice,
"create on GitHub + grant access". Creating a repository on GitHub stays a
project decision, made by the PI or lead here; `murmurent repo adopt` never
does it.

This is also how a collaborator gets the paper but not the data: a second
project that lists only the manuscript repository, with the collaborator as a
member. Access follows project membership, so no per-repository setting is
needed.

The project's name comes from the repository's name and place:

| Repository | Project | Role |
|---|---|---|
| `~/repos/brca` | `brca` | `code` |
| `~/repos/brca_manuscript`, when a project or repository `brca` exists | `brca` | `manuscript` |
| `~/repos/brca/brca_seminar` (inside a project folder) | `brca` | `seminar` |
| `~/repos/cell_data`, when nothing called `cell` exists | `cell_data` | `code` |

Adopting never changes a project that already exists. If the repository
belongs by its name to an existing project that does not list it yet, adopt
says so and writes nothing. Add it with `murmurent project migrate`, which
shows the change and asks first.

### Finding repositories and data that are in no project

```bash
murmurent project migrate            # list them and what would be written; writes nothing
murmurent project migrate --apply    # write those records, after you confirm
```

`migrate` lists every repository in your repositories folder, and every folder
directly under `immutable/` and `append_only/` in the data root, that no
project claims. It proposes project records for the repositories, grouping
`x`, `x_manuscript` and `x_seminar` into one project `x`. A data folder named
after a project is claimed by that project. Any other folder stays listed as
unclaimed, for you to decide about. `migrate` never moves, renames or deletes
anything, and `--yes` skips the question for scripts. Murmurent's own
repositories, the lab records repository, and repositories you have marked
private (`murmurent repo private add`) are left out.

### What a project record holds

Besides its repositories and members, a project record has three settings,
all optional:

| Setting | What it holds |
|---|---|
| `data_folders` | The folders the project owns. Left empty, these are `immutable/<project>/` and `append_only/<project>/` under the data root, which is right for most projects. Write a folder in full, or relative to the data root (`append_only/brca`) so it is right on every machine. |
| `reads_from` | What the project reads but does not own: a folder, written as a path (`append_only/shared_cohort`), or another project's repository, by its name. These are never offered to this project for clean-up. `add-repo` fills it in when a repository's data lives with another project (its home). |
| `retain_until` | A date, `YYYY-MM-DD`, before which nothing in the project may be suggested for deletion, for example the end of an ethics approval or a data-sharing agreement. |

Set them with one command, which commits and pushes the record:

```bash
murmurent project set brca --data-folder append_only/brca --data-folder immutable/brca_raw
murmurent project set brca --reads-from append_only/shared_cohort --retain-until 2031-06-30
murmurent project set brca --clear data-folders     # back to the default pair
```

The Projects and repos panel on the dashboard marks a project **quiet** or **dormant**
when it has not been used for the lab's quiet or dormant period.

### Whether a project is in use

```bash
murmurent project status brca        # or, inside one of its repositories: murmurent project status
```

This shows the project's repositories, data folders, what it reads, its
keep-until date, when it was last used, and its **activity**:

- **active**: used in the last 12 months;
- **quiet**: not used for 12 months;
- **dormant**: not used for 24 months;
- **unknown**: nothing on this computer shows it being used.

A lab can set its own numbers of months in its policy file,
`policy/millwright.yaml` in the lab records repository
(`project_quiet_months:` and `project_dormant_months:`). The same file holds the
lab's other numbers; a commented example is in `templates/millwright_policy.yaml`.

"Used" means the newest of: a commit in any of the project's repositories on
this computer, a job started with `murmurent run`, and a file changed in its
data folders, as recorded by the lab's data scan where one runs. Reading data
does not count unless it ran through `murmurent run`, because the shared data
drive does not record when a file was read.

Activity is separate from a project's status (`active` or `archived`), which
decides who can reach it. A dormant project keeps its members.

## Checking readiness

Check readiness without changing anything:

```bash
murmurent repo status <path-or-name> [--host <name>]   # check one repo
murmurent repo list [--host <name>]                    # list every clone + its verdict
```

Example `repo list` output:

```
NAME       PATH                    VERDICT
brca_wgs   ~/repos/brca_wgs        ready
scratch    ~/repos/scratch         plain clone
old_proj   ~/repos/old_proj        missing
```

Verdicts:

- **ready**: has the `.murmurent.yaml` marker. Whether `.claude/agents/`
  holds anything makes no difference: every agent works in every folder.
- **partial**: set up by a very old Murmurent, with a `CHARTER.md` but no
  `.murmurent.yaml`. Run `murmurent repo upgrade` (or the Upgrade button).
- **plain clone**: an ordinary git repo with no marker, outside
  Murmurent's configuration. A `.claude/agents/` folder on its own does not
  change this: that is Claude Code's feature, not Murmurent's.
- **not a git repo** / **missing**: the path is not a git checkout, or
  does not exist.

## Upgrading after a new Murmurent release

This applies to every ready repo, whether or not it's attached to a
project.

Agent content edits (an agent's prompt gets changed) reach every ready
repo automatically: `.claude/agents/<name>.md` is a symlink into the
commons clone, so a `git pull` on `~/repos/murmurent` updates every repo
that links it, with nothing further to run.

Structural changes do not flow through the symlink: a brand-new commons
agent that didn't exist when a repo was adopted, or a bump to the
`.murmurent.yaml` schema. Those need an explicit:

```bash
murmurent repo upgrade <path> [--add-agents a,b] [--all-agents]
murmurent repo upgrade --all [--add-agents a,b] [--all-agents]
```

`--add-agents` links specific new agents into an already-ready repo
without touching the ones already linked; `--all-agents` links every
commons agent (new releases included). `--all` applies the upgrade to
every ready repo in your repositories folder instead of a single path, and
registers on this machine any clone that arrived with its marker. Neither flag
is needed just to pick up prompt edits to agents already linked; that
part is automatic. An upgrade rewrites the marker only when its schema or its
agent list changes, so it never leaves a committed file dirty on its own.

## See also

- [`setup.md`](setup.md): per-machine + per-project install steps.
- [`project_intra.md`](project_intra.md): how a project with several members
  is set up.
- [`cli_manual.md`](cli_manual.md): full `murmurent repo …` command
  reference.
- [`reconcile.md`](reconcile.md): the readiness/adoption drift checks
  that watch repos on a schedule.
