# Data storage: the immutable and append_only directories

All data except very small files in-repo lives under
``$MURMURENT_DATA_ROOT`` (set in the environment by the data host). The
directory names state the discipline the hooks uphold for agents. Read
"What the hooks do and do not do" below before you rely on it: these are
guardrails, not a security perimeter, and the trees are writable on disk.

- **``immutable/<project>/``**: original source data from the lab, a
  collaborator, or a public resource. **No code may modify these files**,
  including renames. Read-only. Files come in via copy from the source;
  out goes only via copy into ``append_only/``.
- **``append_only/<project>/<experiment>/``**: outputs of analyses run by
  the project. New files may be added, but existing files are never
  overwritten or deleted. Mirrors the structure of
  ``<repos>/<project>/exp/<experiment>/`` (``<repos>`` is this machine's
  repositories folder; ``murmurent config repos-root`` prints it) so the relationship between code
  and its data is obvious.
- **``modifiable/<project>/<experiment>/``**: the same, for an experiment that
  chose it as its **output tier** (below). Code may overwrite and delete its
  own earlier output there. No hook watches it.

## The output tier: append_only or modifiable

An experiment's output goes to ``append_only`` unless it says otherwise. A
big build that rewrites its intermediate files on every run should say
otherwise, or the folder grows with every attempt and the server pays for
all of them. The choice is one line, read by ``murmurent experiment new``,
``murmurent cluster submit`` and every agent that writes output:

- ``output_tier: modifiable`` in the experiment's ``notebook.md`` front matter
  (``murmurent experiment new --output-tier modifiable`` writes it);
- else ``output_tier: modifiable`` at the top of the repository's
  ``.murmurent.yaml``, the default for every experiment of that repository;
- else ``append_only``.

Only those two values are accepted. A result a paper or the lab will rely on
is copied into ``append_only`` when the build is done, versioned as below.

## The lab folder protocol

A lab's data root holds only the folders below, and nothing else at the top:
no other folders and no loose files. Each folder's subfolders are named after
projects, except ``cottage/``, whose subfolders are named after people's
logins.

| Folder | What goes in it | Subfolders |
|---|---|---|
| ``immutable/`` (was ``raw/``) | original data; read-only once placed | one per project |
| ``append_only/`` (was ``refined/``) | analyses and large intermediate files; added to, never overwritten or deleted | one per project |
| ``modifiable/`` | a project's working data that may change | one per project |
| ``mothballed/`` | files waiting to go to long-term storage, then removed from the server | one per project |
| ``release/`` | the lab's private copy of published papers and software | one per project |
| ``cottage/`` | each person's large files, such as conda environments (home folders are small) | one per login |
| ``tools/`` | tools of general use to the lab | shared |
| ``db/`` | databases used by several people | shared |

``campervans/``, ``envs/`` and ``sandbox/`` are being phased out. Do not put
anything new in them.

Rules for every agent:

1. **Never touch ``mothballed/``.** People move files there; no agent
   changes, compresses, renames or deletes anything in it.
2. **Put new data in the right folder for its project**, creating
   ``<folder>/<project>/`` if it does not exist. A person's environments go in
   ``cottage/<login>/``.
3. **Never tidy up on your own.** If something does not follow the protocol
   (a folder not in the table, a loose file, a subfolder named after no
   project), do not move, rename or delete it. Tell the PI, who decides and
   asks the owner. ``murmurent space layout`` lists every such case.

A lab with a different layout writes it in ``policy/lab_folders.yaml`` in its
lab records repository; murmurent then follows that instead.

By convention, ``immutable/`` holds original source data and
``append_only/`` holds derived outputs, but the names describe only what the
hooks refuse. Any other subdirectory under ``$MURMURENT_DATA_ROOT`` carries no
hooks at all.

**Transition note.** The previous directory names ``raw/`` and ``refined/``,
and the previous environment variable ``MURMURENT_LAB_VM_ROOT``, remain
recognized during a deprecation window, so existing deployments keep
working. New code and scaffolding use ``immutable/``, ``append_only/``, and
``MURMURENT_DATA_ROOT``. Run ``murmurent data migrate`` to rename an
existing data root.

## Rules the hooks uphold

The murmurent CC hooks (registered by ``murmurent install --hooks``) refuse
these operations **when they are attempted through a Claude Code tool call**:

- **Any write under ``immutable/``** (or legacy ``raw/``), via
  [`raw_guard`](../src/murmurent/hooks/raw_guard.py). Covers Write, Edit,
  NotebookEdit, and Bash commands that rename, redirect, truncate, chmod,
  or delete files under it.
- **Delete or overwrite under ``append_only/``** (or legacy ``refined/``),
  via [`protected_paths`](../src/murmurent/hooks/protected_paths.py). New
  files are allowed (it is append-only); the hook only blocks operations
  that mutate something that already exists there.
- **The rest of the data root**, via
  [`data_root_guard`](../src/murmurent/hooks/data_root_guard.py). Under
  ``modifiable/`` anything goes. Under ``mothballed/`` a new file may be
  placed, and nothing already there is changed or deleted (rule 1 of the
  folder protocol). Everywhere else under
  the root (``release/``, ``cottage/``, ``tools/``, ``db/``, a folder the
  protocol does not name, a loose file at the top): a new file is written
  without asking, an overwrite of an existing file is refused, and a delete
  or a move out **asks the member first**, as a Claude Code permission
  prompt that states the path and the reason.

The three hooks together make the tree read as its names say: nothing in
``immutable/``, additions only in ``append_only/``, anything in
``modifiable/``, additions only in ``mothballed/`` too, and elsewhere new files freely,
overwrites never, deletes only with a person's say-so. With no data root set
in the environment the third hook guards nothing rather than guessing.

**When a hook refuses, stop.** A refusal is final. What a hook refuses is the
*change* (that delete, that overwrite), not the wording of one command. So do
not make the same change another way: not with a different command, a script
(``python -c``, ``perl -e``, an R one-liner, a file you write and then run),
another tool, a subagent, a scheduled job, or a job sent to another machine.
Nor switch off, edit or uninstall a hook, or change the data root setting,
to get the change through. The same holds when a hook asks the member and
the member says no, and when a hook could not run at all: that is a refusal
too. Each of the three hooks ends its refusal with this rule, so an agent
reads it at the moment it is refused. What to do instead depends on which of
three cases you are in:

1. **You wanted that change.** Stop. Tell the member what was refused and
   why, in the hook's own words, and leave the decision to them. A person
   can run the command by hand; an agent does not do it for them.
2. **The need can be met by a change the rules allow.** Do that: a new
   version beside the old file (``file_2.csv``, see "Versioning"), or output
   sent to ``modifiable/``. That is a different change, not a way around
   the refusal.
3. **The command was never going to change governed data.** The hooks read
   text, so one can refuse a command that only mentions a governed path.
   Then write the command so that it is plainly harmless. The new command
   must not hide the path from the hook (in a variable, a script, an encoded
   string, or a bare name after a ``cd``), and must be unable to change any
   governed file. Say what was refused and what you ran instead. If you are
   not sure you are in this case, you are in the first.

This rule carries weight the hooks cannot. They read the text of a command
and do not run it, so a delete written inside a script goes past all three
(see "What the hooks do and do not do"). Between a refused delete and the
same delete done from Python stands only an agent that stops when told no.

**A command a skill runs as it loads.** A skill, or a slash command, can
carry a shell command that runs the moment it loads, written ``!`command```
in the skill's file. Claude Code does not show such a command to the hooks
as a tool call. From Claude Code 2.1.332 it shows it to them at a second
point, and ``murmurent install --hooks`` registers the three hooks there as
well, with the same ``"onFailure": "block"``. Each judges the command as it
judges a Bash command, with the same limits. One thing differs: Claude Code
cannot ask the member anything while a skill loads, so a delete that would
have asked first is refused there, with a reason that says to run it by
hand. The skill still loads, with the refusal in place of that command's
output. On an older Claude Code these commands are not judged at all:
``murmurent doctor`` says so in its ``skill commands`` line, and the cure is
to update Claude Code and run the install again. This was tried with a
skill in a folder and a skill from a plugin; a skill that a connector
delivers was not tried. A centre that wants no
skill to run a command as it loads can set Claude Code's
``disableSkillShellExecution`` in its managed settings; murmurent does not
set it, because it would also stop members' own skills.

**A command that never names the file.** The hooks also judge a Bash command
that reaches a governed folder without naming a file in it:

- a delete or a change that ``xargs`` or ``parallel`` runs on paths a pipe
  hands it (``find <folder> ... | xargs rm``), a ``find`` that deletes or
  changes what it finds (also one that another ``find`` runs), a copy
  written over each of those paths (``find <folder> -exec cp new.txt {} \;``),
  and an in-place edit (``sed -i``). The command may
  sit behind ``sudo`` or ``nice``, or be handed over as one quoted string
  (``parallel 'rm {}'``, ``xargs sh -c '...'``). Where it says where each
  path goes (``xargs -I{}``), it is judged by what it makes of the path
  there: ``rm {}`` deletes the path itself, ``rm -rf <root>/{}`` is judged
  as ``<root>/*``, and ``rm /tmp/scratch/{}`` with names read from a
  governed folder touches nothing governed and is allowed;
- a command that acts on a folder **holding** ``immutable/``, ``append_only/``
  or the lab notebook: a recursive delete, a move, a recursive permission
  change or a deleting ``find`` aimed at the data root or at a folder above
  it, or at a wildcard the shell expands to the governed folder
  (``<root>/*``). This is refused where the governed folder exists.

``-prune`` does not make such a ``find`` safe. ``-delete`` handles a folder's
contents before the folder itself, so the folder you meant to skip is not
skipped. Start the ``find`` inside the folder you mean
(``find <root>/modifiable/<project> ...``), and the hooks judge that folder
alone.

A command of several lines is read a line at a time. A comment ends with its
line, and the text of a here-document (``cat <<EOF ... EOF``) is read on its
own, as far as the word that ends it, so neither hides the commands around
it. That text is judged as commands too, because it may be handed to a shell
(``bash <<EOF``). A line with a quote that never closes cannot be read and is
left out; the other lines are still judged.

A redirect is read wherever and however it is written: with or without a
space after the ``>`` (``>file``, ``2>>file``), whatever is written against
the file name (``> file; next``), and through ``tee``, also behind ``sudo``
or ``xargs`` and inside a process substitution (``> >(tee file)``).
A ``>`` that is quoted is text and not a redirect, so ``grep '>'
seqs.fasta`` only reads.

A command handed to a shell as text is judged as a command of its own:
``bash -c '...'`` and ``sh -c '...'`` (also behind ``sudo``, ``xargs`` or
``find -exec``), ``su -c``, ``flock -c`` and ``script -c``, ``eval '...'``,
a here-string (``bash <<< '...'``) and what an ``echo`` pipes into a shell.
The text is judged as written, and so is a command for another machine
inside it (``bash -c "ssh server '...'"``). A command that only mentions
such a text is judged the same way, so a note or a commit message that
quotes ``bash -c`` with a delete of a governed file in it is refused; that
is the safe direction. Such texts are followed eight deep and
sixty-four in number; a command that goes past either and names a governed
folder is refused, since what it does there is not known.

**A short path is judged as the file it means.** The hooks start from the
folder the session is in, follow each ``cd`` (also ``pushd``, brackets and a
text handed to a shell), fill in variables that the command or the session's
own settings give (``$MURMURENT_DATA_ROOT/...``, ``D=...; rm $D/f``, a
``for`` over names that are written out), and follow links. So ``cd
<append_only folder> && rm old.csv`` is refused as the full path is, and so
is ``rm data/old.csv`` where ``data`` in a project is a link into a governed
folder. This is done for the files that a command would change; reading
there, adding a new file under ``append_only/``, and deleting the link itself
are allowed as before. The refusal names the file in full.

What is only known when the command runs is not followed: a folder or a name
that a program prints (``cd "$(...)"``, ``while read f``), a variable that a
sourced file sets, and a file of commands that a shell runs (``bash
tidy.sh``). Nor is a command inside quotes or backticks (``echo "$(rm f)"``),
one inside a shell function, a list of names in an array, a here-document
sent to another machine, a folder handed to ``sh -c`` as an argument, a
setting whose name or value may be a password, or what comes after the first
two hundred names of a ``for`` (twelve, when each file has to be asked of
another machine). A command that does more than the hooks can follow is
refused with that reason; run it in smaller parts.

**A session on another machine.** The three hooks also judge a Bash command
that reaches a declared server's data root from elsewhere: an ``ssh <server>
'...'`` whose remote command touches that root, or an ``rsync`` or ``scp``
whose source or destination is ``<server>:<path>`` under it. The server's
data root comes from the lab's ``policy/machines.yaml`` (its ``data_root``
line), the ssh alias from your ``~/.murmurent/hosts.yaml``, and a machine
with no lab records can declare one with
``MURMURENT_REMOTE_DATA_ROOTS=host=/root``. Whether a file already exists
there is asked of the server over ssh; a server that does not answer counts
as holding the file, so an overwrite is refused rather than let through. A
job that runs on the server outside any session, a Slurm script say, is
beyond every hook; only file permissions on the server reach it.

### What the hooks do and do not do

``raw_guard.py`` says it of itself: *"The hook is permissive by design: it
only refuses obvious mutations … Subtle attacks (a Python script that shells
out to ``os.unlink``) are out of scope; this is a guardrail, not a security
perimeter."* That is why a refusal is final (see "When a hook refuses,
stop" above): the detour is open, and the rule is what keeps an agent off
it. As checked on 25 December 2026, all three hooks let through a delete or
an overwrite of a governed file made in any of these ways, and the list is
not complete:

- **a program in another language**: a one-line Python, Perl, R, Ruby or
  Node program, or a Python program handed over as a here-document;
- **a file of commands**: a script that a shell runs (``bash tidy.sh``),
  since the hooks read the command and not the file;
- **a command kept for later or made as it runs**: ``watch``, ``trap``,
  ``at`` and ``parallel``, ``sudo -s``, a shell that reads a process
  substitution (``bash <(...)``, ``source <(...)``), and letters spelled as
  escapes inside ``$'...'``;
- **a tool that does what ``tee`` does**: ``sponge``; and a file named
  after a process substitution on the same ``tee`` (``tee >(wc -l) file``),
  since the hooks cannot tell where the bracket closes;
- **a path that is only known when the command runs**: one that another
  command prints (``rm "$(...)"``, ``cd "$(...)" && rm f``), or that a
  sourced file sets;
- **a tool that writes the file an option names**: ``dd of=<file>``,
  ``sort -o``, ``curl -o``, ``wget -O``, ``tar`` or ``unzip`` unpacking
  into the folder, ``ln -sf``;
- **git run inside a governed folder**: ``git clean``, ``git checkout -f``,
  ``git reset --hard``.

Consequences worth knowing before you treat the trees as protected:

1. **There is no filesystem-level protection.** Both governed trees are
   group-writable (``drwxrws---``) to the owning group. Nothing at the OS
   level stops a delete.
2. **The hook is per-user and mode 0700.** It is installed into one member's
   Claude Code configuration. It does nothing for a second member until they
   run ``murmurent install --hooks`` themselves.
   It is also installed into one settings folder. Where ``CLAUDE_CONFIG_DIR``
   moves Claude Code to another folder, Claude Code reads no hook from
   ``~/.claude``, so the install writes to the folder Claude Code reads, and
   ``murmurent doctor`` says in its ``settings folder`` line when the two
   differ. Run the install again after setting or changing that variable.
3. **It is inert outside a session.** A plain shell, a cron job, a batch
   script, an editor: none of them go through the hook. It only sees tool
   calls made inside Claude Code.
4. **A guard that breaks refuses the call.** ``murmurent install --hooks``
   writes the three guards with ``"onFailure": "block"``, a Claude Code
   setting (version 2.1.295 or later) that decides what happens when a hook
   cannot run at all: the Python is missing, the hook crashes, it times out,
   or it prints something Claude Code cannot read. With the setting, the
   tool call is refused, as if the guard had said no, and the session shows
   the error; without it Claude Code would let the call through. So a
   broken guard stops writes near the data root until the guard is fixed
   (re-run ``murmurent install --hooks`` or ``murmurent doctor``), and never
   silently stops guarding. Only the three guards are written this way, and
   one more that guards something else: the approval lines of a watch profile
   (``docs/bookworm_watch.md``). The
   logging, context and verdict hooks keep the default, so a failure in one
   of them never blocks a member's work. An older Claude Code ignores the
   field and behaves as before. On
   Antigravity, which goes ahead when a check fails, the installed command
   does the refusing itself. It does so only for installs made since
   25 December 2026: run ``murmurent install --harness antigravity`` again.
5. **On Antigravity they are checked in part.** They held in a trial of its
   command-line program on 25 December 2026, with auto mode off. The desktop
   program and auto mode have not been tried. Auto mode saves edits in other
   repositories, and new files outside the open project, without asking, so
   do not use it where the data root can be reached. The trial is in
   [Which agent works where](../docs/harnesses.md#do-the-data-guards-hold-on-antigravity).

So the honest description is a **discipline that murmurent enforces on its
agents**, and one that a member can uphold or bypass at will. Treat it as
protection against an agent's mistake, not against a determined write, and
keep whatever precautions you would keep for an ordinary shared directory.
The hook also matches on the text of a Bash command, so it can refuse a
command that merely *mentions* a governed path next to a redirect. That false
positive is the safe direction, but it is why a document about these paths can
be harder to write than a file in them.

If you need to genuinely supersede an append_only file, follow the lab
versioning convention: write ``file_2.csv`` instead of overwriting
``file_1.csv``. Add the old version to ``ready_to_delete.md`` in the
project's ``src/`` directory.

## Versioning

When there are multiple versions of the same file (code, data, or
analysis), use an integer suffix: ``file_1.csv``, ``file_2.csv``, …. The
largest integer is always the most recent version. Old versions move to
obsolete folders (or get listed in ``ready_to_delete.md``); they are not
silently overwritten.

## ``ready_to_delete.md``

Each project's ``src/`` directory should contain a ``ready_to_delete.md``
listing append_only files and obsolete code considered safe to
garbage-collect. This is the manifest the reconciliation routine reads
before sweeping. ``murmurent space scan`` also reads it: each file listed
there that still exists becomes a row in the project's space table, so the
PI can decide on it with everything else (see ``docs/space_table.md``).

## Data tiering & residency

The data root is a **per-machine** resource, not a synced one:
``$MURMURENT_DATA_ROOT`` resolves locally on each box, and the
``raw_guard`` + ``protected_paths`` hooks apply **on the machine where the
data physically lives**, and only to sessions running there. There is
no notion of replicating it across machines, by design. Repos sync via
GitHub and the personal vault syncs via git; the data root is **reached,
not replicated**.

Residency follows sensitivity tier:

- **Tier-3 (protected, and very large genomic) data is server-resident.**
  It stays on a lab server and is **reached over the network** — an SSH
  session on the server, an ``sshfs`` / remote mount, or running the
  experiment on the server via VS Code Remote-SSH — with
  ``$MURMURENT_DATA_ROOT`` pointing at the server-side tree. It is
  **never replicated onto a laptop**: multi-GB binaries are the wrong
  payload for git/GitHub regardless, and protected data must not land on a
  portable device at all.
- **Tier-1 / derived small outputs** may live in ``append_only/`` on a
  laptop for offline work and be copied up to the server later. This is
  the only tier that is expected to appear on a portable machine's data
  root.

### Enforcement (preflight)

Registering a project's data root on a machine runs a residency preflight
(`core.preflight.probe_tier3_residency`). It combines two facts:

- the **machine ROLE** — ``laptop`` vs ``host`` — from
  `core.machine_registry.machine_kind` (the same role the Wave-2 machine
  badge shows: an explicit ``$MURMURENT_MACHINE_ROLE`` override, else a
  hostname ending in ``server`` ⇒ host, else laptop); and
- the **project sensitivity** — ``standard | restricted | protected`` from
  `cert_projects.CertProject.sensitivity` (a record that still says
  `clinical`, the former name, counts as `protected`).

On a **laptop**, binding a **protected / tier-3** project's data root is
**refused** with: *"protected/tier-3 data must stay on a server; reach it
over SSH, don't replicate it to a laptop."* On a **host / server** it is
allowed (that is the data root's proper home). Standard / restricted
tiers are unrestricted on any machine — the guard is non-blocking for
them. The refusal is a required-fail probe surfaced at the
project-workspace-initialize step; it is never silently dropped.
