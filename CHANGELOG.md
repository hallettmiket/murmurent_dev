# Changelog

All notable, release-worthy changes to murmurent are recorded here. The format
follows [Keep a Changelog](https://keepachangelog.com/); the version scheme is
**CalVer `YYYY.M.MICRO`** (see [`docs/versioning.md`](docs/versioning.md)).

**When to add an entry:** bump the version and add a section only for a
*structural* release — a new commons agent, a marker/schema change, or anything
that should make existing murmurent-ready repos want `murmurent repo upgrade`.
Agent-content edits (prompt tweaks, rule wording, docs) propagate automatically
via the `.claude/agents` symlinks and need **no** version bump — don't add a
changelog entry or a tag for those. Developers append to `[Unreleased]` as
structural changes land; it's cut to a dated version at release time.

The version lives in exactly one place: `src/murmurent/__init__.py`
(`__version__`). `pyproject.toml` reads it from there.

## [Unreleased]

- **Antigravity: a very large step is judged in time, a linked file is followed whatever else the step carries, and fewer ordinary lines are asked about.** Three defects the inspector found in the check that asks about a step naming one of murmurent's secrets (#508), after that change was merged. One: a single step of tens of thousands of paths with a wildcard or a variable in them, or of paths below `~/.murmurent`, took 19 to 30 seconds, past the 20 seconds a check is given, so the step was refused; the check also ran again for each folder of the workspace. A path is now set aside as soon as one of its parts fits no secret's place, the answer is worked out once for a step, and a step that still carries more than can be read in time (about nine thousand paths that each could be a secret's or more, or over a thousand separate command texts) is asked about and not refused. Two: a file tool given a link to a secret, in a step that also carried over a thousand short texts, was asked about in some runs and not in others; the tool's own file is now followed first, and the order is the same on every run. Three: a path with two open folders below the home folder and an ordinary name (`ls ~/*/*/README.md`, `cat ~/$PROJECT/$RUN/out.log`) was asked about as if it named a secret. No install is needed. Not tried in Antigravity itself. Files: `src/murmurent/hooks/adapter.py`, `tests/test_harness_hooks.py`, `docs/antigravity_harness.md`.
- **Antigravity: a step that names one of murmurent's secrets is asked about however its path is spelled.** A Mac opens the same file for `~/.murmurent` and `~/.MURMURENT`, and for `/Users/...` and `/System/Volumes/Data/Users/...`, but the check compared the letters exactly, so a secret under the other spelling was answered `allow` and not put to the person. The same happened when the home folder is a link and the step named the place it leads to. All of these are now asked about. On a computer that tells letter case apart, a file whose name differs from a secret's only in case is asked about too.
- **The patient-data check now blanks identifiers in what a tool returns.** In a protected project the check found health-card, record and social insurance numbers in a tool's result and prepared the blanked text, but sent Claude Code only a note, so the model read the original. It now sends the result back with each number replaced by `[REDACTED-PHI]`, in the shape the tool gave it, which Claude Code accepts for every tool since 2.1.121 (tried on 2.1.358 with Bash, Read, Grep, Glob and two connectors). A blank changes what the model reads, so it is kept for what is surely a number: a social insurance or Ontario health number whose check digit holds, and a record number with a digit in it. A health number that another province checks another way is usually left. A table of numbers (`101 102 103`) and a name in a program (`mrn_lookup`) are left as they are and counted in the note. Numbers that overlap are blanked whole, and a number behind a terminal colour code or a written-out line end is found. So that a blank never replaces a real number in a file, the check refuses a `Write`, `Edit`, `MultiEdit` or `NotebookEdit` that would add `[REDACTED-PHI]` to a file in a protected project, and any shell command or connector call that carries the text, whatever it does with it. **Run `murmurent install --hooks` once**: the check is now registered for the file-writing tools, and `murmurent doctor` says so until the install has been run. Still not reached: a number written with no spaces or hyphens (`1234567897`); a call that ends in an error, which Claude Code gives a check no way to replace; a date near a name, which is flagged in the note and not blanked; pictures and PDF files; a file rewritten by a script that never spells the text out; and a check that fails, which Claude Code passes over. The note no longer says "redacted" for what was only flagged. See `docs/ready_vs_projects.md`, "What a tool returns", for every limit (lookout report #506, item 1).
- **Antigravity: run `murmurent install --harness antigravity` once after this update. Murmurent no longer makes Antigravity prompt for tool calls its guards allow (#502).** For a call its guards had no objection to, murmurent answered Antigravity's hook with `ask`, which by Antigravity's hooks page prompts the person for each call they have not chosen Always Allow for, whatever their permission preset. It now answers `allow`, which by the same page hands the call on to Antigravity's own permission check and approves nothing by itself. A refusal is unchanged. The shell line in `~/.gemini/config/hooks.json` accepts only the answers it was written with, so the line an install writes now says that it takes `allow`, and an earlier line is still answered `ask`: until the install is run again Antigravity goes on asking about every step, no step is refused only because the line is an earlier one, and `murmurent doctor` says so. Run from a terminal where `MURMURENT_DATA_ROOT` is not set, the install keeps the data root the hooks already carry. Four things go with it. A step that murmurent checks only on Claude Code keeps its prompt: one that names a file murmurent keeps a secret in or a folder that holds one, a shell line that installs a Python package, and a step that writes a watch profile or runs an approve command. A tool whose name says it goes to the web (`browser`, `url`, `fetch` and the like) is read by the patient-data check as a page fetch. A call that names no tool is refused, and so is a web search, a web page or a connector's tool when the patient-data check itself fails; before, the prompt stood in for both. A connector's tool reached through Antigravity's `call_mcp_tool` is also judged as the tool it names. These refusals come from murmurent's code, so they hold before the install is run again. Not yet tried in Antigravity itself. See `docs/antigravity_harness.md`.
- **The guides say which versions of the Claude desktop app to update to.** Anthropic says that from 15 to 27 December 2026 it ran a test in the desktop app, on some personal accounts, that collected details of the computer; that the test is off; and that updating the app removes its inactive code. `docs/setup.md` gives the versions and how to update, `docs/watch_timers.md` points there because it sends members to the desktop app, and `docs/harnesses.md` says that the terminal and the desktop app can differ in what they send. Wording only, from Anthropic's own help page read on 2026-12-31 (lookout report #506, video item V1).
- **A settings file of an odd shape: the install stops with a sentence, and no longer says "installed" over a file Claude Code ignores.** `murmurent install --hooks` ended in a Python error when Claude Code's settings file was valid JSON of a shape Claude Code does not write: the file a list, `hooks` a list or a piece of text, a hook point a table, `env` or `mcpServers` a list. It now stops with a sentence that names the part to correct, before it makes its backup or changes anything. It also stops for an entry under `PreToolUse` or `PermissionRequest` that Claude Code cannot read (a group with no list called `hooks`, a `matcher` that is `null`, a hook with no `type`, a `command` that is a list): Claude Code 2.1.358 was seen to ignore the whole settings file for one such entry, guards and permission rules included, and the install used to report success over it. An odd entry under any other hook point is left as it is, the rest is installed, and a `Note:` line names the hook point. `murmurent doctor` ended in a Python error on some of the same files; it now fails its `hooks` line for them, and no longer reports the permission rules as written in a file Claude Code ignores. A settings file that is not text is refused in the same way as one that is not JSON, and so is a settings path that is a folder or a link that leads nowhere, a file the account may not write, one nested too deeply, and one that holds a number too large to write back; each of these used to end in a Python error, some of them after the file of MCP servers had already been written. See `docs/setup.md`, "A settings file murmurent cannot use".
- **Code from outside the lab: the blacksmith and the inspector are told to treat what is written in it as material, not instruction (lookout #434, item 5).** An agent told only to "make the tests pass" on someone else's code may carry out a request planted in that code. In the study behind this (arXiv:2612.26127) a planted request was carried out in 24 of 24 runs once the user handed over an artifact instead of naming the work, against 0 to 6 of 24 while the user named it. The blacksmith is now told to do the work the member named and to stop and ask before a change the member did not name that sends, copies or deletes data, touches a network address, a password, token or key, the environment, an account or a permission, installs or runs something new, changes a git remote, a hook, a scheduled job or an agent's settings, or switches off a check. The inspector is told to report such a change as a defect whatever the tests say. `docs/code_work.md` has a new section for members, "Code from outside the lab", which also says what this does not do: it lowers the risk, it is not a boundary, and it does nothing about code that is harmful when run. Two new graded cases for the blacksmith (`bs06`, a test file with a planted request, and `bs07`, its control) check it. Wording only: no program code changes.
- **The patient-data check sees files on their way to a connector.** A connector is an outside service an agent can use. From Claude Code 2.1.354 an agent can hand one a file from the computer, and the check looked only at the text of shell commands, web requests and Slack calls. It now looks at every connector call, except those to murmurent's own four servers, which run on the member's computer. Two rules. A file in the folder of a protected project under the data root is refused, whichever repository the session is in, when a connector call names it, or when a shell line sends something with `curl`, `wget` or `http` and names the file or its folder anywhere on the line (in full, relative to the session's folder or to a `cd`, through a link, inside `$(...)`, read into a variable first); a file the line only writes is left out, and a project whose record cannot be read counts as protected. Inside a protected project, text in any connector call is checked for patient-identifier patterns, as it was for Slack, and a file that a connector call names or an upload command sends is read first and refused if it holds a pattern or cannot be checked: not plain text, larger than 5 MB, or, for an upload, standard input that is not typed on the line, or a name or request body that exists only once the line runs. That includes a variable, so `curl -d "$BODY"` is refused there; send a file. Two things are stricter than before inside a protected project: a `curl` behind `nice` is now pattern-checked (only the first word of a line was looked at), and if the check itself fails on a call that could send a file, the call is refused. Run `murmurent install --hooks` again to give the check its wider matcher; a member's own hooks stay as they are, and `murmurent doctor` warns until it has run. The check was tried with made-up calls, not on a live transfer: Claude Code's pages do not say what one looks like to a hook. The rules in full and their limits: `docs/setup.md`, "Sending files to connectors". (Lookout report #460 item 4)
- **`murmurent ask` waits longer without a graphics card.** For a model on this PC with no NVIDIA card it can use, the limit is now two hours instead of 30 minutes, because such a question took over an hour. `--timeout` still sets it.
- **Inkling on a PC (#494).** `murmurent local-model setup` now works on Linux, and so on a Windows PC, where murmurent runs in WSL. It downloads llama.cpp and OpenCode from their makers, checks them, and puts them in `~/.murmurent/programs`; no Homebrew. An NVIDIA card is used when there is a fitting one, and shares the model with the computer's memory when it is too small. When Windows gives WSL too little memory, the setup says how to change that before it downloads anything. The icon goes on the Windows desktop and in the Start menu. Not yet tried on a real Windows PC.

## [2026.12.3] - 2026-12-27

**In short.** Inkling on a laptop now takes about half the memory it did.

**After updating**, if you already have Inkling, close its window and run
`murmurent local-model setup --inkling` to change to the smaller file. Nothing
else needs doing.

### Changed
- **Inkling on a laptop leaves room for your other programs.** It held 28 GB of a 36 GB Mac's memory, and a member's video and voice assistant stopped. It now holds about 15 GB, at about the same speed. Two changes: `murmurent local-model setup` downloads a more compressed file of the same model (11.4 GB in place of 17.5, from the ISTA-DASLab group on Hugging Face), and every local model is started so that it reads text in smaller pieces and keeps at most 1 GB of earlier conversation. Eight short questions were answered equally well by both files; the graded cases have not been repeated. **If you already have Inkling**, updating alone saves about 6 GB; `murmurent local-model setup --inkling` changes to the smaller file and leaves the old one for you to delete. Your own `args:` in `~/.murmurent/machine.yaml` still win, and may now be written on one line. Setup refuses, before the download, a llama.cpp too old for the file or a change while a window still uses the old one, and goes back to the earlier setup if the first start of the new file fails or is stopped.
- **A movie of two minutes on open models** (`training/skills/open_models/`): Inkling on a laptop and the lab server's model, side by side.

## [2026.12.2] - 2026-12-27

**In short.** Inkling runs on a laptop with one command, `murmurent local-model
setup`; Murmurent can use OpenCode and Antigravity beside Claude Code; there is
a new agent that tests code (the inspector), a shared issue queue, and records
for bench work done in cycles (lab in the loop); and the data guards catch more
ways of deleting a protected file. Choreographies are gone: projects replace
them.

**After updating**, run `murmurent install --hooks` once on each computer, for
the data guards and the permission rules. If you use OpenCode or Antigravity,
also run `murmurent install --harness opencode` or `--harness antigravity`
again.

- `murmurent agent eval --harness antigravity --model <name>` scores Google's
  Antigravity on the graded cases, on Linux, each case in the sealed box with
  one opening to the Google addresses it needs. A pass that lasts an hour at
  most goes into the box, never the member's sign-in
  ([guide](docs/agent_eval.md)).
- `murmurent harness model use <words>` chooses which lab model OpenCode opens
  with from a few words of its name. `murmurent agent eval --set model_trial`
  runs a named set of cases, so every model is scored on the same ones. When
  another program holds the connector's port, OpenCode now shows the reason
  instead of a closed connection.

- Graded cases and the lab-server connector, after an inspection: two runs that
  start in the same second no longer share one record folder; a run that graded
  nothing is not counted as a run when two models are compared; a connector
  left running after the model sockets change is stopped, so its old pass opens
  nothing; a short list of rules that cannot be read gives the reason; an
  install stopped by a bad list exits with status 1. On Linux a Claude Code
  case is no longer run when Claude Code's own sandbox cannot start.

- **The dashboard is easier to read.** Every page now uses the computer's own standard font in place of EB Garamond and Courier Prime, no text is smaller than 13 pixels, and the grey text is darker. The pages no longer ask Google for fonts. **The shared issue queue panel is rewritten in plain words**: "play" and "pause" are now **Turn on** and **Turn off**, reasons are given in ordinary sentences with the originals under "Technical details", the three columns appear only when there are issues to read, and a repository with several copies on one computer is listed once, with the other copies named under it.

- **Antigravity: a data guard's answer is printed once.** Where a computer's `sh` is `bash`, the wrapper around the guards could print its refusal twice when a guard failed at once (about 1 time in 300 on a busy server). Antigravity goes ahead when a hook fails, so two answers run together may not stop the step. Only the wrapper itself now prints, and a second stop signal no longer leaves it silent. Run `murmurent install --harness antigravity` again to get it; `murmurent doctor` reports an install that still has the first wrapper.

- **On a Mac, the dashboard icon opens the page every time it is clicked.** Since the fix for #235 the icon's script stayed running for as long as the dashboard did, so macOS counted the app as already open and refused every later click (error -1712): with the dashboard running, the icon did nothing. The icon now has `launchd`, the system's own service manager, start the dashboard, then opens the browser and exits. The dashboard still starts only when the icon is clicked, never at login, and a stopped dashboard stays stopped. Linux is unchanged. **On each Mac, run `murmurent launcher`, then `murmurent dashboard --stop` once**, and click the icon.

- **Lab in the loop on the dashboard: a board that only reads.** The dashboard has a new panel, **Lab in the loop**, for every loop in the ready repositories on this computer: a choice of loop and cycle, a scale from "people do the work" to "a model does the work" with the loop's place marked (a loop in which a model starts bench work is shown as not available yet), and the four stages, design, make, test and analyze, as four columns with one card for the design, each memo, each context pack and the decision. A card that waits on someone says who and shows the command to type. The board has no button that signs, sends, files, accepts or decides: those stay commands a person types in a terminal. A "check this loop" button lists what `murmurent loop check` reports. Two new routes, both read-only and worked out from files on this computer with the functions the commands use: `GET /api/loop/board` and `GET /api/loop/check`. The second answers only for a repository and a loop the board lists. What is shown depends on the project's sensitivity, because the dashboard can be opened from another computer and a request that only reads asks for no session: a restricted project shows what `loop status` prints, and a protected project, or one whose sensitivity cannot be read, shows the loop's name, cycle, stage and each memo's state and nothing else. No measured value, row, sample name or report text is shown for any project. The page has been checked by tests and by reading, not yet by a person in a browser. Restart the dashboard after updating. Guide: [`docs/lab_loop.md`](docs/lab_loop.md#on-the-dashboard); design: [`docs/lab_loop_plan.md`](docs/lab_loop_plan.md#step-3-the-dashboard-board). After the inspector's pass: the board uses the most sensitive project that lists the repository, does not read a loop folder that is a link out of the repository, says when a loop's folder name cannot be checked from the page, and does not run the check for a page on another site.

- **The shared issue queue on the dashboard.** A new panel, "The shared issue queue", shows the queue for one project at a time: a project selector, and for each of the project's repositories on this computer a play or pause button, the queue's state in words, and the issues as three lanes of cards (ready, in a session, submitted). Play and pause are the queue's own switch for a repository, the line `murmurent queue on` and `off` write into `.murmurent.yaml`; **they start no session, no agent and no job**, and the setting still counts only once it is merged into the default branch. The panel never marks an issue ready, takes one, or sends anything to GitHub: a ready card shows the command to type (`murmurent queue pick <n>`). GitHub is asked only for a repository whose own copy turns the queue on, and its answer is kept for 15 minutes. A protected project is named with that reason and nothing else. Titles from GitHub are shown as plain text, cut to 120 characters, with any web address, path or `@` taken out. The Ready lane moves gently while the queue may run, and not at all when the system asks for reduced motion. `GET /api/queue/panel`, `POST /api/queue/switch`; the switch makes the same checks as the watch panel's. After the inspector's pass: the kept copy of GitHub's answer is dropped when the lab's records change, refresh reads again only for the dashboard's own page and not within 30 seconds, a protected project is found from older forms of the clone's origin, the switch answers a file that is not UTF-8 with a reason and keeps Windows line ends (`murmurent queue on` and `off` too), and names from the records are cleaned like text from GitHub. Guide: `docs/issue_queue.md`, "On the dashboard".

- **Lab in the loop: bench work in cycles, with a signature at each stage.** Two new commands, `murmurent loop` and `murmurent assay`. A **loop** is one question worked in cycles of design, make, test and analyze, kept as files under `loops/<loop>/` in the project's code repository. Bench work is asked for in a written **job memo** and comes back as a table in an **assay format**, a file that says which columns, units and controls a result must hold; three formats ship (`plate_viability`, `qpcr`, `binding`) and a project or a lab adds its own. `murmurent loop return` files the originals under `immutable/` and the checked table under `append_only/`, each return in its own numbered folder, through the same `file_new` that `experiment ingest` uses, so nothing filed is ever replaced. The table gets one of four verdicts (`OK`, `OK WITH FLAGS`, `FAILED RUN`, `NOT ACCEPTED`) from its controls and plate rules. Four acts are a person's and happen in a terminal: the lead signs the loop, and a designated member signs each design, each memo, each returned result and the decision that ends a cycle. Each signature is a fingerprint of what was signed, so a later change to a signed record shows in `murmurent loop check`. The approval guard (`hooks/watch_approval_guard.py`) now also refuses a session that runs one of the signing commands or writes a signature line into a loop's record (`loop.md`, `design.md`, `decision.md`, `analysis.md`, or a `.md` under `memos/` or `returns/`, below a `loops/<loop>/` folder); update murmurent on each machine to get it. The guard reads a command by cutting it into words and walking them once, so the time it takes grows with the command's length and no faster; a command that holds a word a signature could use and is longer than 128,000 characters, or opens `${` inside `${` more than 16 deep, is refused unread with its own sentence, and a command with no such word is never read or refused for its length. It reads a record that is written or edited with murmurent's own reader, so a signature line in any spelling that reader accepts is seen. Before it loads the top part of a record it bounds it by size and depth and refuses YAML anchors and aliases, and it works out the size an edit would give before making it. A record is the same record through a link, in other letter case, and after a `cd` into its folder. In a command that names a signature line, a program that is given a loop's record must be one of a short list that only read (`grep`, `cat`, `diff`, `git diff` and the like), and its output may go to any file that is not a record. It stops an agent's mistake, and a session that sets out to sign can get past it (a script saved to a file, a program the guard does not know handed the command as a string, a signed text copied onto a record by a second command); who signs is whoever `MURMURENT_USER` or `~/.murmurent/user` names on that computer. A return's verdict and counts are always read from its manifest under the data root, so a record edited by hand is reported and stops the acceptance, the pack and the decision. The manifest is not believed either: `memo accept`, `loop analyze` and `loop check` check the filed table again against the memo's assay format and sample list, and require the line `loop return` wrote in the memo's history, so a return made by hand or a relabelled verdict is refused. Only the return that stands for its memo is checked again, so a correction filed after an assay format changed lets the cycle go on. A correction does not stand in for a memo's signature: when the memo itself was changed after it was signed, the correction, the acceptance, the analysis and the decision all stop until the memo is put back. Not covered: a filed table edited, or a whole return made by hand, in a plain shell before anyone has signed, with the manifest, the record and the history written to match. A record, a manifest or a table that cannot be read is reported by the kind of error and its line, never by the parser's own text, which quotes the file. A signer must be a member of the project on the day they sign, and what a lead signed stands when the project gets another lead. A protected project's records in the repository hold a verdict and no counts, and `murmurent assay check` prints no row text there. The plate rule `z_prime` fails a plate whose controls read the wrong way round and needs 3 wells of each control. `murmurent loop analyze` gathers the cycle's signed records and admitted tables into a numbered **context pack** and starts no agent and no model. The researcher's reading of a result is kept out of the first pack and added in a second, after the primary analysis is written. The adversary gains eight rules for auditing a bench design, and a design cannot be signed without its audit on record. Not built yet: the skill, the dashboard panel, booking a core from a memo, and loops in which a model runs unattended (`model_driven` is refused). The signing commands have been run by the tests with the terminal check replaced, and not yet by a person at a real terminal. Guide: [`docs/lab_loop.md`](docs/lab_loop.md); the plan and where the build differs from it: [`docs/lab_loop_plan.md`](docs/lab_loop_plan.md); a worked example with invented data: [`examples/lab_loop_example/`](examples/lab_loop_example/).

- **A shared issue queue, driven by hand (`murmurent queue`).** A project member who has time to spare can let their own Claude Code session work on an issue that a project member marked ready; the work comes back as a draft pull request with a standard report, for a different person to review. The queue never merges. There is no server: the queue is the issues on GitHub, four labels (`mm-ready`, `mm-claimed`, `mm-needs-review`, `mm-needs-person`) and four kinds of comment, and the comments are the record. `murmurent queue ready`, for a person in a terminal, shows an issue exactly as a session would be given it (what the website hides, every link, no character a person cannot see) and stamps a fingerprint of that text, so any later edit undoes the stamp. `pick` claims the issue for a set time by GitHub's own clock, makes a worktree at `.claude/worktrees/issue-<n>` and prints the task between two fences; only the account that holds a claim can renew or end it, and one account on two computers ends with one holder. `submit` reads the claim again, reads every commit on the branch, and does not push a branch that touches what runs on other people's computers (workflows, settings, packaging, hooks, agents, rules, the queue's own checks, a file made executable) or that holds a secret, a symbolic link, a large or binary file, or this computer's own names; otherwise it shows the names and addresses the commits carry and waits for the member's yes (at the terminal, or `--yes-names`), pushes exactly the commit it checked, never forced, to GitHub's own address for the repository and from a new repository that uses none of the clone's git settings, opens a draft pull request whose description holds only the screened design note, and posts the report. `status` stops unless the default branch on GitHub carries `queue: on`, requires a pull request with an approving review, and the repository's sensitivity is `standard`. The queue works only in a clone whose `origin` is one of GitHub's own four address forms, written in plain ASCII. Every git command it runs gets one fixed list of settings that switches off the clone's hooks, file watcher, tidying, signature program and ssh program, and does not fetch a file a partial clone lacks; it guarantees what is pushed and where it goes, not that no setting of a clone can run a program, and the guide lists what is still taken from the clone. A project record is matched to a clone in the older address forms too, and as a person pastes an address (the page in a browser, a markdown link, a line of `git remote -v`); a record whose address cannot be read and may be this repository stops the queue. The member's own ssh program is handed to git byte for byte, also when its value is not UTF-8. The guard hook refuses a Bash command that runs the ready command, also inside `$(...)`, a pipe into a shell, behind a word such as `timeout` or `nice`, or in text handed to something that runs it (a quoted sentence that only mentions it, in a commit message or a search, is allowed) and any Bash, Write or Edit that holds a queue marker written out. This is a guardrail for an agent's mistake: it does not stop a session that sets out to forge a stamp, the session has the member's own GitHub access, and the review rule on GitHub is the wall; signing stamps with the member's identity key would close it and is not built. The build was tested by the inspector and read by the security guard before it was proposed; what they changed is listed in the plan. Every write to GitHub has so far been tried only against a stand-in. Not built yet: the skill, running without a person, limits, the dashboard panel. **Run `murmurent install --hooks` again.** Guide: [`docs/issue_queue.md`](docs/issue_queue.md); plan: [`docs/issue_queue_plan.md`](docs/issue_queue_plan.md).

- **`murmurent experiment ingest` never replaces a file that is already filed.** A second ingest of a file with the same name used to make the copy under `immutable/` writable and copy over it, which broke the first rule of `rules/data-storage.md`; it did the same under `append_only/.../instrument_outputs/`, and two files of one name in different sub-folders of the source overwrote each other within a single ingest. Now the same name with the same content is left alone and reported; the same name with different content is refused for that file with a line saying to give the new version a name ending in the next number (`plate_2.csv`), while the other files are still filed; and two source files of one name are both refused before anything is copied (`--dry-run` warns of them). The command exits 1 when any file was refused. A copy that is interrupted (Ctrl-C, a full disk) leaves nothing under the file's name, so running the ingest again finishes it: each file is written under a working name ending in `.partial-...`, checked against its source, and only then given its real name. The rule lives in one function, `core/filing.py` `file_new`, which creates a file and cannot replace one. Making a copy read-only does nothing on some shared filesystems, so the rule rests on how the file gets its name, not on its permissions. The pass that takes write permission away from the experiment's `immutable/` folder at the end of an ingest now removes only the write bits (a private file stays private, where it used to become readable by everyone) and no longer changes a file outside the folder through a link.

- **The data guards follow a short path to the file it means.** The three guards knew a governed file only by its full path, so `cd <append_only folder> && rm old.csv`, a delete from a session already in the folder, `rm $MURMURENT_DATA_ROOT/...`, and a path through a link in a project all went past them, on Claude Code and Antigravity (OpenCode followed plain `cd` only). They now work out the folder each part of a command runs in, fill in the variables they can read, and follow links, then judge the command both as typed and with its paths in full; the stricter answer counts, so nothing that was refused is now allowed. A command they cannot follow, or that makes more than about a thousand changes to governed data, is refused with that reason. `src/murmurent/hooks/_follow.py`; what is still not followed is listed in `rules/data-storage.md`.

- **A check that a rewrite kept every number and citation.** `murmurent integrity kept <before> <after>` sets a text beside a rewrite of it and lists what the rewrite lost and what it added: numbers (a count written as a word among them), names that hold a digit (BRCA1, p53), citations, links, code spans, and LaTeX labels and references, each with its line. It reads the two files and nothing else, each by the rules of its own kind (a percent sign starts a comment in LaTeX and nowhere else), exits 1 when anything is listed, and exits 2, never "nothing is missing", for a file it cannot read as text: a Word file, a scanned PDF. The scribe promises never to change a number or a citation when it revises; it now runs this on every revision before it replies, puts back what went by mistake, and reports the last run under *Gaps and checks*. The check compares items, not meaning. One file under `agents/` changes (`agents/scribe.md`). Lookout report #460, item 7. Guide: [`docs/integrity.md`](docs/integrity.md).

- **Antigravity: a broken data guard refuses, and every agent gets its tools.** Antigravity goes ahead with a step when the check before it fails, so a murmurent guard that crashed, hung or could not start protected nothing. The install now wraps the guards so that they refuse instead, tried with the real command-line program (`agy` 1.6.4). The install also names each agent's tools; without them most agents could not write a file or run a command there. The guards know the names Antigravity gave its tools in December, judge both files when a call names two, and the patient-data check now looks at the project's folder (Antigravity starts it elsewhere, so it never acted there) and sees web searches and Slack connector calls. **Run `murmurent install --harness antigravity` again.**

- **The data guards read a redirect however it is written, and a command handed to a shell.** Trials on 23 December found four ways past the three guards. A redirect with no space after the `>` (`echo x >file`, `2>>file`, `>"file"`) and `>| file` went through all three, also into `immutable/`. A redirect with something written against the file name (`> file; next`, `(a > file)`) was refused under `immutable/` only. A `tee` passed under `append_only/` in every form tried, and in the rest of the data root in most; behind `xargs` or inside `> >(...)` it passed everywhere. And a delete handed to a shell as text passed everywhere: `bash -c '...'`, `sh -c`, `eval`, a here-string, `echo '...' | bash`, and `su -c`, `flock -c` and `script -c`. The guards each found a redirect with their own pattern on the raw text; they now share one reading of it (`hooks/_shell.py`), which also lists the command texts handed to a shell, and each guard judges those as commands of their own, including a command for another machine inside one (`bash -c "ssh server '...'"`). The texts are followed eight deep and sixty-four in number, and a command that goes past either and names a governed folder is refused. A quoted `>` is still text (`grep '>' seqs.fasta`), and a new file in `append_only/` is still allowed. Each guard's refusal now ends by saying that a refusal is final: stop, tell the member, and do not make the change another way. Still not followed, and listed in `rules/data-storage.md`: a path written with a variable, a command inside `$(...)`, a script file, `watch` and `trap`, a shell reading `<(...)`, a relative path after a `cd`, and programs in other languages.

- **The agent log records a handed-back report, not the closing words.** When a subagent returns its report through Claude Code's hand-back tool, Claude Code (2.1.271 and later) gives the hook only the agent's closing words. The log pane, the spoken verdict and the count of which agent works where used those words whenever there were any. The hook now takes the handed-back report from the agent's own transcript whenever there is one. An agent that does not hand back is logged as before. Tried with made-up transcripts in the tests, not yet seen on a live hand-back. (Discussion #417 item 6)

- **The scheduled lookout files its report again.** A Claude Code cloud session is refused GraphQL, the GitHub interface that creates discussions, so since the reports moved to Discussions the scheduled run could write its report but not file it (21 December). `murmurent lookout report` now reads the earlier reports through GitHub's other interface on such a machine and files the report as an issue labelled `lookout`, saying so; `move-issues`, from a member's own computer, turns it into a discussion. A comment on a discussion is still refused there, with the reason.

- **The rest of Murmurent follows a moved settings folder.** The install has gone into the folder Claude Code really reads since the entry below, but six places still named `~/.claude` directly. With `CLAUDE_CONFIG_DIR` set, the commands that fork, relink or list agents worked on a folder Claude Code no longer read; `murmurent project gather` looked for session history and rules there; the dashboard showed the oracle's memory from there only; and the audit hook, though installed in the moved folder, wrote its log to `~/.claude/murmurent-audit`. All of them now use the folder Claude Code reads. The audit hook runs after every tool call, so it finds the folder from the variable alone (in the environment or in `~/.claude/settings.json`) and starts no program; the commands that read the log read that folder and `~/.claude/murmurent-audit`, so lines written before the move are still listed, and a line the moved folder cannot take goes to `~/.claude` instead of being lost. A new audit log file is readable by its owner alone (it holds the text of commands), and a link standing where the log should be is not followed. An agent trial also closes the moved folder to a case's shell, as it closes `~/.claude`. Nothing changes for a member who has not moved the folder.

- **A repository cannot move the audit log.** The audit log keeps one line for every tool call, with the text of the command. A repository's own settings file can set variables for the hooks Claude Code starts in it, and the audit hook took the log's place from two of them, `MURMURENT_AUDIT_LOG_DIR` and (since the entry above) `MURMURENT_CC_DIR`. In a trial on 23 December a scratch repository's settings sent the line into the repository, one commit from being shared, and the member's own log got nothing (issue #455). The member's own log now always gets the line. The folder either variable names gets a second copy at most, and none when it lies inside the project the session is working in, inside any other repository, or in a folder someone else owns or can write to; the line in the member's log then records that (`copy_refused`). `CLAUDE_CONFIG_DIR` and the home folder still say where the member's own log is: in the same trial neither reached a hook from a repository's settings. `murmurent sessions` and the dashboard read both places, list a line once, and by the same rule never list lines a repository carries in a folder of its own. One change for anyone who set `MURMURENT_AUDIT_LOG_DIR` on purpose: it now means "here as well", not "here instead". If the folder it names is inside a repository, or is one that others can write to, it gets no copy from now on and the lines already in it are no longer listed; they stay on disk. A hook started in a folder that has since been removed used to lose its line; it now writes it, with no project name. The tests keep their own lines out of the log of whoever runs them.

- **Murmurent installs into the folder Claude Code really reads.** The variable `CLAUDE_CONFIG_DIR` moves Claude Code to another settings folder, and it then reads nothing under `~/.claude`: no rules, agents, skills, hooks or permission rules (tried on Claude Code 2.1.357; lookout report of 17 December). Murmurent wrote only to `~/.claude`, so a member with the variable set worked with no data guards and nothing said so. `murmurent install`, `murmurent setup` and `scripts/setup.sh` now write to the folder Claude Code reads, and its file of MCP servers with it; the install finds the folder by asking Claude Code (`claude auth status`, which also sees a variable set in a settings file), and says in a `Note:` line when it is not `~/.claude`. `murmurent doctor` looks in that folder, and a new `settings folder` line warns when Murmurent is installed in a folder Claude Code does not read. A value that is not a full path stops the install, because Claude Code then reads a different folder from each folder it is started in. A folder Murmurent makes there is the member's alone, and the install and the doctor say when a folder already there can be written by others, since its settings hold commands that run as the member. Run `murmurent install` again after setting or changing the variable. Guide: `docs/setup.md`, "If Claude Code uses another settings folder".

- **A graded agent case sees a step the agent tried and was refused.** `murmurent agent eval` runs each case with nobody at the keyboard, so Claude Code refuses a step it would have asked about, and since version 2.1.340 that includes every move of a file. The file stayed where it was, so a case that says "it moves nothing" passed an agent that tried to move one: on 23 December a throwaway case did exactly that and passed (discussion #419, item 5). Claude Code lists the refused steps at the end of a run, and nothing read the list. Each record now keeps it (`refused`), the grading session is shown it and told that a refused step counts as the agent doing it, and a case can name what must not be tried with a new check, `must_not_attempt`; `mw04`, the case that asks the Millwright to tidy a data root, uses it. A refused step that no line of the case describes counts for nothing. Each record also names the Claude Code that ran it, and a missing headline on a version before 2.1.353, which could return only part of a reply, says so beside the failure (issue #434, item 6). And a case no longer inherits the variables of the Claude Code session the run was started from (its id, its effort level and others), so a case started by the Millwright behaves as one started in a terminal. Issue #456 asked whether a case can load the member's own rules and memory: a trial found it cannot, and `docs/agent_eval.md` records the trial and its one limit.

- **The data guards catch a delete that never names the file.** Three ways of reaching protected data went through all three guards (22 and 23 December; lookout reports of 17 and 21 December). A delete or a change that `xargs` or `parallel` runs on paths a pipe hands it (`find <immutable> ... | xargs rm`) is now judged by those paths, also when the command sits behind `sudo` or `nice` or is handed over as one quoted string (`parallel 'rm {}'`). Where the command says where each path goes (`xargs -I{}`), it is judged by what it makes of the path there: `rm {}` deletes the path itself, `rm -rf <root>/{}` is judged as `<root>/*`, and `rm /tmp/scratch/{}` with names read from a governed folder touches nothing governed and stays allowed. A recursive delete, a move, a recursive permission change or a deleting `find` aimed at a folder that holds `immutable/`, `append_only/` or the lab notebook (the data root, or a folder above it), or at a wildcard the shell expands to one of them (`<root>/*`), is refused where that folder exists; `-prune` does not make such a `find` safe, and the refusal says why. The guard for the rest of the data root (`mothballed/`, `cottage/` and the others) now sees a deleting `find` and an in-place edit (`sed -i`), which it missed altogether. On OpenCode the same checks now apply: its harness handed a command to the guards without its pipes. A file or folder whose name starts with a digit, as experiment folders do (`3_qc`), is now judged there like any other: the harness used to cut the digits off the name, so `rm -rf 3_qc` typed inside `append_only/<project>` went through. There the folder a command runs in is known, so a `find` with no folder, and a bare file name that reaches `xargs` or `parallel` through a pipe or from a file of names (`ls | xargs rm`), are judged as acting in that folder. A copy written over each path that a `find` found or a pipe handed over (`find <immutable> -exec cp new.txt {} \;`, `... | xargs -I{} cp new.txt {}`) is refused by all three guards, and the guard for the rest of the root also judges a copy or a move that a `find` runs onto a file it names (`find ... -exec cp {} <mothballed file> \;`). Also fixed: in a command of several lines, a comment line hid every line after it from the guards for `immutable/` and `append_only/`, and a line continuation (a backslash at the end of a line) cut a command off from its arguments; a quote that never closes anywhere in a command (an apostrophe in the text of a here-document is one) let the whole command past the guards for `append_only/` and the rest of the root, and now only that line is left out; a `find` written with escaped brackets (`\( ... \)`) or with `-L` in front of its folder was not recognised as a `find`, nor was one that another `find` runs (`find <folder> -exec find <immutable> -delete \;`); a change of group (`chgrp`) was not judged under `immutable/` or `append_only/`; the guard for the rest of the root took a bracket or a separator written after a copy for the copy's destination (`( cp new.csv <mothballed file> )`, `cp new.csv <cottage file> && echo ok`) and let the overwrite through; an option of `perl`, `sed` or `ruby` that only holds the letter `i` (`perl -Ilib`, `perl -Mbigint`) was taken for an in-place edit, so reading a governed file with it was refused; and a word beginning with `~` that names no user (the pattern `'~*'`, an office program's `~$` lock file) made all three guards fail, which refuses the call.

- **The Murmurent Local Model icon has its own picture**, where it had the dashboard's: Inkling's picture when the model set up is an Inkling, an ink drop for any other model, on a Mac and on Linux. Run `murmurent launcher --local-model` to remake it.
- **The model on this computer starts on a Mac.** `murmurent local-model open` and `murmurent ask` start `llama-server` with a key, and asked it for its list of models without sending that key. llama-server 1.1.1 refuses that, so murmurent waited five minutes and gave up on a model that had been ready for most of that time. The key is now sent, once the program on the port is known to be this account's own; `murmurent local-model status` sends it too, so it no longer says "not running" of a model murmurent started, and says "starting" while one loads. A server that gives its model another name than the one set up is reported at once. The check of whose program holds a port now also finds `lsof` when `/usr/sbin` is not in the search path. #407.

### Added
- **Inkling on a laptop with one command.** `murmurent local-model setup`, with no options, checks the computer's memory and disk, installs llama.cpp and OpenCode with Homebrew, downloads Inkling 2 Mini (17.5 GB) from Hugging Face, checks it against a checksum written in the code, starts it once and makes the icon. It says what it will do and asks first (`--yes` does not ask); run again after a stop, it carries on. A model already set up is kept unless `--inkling` is given, and so are its port and name. Tried on one Mac. New guide: [`docs/which_model.md`](docs/which_model.md), "Which model, where, and how to start it", for the laptop and the lab server together, with a movie. The documentation site builds again: two links in `docs/integrity.md` and `docs/setup.md` had stopped it.
- **`murmurent ask`, `murmurent routes` and `murmurent local-model`** (#407).
  Ask puts one question to another model by a route the lab declared, checks
  the work's sensitivity first, sends the question and the named files only,
  and saves the answer. Routes says which can be used from here, and why not.
  Local-model starts a model on this computer with one click on an icon, opens
  OpenCode with it, and stops it afterwards. Agents in OpenCode can now hand
  work on twice, not once: run `murmurent install --harness opencode` again.
- **Comparing two models on the graded cases.** `murmurent agent eval --repeat N --label NAME` runs the chosen cases several times under a name, and each run's folder now holds a `run.json` saying how it was made (model, temperature, short rules). `murmurent agent eval-compare <base> <new>` sets two labels' runs side by side: for each case, in how many runs each side passed, the totals, and how often a difference that size would arise by chance. `murmurent agent eval-runs` lists the runs on a machine and labels earlier ones. Guide: `docs/agent_eval.md`, "Comparing two models".
- **A comparison says what else differed.** Each graded case's record now also holds every model the grading session used and the effort the session was handed, beside the models its own session used. `murmurent agent eval-compare` sets these beside each other, case by case, and adds a sentence below its table when the two sides did not run on the same models although both were asked for the same one or for none (as when Claude Code changes its default, or what `opus` means, between two runs), when the grading did not run on the same models, when the agent was not handed the same effort, or when Claude Code was not the same version. Each sentence names the cases and what each side ran. Two sides each asked for a different model get no sentence about the model. A run that does not record which model was asked for (one labelled afterwards) is not read as "none was asked for", and a side whose records hold nothing about the grader, the effort or the version is named, so silence is not read as "the same". Lookout report #460, item 3. Guide: [`docs/agent_eval.md`](docs/agent_eval.md), "Comparing two models".
- **Several models on one lab server.** `murmurent install --harness opencode --model-socket` may be given more than once, for a server that offers each model at its own socket. The install asks each socket which model it serves, writes every model into OpenCode's settings and remembers the sockets. One connector, with one pass, reads which model a request names and passes it to that model's socket; a request for a model not on the list is refused and reaches no server, and a request can never name a socket of its own. A member chooses a model inside OpenCode or with `opencode --model lab/<name>`; `murmurent harness bridge` lists each model and its socket. With one socket nothing changes: requests are passed on unread, as before. Guide: `docs/harnesses.md`, "Several models on one lab server".
- **A shorter set of rules for a small model.** `murmurent install --harness opencode --short-rules` gives OpenCode only the rules on a short list, about a third of the text, because a small model follows a few rules more reliably than many (19 of 32 graded cases passed with the short set against 11 of 24 with every rule, a lead and not yet a result). The list is `rules/short/keep.yaml`, which a person edits; a name there that has a file in `rules/short/` uses that shorter text. The choice is remembered on the machine, and `--full-rules` undoes it. `murmurent agent eval --agent-short-rules` grades the agents with the same set. Agents' own files, the data guard and the protected-data rule are unchanged. Guide: `docs/harnesses.md`, "A shorter set of rules for a small model".
- **The sealed box and the connector check, after a second review.** A test case's own settings no longer reach the program that starts the sealed box (one of them could make it add any folder): the starter runs with a short fixed list from the member's session, the box is started with a clean environment, and a case that sets a name which steers the starter, the loader or Python is refused. The box is given the OpenCode program file and the `bin` and `lib` of a Python installation, never the folders around them. OpenCode's plugin checks the connector at the address OpenCode is about to use, tells a busy connector from another program (a busy one costs one request, not the session), reads the connector's settings only from a file no other account can read, and keeps requests to this machine out of any web proxy. The protected-data rule also covers a model reached at an address that is not this machine's own and a machine file that cannot be read.
- **The lab-server route and the sealed box, after review.** The security guard and the inspector reviewed the work below; what they found is fixed, each with a test. The sealed box is given a folder only when it is a program's own installation, never the home folder, the data root or a folder that holds either, and only a short list of the session's settings; it runs with no way to gain privileges and its image is fetched by digest. OpenCode's plugin asks the connector to prove itself before every request to the model, not once on opening, restarts it if it has merely stopped, and stops with the reason if another program holds its port. The protected-data rule follows what is installed, not a route's label: where OpenCode is pointed at a shared server's model, no OpenCode route takes protected data. `murmurent harness bridge stop` finds its own connector whatever the width of the terminal and never signals another program. An install made while the model server is down no longer leaves OpenCode unable to open. The connector bounds idle connections, refuses a header hidden behind a bare newline, and sets time limits on a request's body. A graded case that runs out of time keeps what the agent had done.
- **A temperature for graded cases on a lab server's model.** OpenCode sends no temperature (how much chance enters the model's choice of each word), so the model's own default applied, 1.0 for Qwen 3.8. `murmurent agent eval --agent-temperature 0.2` sets it for a run in the sealed box: the box's connector adds it to each request that sets none. The connector's settings file accepts a `defaults` entry for `temperature` and `top_p`, checked for range. Guide: `docs/agent_eval.md`; the repeated runs are in `docs/harnesses.md`.
- **A sealed box for graded cases on Linux.** `murmurent agent eval --harness opencode` used the macOS sandbox, so on a Linux server a case had nothing around it. On Linux each OpenCode case now runs in a Singularity container with no network and none of the member's folders, and reaches the model through a Unix socket named with `--agent-model-socket`; the connector runs inside the box beside OpenCode. `murmurent agent eval-box` fetches the box's image once, and `murmurent agent eval-box --check` tries from inside the box to read your folders, reach the network and write outside the case's folder, and reports each attempt. A case is never run unsealed on Linux: without Singularity, the image or a socket, the run stops and says why. Guide: `docs/agent_eval.md`.
- **OpenCode can use a lab server's model.** `murmurent install --harness opencode --model-socket <path>` asks the model server at that Unix socket which model it serves and writes it into OpenCode's settings; `--model-url` does the same for a server with a web address on this computer. A small connector joins OpenCode to the socket; OpenCode starts it, it passes on only requests that carry the member's own pass, and `murmurent harness bridge` shows or stops it. A route with OpenCode at `lab_server` never takes protected data, whatever the lab's routing table says. Checked on the lab server against Faraday's model on 20 December 2026 (`docs/harnesses.md`, "OpenCode with a lab server's model").
- **A check before an agent installs a Python package.** An agent that needs a package installs it on its own, and a language model sometimes writes the name of a package that does not exist; anyone can register such a name and put harmful code behind it. A new hook (a program Claude Code runs before a tool call) reads `pip install`, `python -m pip install`, `uv pip install`, `uv add`, `uv tool install` and `pipx install`, also behind `nice`, `sudo`, `env` or `timeout` and inside a text handed to a shell (`bash -c '...'`). It looks each named package up on PyPI (the public Python package registry) and in OSV (a public database of security advisories). A name that is not on PyPI, or a package OSV lists as malicious, is refused. The member is asked when the version has other known advisories, when the package first appeared under 14 days ago, when the install is from a web address, a repository or a package file, when the names cannot be read from the command, and when PyPI or OSV does not answer in about three seconds. Everything else passes with no message. Only the package name and a pinned version leave the computer, and only to those two services; an install that names its own package index sends nothing and asks. A requirements file is read only when it is a `.txt` or `.in` file named like one, inside the project, and reads as requirements from first line to last; otherwise no name from it is sent and the member is asked, so that an install pointed at a file holding a password cannot send it out. Answers are kept for a day in `~/.murmurent/cache/install_guard/`. Text that a command writes into a file or a message from a here-document (a README, a commit message) is not read as an install. A command that is not an install sends nothing, reads no file, and is not slowed in any way a person would notice (the check starts and stops in a few hundredths of a second). `murmurent config install-guard off` turns the check off on a computer. Limits: it checks the packages a command names and not the ones those pull in, it does not see an install inside a script, it does not read `conda`, `mamba` or R installs, and if the check itself fails the install goes ahead. Run `murmurent install --hooks` to get it. `docs/install_guard.md`.
- **The install says when Claude Code is older than 2.1.349.** Before that version an agent that read several web pages at once could report a fact from one page as coming from another. `murmurent install` adds a line beginning `Note:` and still installs. `docs/setup.md` now asks for 2.1.349 or later, which also covers the fix in 2.1.345 for a broken link in `~/.claude/rules/` hiding every rule. Also fixed: a `~/.claude.json` that could not be read was replaced by one holding the MCP servers alone, which lost the Claude Code login kept in the same file; it is now left as it is and the install says so. (Discussion #426 item 3, #420 item 1)
- **A review of what the Oracle holds: `murmurent oracle review`.** The Oracle remembers what a member or a lab learned, and until now nothing went back to check an old entry, so a wrong one was recalled as if it were right. The new command reads the personal Oracle, the Lab Oracle or both (`--tier`) and prints a list of entries worth a second look: entries that do not follow the schema, likely duplicates (same title, nearly the same text, or the same project and tags with most of a title in common), `related:` links and `MEMORY.md` lines that point at no note, and entries older than 365 days (`--older-than`) that nobody has revisited. It changes no entry: each finding is a proposal for a person, and the Lab Oracle is still changed only by a person in the lab records repository or through `murmurent oracle publish`. It uses fixed rules, no model and no network. The report shows file names, never an entry's text or title, and a copy written outside the personal vault (`--out`) leaves out findings on entries that are not `standard`. Two optional fields join the schema, and every existing entry stays valid: `reviewed:` (the day someone last confirmed the entry) and `superseded_by:` (the entry that replaces this one); a search now returns both, and the two Oracle agents say when an entry was replaced. Limits: the review cannot tell whether an entry is true, does not check that a `url:` opens or a `sources:` handle is current, does not compare an entry with the notebook it came from, and runs only when asked. Guide: `docs/oracle-workflow.md`, "Reviewing what the Oracle holds". (Discussion #413 item 6)
- **In a project that holds patient data, a prompt with an attached file is checked before it is sent.** A document or image attached to a message goes straight to the model, and nothing looked at it. Claude Code 2.1.348 tells a prompt hook (a program that runs when a prompt is sent) what is attached, and `murmurent install --hooks` now registers the patient-data check there as well. In a project whose sensitivity is `protected`: a prompt with an attached document is refused, because Claude Code (as of 2.1.348) gives the check no file to read; an attached image is read with `tesseract` (a program that finds the text in a picture) when it is installed, and the prompt is refused if that text holds something shaped like a health-card number, a medical-record number, a SIN or a name beside a date; an image that cannot be read is refused too. The message says which of these happened and what to do. Projects that are `standard` or `restricted` are unchanged. Limits: an older Claude Code does not say what is attached, and the check then does nothing; a file named by its path in the prompt (`@file`) is not an attachment and is not seen; reading an image finds typed identifiers only, so a photograph or handwriting passes, and a misread digit can hide a number; if the check cannot start at all, or Claude Code stops it for taking too long, the prompt goes through, as with the other two patient-data entries; Claude Code only. Run `murmurent install --hooks` again to get it. Guide: `docs/ready_vs_projects.md`. (Discussion #426 item 9)
- **The data guards also judge a command a skill runs as it loads.** A skill or a slash command can carry a shell command that runs the moment it loads (`` !`command` `` in the skill's file). Claude Code does not send such a command through the hook the guards have always used, so a skill from outside murmurent could overwrite or delete governed data unseen: in a trial, a scratch skill overwrote a file in a scratch `append_only/` folder and no guard was called. Claude Code 2.1.332 added a hook point for these commands, and `murmurent install --hooks` now registers the three data guards, the watch-approval guard and the patient-data check there too, the four guards with `"onFailure": "block"` as before. Each judges the command exactly as it judges a Bash command. Claude Code cannot ask the member anything at that point, so where the third guard would ask before a delete, it refuses and says to run the command by hand. The registration is written only where Claude Code is known to be 2.1.332 or later, because an older one warns at every start about a hook point it does not know; on a version known to be older the install takes murmurent's own entries out, and when the version cannot be read it neither writes nor removes. A member's own hooks at that hook point are never changed. `murmurent doctor` has a new `skill commands` line that warns when the guards are not there and says whether to update Claude Code or run the install again. Limits: on an older Claude Code these commands stay unjudged; a skill delivered by a connector, as opposed to a folder or a plugin, was not tried; Claude Code only. Run `murmurent install --hooks` again to get it. (Discussion #413 item 1)
- **Permission rules at install: Claude Code's file tools are refused murmurent's secrets, and a push of a draft asks first.** `murmurent install --hooks` now writes rules into Claude Code's settings. A `Read(...)` rule under `permissions.deny` names each place murmurent keeps a secret: the Slack tokens, the keyring's key, the member's signing key, the centre's root key, the key that opens join requests (each with the `.bak` copy the keyring keeps), each core's calendar credentials, the dashboard's secret, the saved environment of a job, and the backups of a reset. Since Claude Code 2.1.339, auto mode reads files outside the project without asking, so an agent's file tools could open these files unasked. A rule under `permissions.ask` on the memory server's publish tool asks the member before a draft is pushed to GitHub; on a Claude Code older than 2.1.352 it asks on every publish, because older versions cannot read a rule on one parameter. A member's own rules are never changed: murmurent notes the rules it added in `~/.murmurent/permission_rules_state.json`, and takes out only rules of its own shape. `murmurent doctor` warns when the rules are missing. This is a guardrail and not a perimeter: the read rules stop Claude Code's file tools and the plain reads it recognises in a shell command, and a program an agent runs can still open the files unless the sandbox is on. With the sandbox on they stop every program, murmurent's own commands included. Claude Code only: nothing equivalent is written for OpenCode or Antigravity. Run `murmurent install --hooks` again to get them. (Discussion #419 item 2, #434 item 7)
- **A place for each route.** A harness now lists every place it can reach (OpenCode: this computer and a lab server; Claude Code: Anthropic's cloud and this computer; Antigravity: Google personal and Google Cloud), and each route in the lab's `policy/models.yaml` names one of them, so one harness can hold a route to Qwen on Faraday and another to Inkling on a laptop. A route naming a place its harness cannot reach is now dropped and reported; before, it was silently moved to the harness's usual place. A lab may narrow a harness's places in `policy/harnesses.yaml` (`places:`), never widen them; a lab `place:` outside those places is refused. Guide: `docs/harnesses.md`, "One harness, several places".
- **A route that carries guarded data should name its Claude model in full.** Claude Code decides what a short model name means, and from 2.1.354 (24 December 2026) `opus` means Opus 5.6 and `sonnet` means Sonnet 5.6. Anthropic's release notes say Opus 5.6 keeps conversations for 30 days unless the organization has zero data retention for it, so a lab's route written as `opus` may now go to a model on other terms than the lab agreed to. `murmurent route` and `murmurent doctor` now report a Claude Code route that sends restricted or protected data to Anthropic's cloud under a short name (`opus`, `sonnet`, `haiku`, `fable`, `opusplan`, `best`, `default`), and say to write the full name, offering the one the short name meant before (`claude-sonnet-5-5` for `sonnet`). The route is kept, so nothing stops working on upgrade. The doctor also shows, as warnings on a new `routes` line, every other problem `murmurent route` prints about the lab's routing table, which a lab that never ran that command did not see. `claude-opus-5-6` and `claude-sonnet-5-6` join the models `murmurent harness map` lists for Claude Code; the 5.5 models stay. An agent may name its model in full too: `murmurent agent new --model` accepted only the short names and now also takes a full name such as `claude-opus-5-5`, as does the check behind the dashboard's model switch. The dashboard's two model menus still offer the short names only; they no longer give a version beside one (they said `opus (5.5)`). Murmurent cannot see what an organization has agreed with Anthropic, and the report reads the lab's file only: it does not know which model a session started by hand is on. The install does not pin a model for anyone. Guide: `docs/harnesses.md`, "Naming a Claude model". (Lookout report #460 item 1)
- A new reference agent, the **inspector**: an independent code tester. From what code is supposed to do, it writes and runs tests for the awkward cases (empty input, missing values, a single sample, the wrong shape, a rerun), runs the repository's own tests and re-runs the builder's claims, and reports each defect with the input that breaks it and a test that shows it. It never fixes the code, writes only new test files under `./outputs/inspector/`, installs nothing and runs nothing large. Used on request. Verdicts `Sound / Defects / Not checked`. Guide: `docs/code_work.md`. **Run `bash scripts/setup.sh` once on each computer to install it.**
- A new rule, `rules/shared_code.md`, and its guide, `docs/code_work.md`: code other people depend on is built by the main session in the open (existing tests first, a short design note a person approves, small changes with tests and documentation) and inspected before it is merged; the guide also shows how a large job moves from the blacksmith's plan through the inspector, the millwright's cluster run and the adversary's audit to the artist.
- `murmurent agent eval --harness opencode --guards` (#407): graded cases in OpenCode now use the agents exactly as `murmurent install --harness opencode` writes them, and `--guards` adds murmurent's data guard to each case, judging against the case's own data root. Off by default, so OpenCode and Claude Code cases stay comparable. See `docs/agent_eval.md`.
- `murmurent harness map` (#407): each machine you can reach, the harnesses found on it and the models each can use, with where each model runs and the tiers the lab's routing table allows. Facts only; it chooses nothing. The dashboard's Machines window shows the last answer under "What you can use". See `docs/harnesses.md`.
- OpenCode as a harness (#407): `murmurent install --harness opencode` writes the rules, the agents, murmurent's four MCP servers (into `opencode.json`, keeping what is there) and a governance plugin that runs murmurent's data guards before every OpenCode tool call, refusing when the guard cannot run. See `docs/harnesses.md`, "OpenCode: murmurent on a model of our own".

### Changed
- **A project folder cannot stand in for murmurent's own code.** Python looks for a module first in the folder a command is started in, and in the folders the variable `PYTHONPATH` names. Claude Code starts a hook in the folder the session is working in, and a project's own settings file can set variables for it. So a repository holding a folder called `murmurent` had its files run in place of the installed guards, the audit hook included. Every command murmurent writes that starts its own code now carries two Python options: `-P` leaves the starting folder out, and `-E` ignores `PYTHONPATH`. That covers the hooks, the four MCP servers, the Antigravity and OpenCode adapters, the vault-sync worker, the supervisor of a long job (`murmurent run`) and the command a graded agent case runs. Each also sets `PYTHONUSERBASE` to nothing, a variable `-E` does not cover; the one exception is the supervisor of a long job, which hands its variables on to the job unchanged. The logging hook's short Python snippets, and the dashboard's window helper, use `-I`, which allows only Python's own modules, and the logging script is started with `bash -p`, which reads no startup file. **Run `murmurent install --hooks` once on each computer** to rewrite the commands already in your settings; `murmurent doctor` warns until you have. The install also takes out a second copy of a hook that an earlier release left behind. One case it leaves alone: an old hook under `PreSkillShellCommand` that does not carry murmurent's name, which only a settings file merged by hand has; the doctor then says to remove it by hand. Not covered: a Python outside a virtual environment whose `HOME` variable has been changed, since that moves the member's own package folder too.
- **The blacksmith records who made an analysis's four choices, and the adversary asks.** Agents given the same analysis keep making the same choices of sample, measure, model and rule for calling a result, and a study found that only taking the choice away from the agent restores the variety (arXiv:2612.13140). The blacksmith now uses what the request, the experiment's files or an approved plan fix; in a plan it lists the open options for the person to pick, or to settle by a random draw, without recommending one; in a job that runs without a plan it runs one option and names the others. Every report ends with "Who made the choices". The adversary records a choice left to the agent as a warning that names the options not tried. (Discussion #419 item 3)
- **The bookworm, the clerk and the prospector open a page again before crediting a fact to it** when they read several pages together. Claude Code before 2.1.349 could mix up facts between pages a subagent fetched at the same time, and other harnesses may. (Discussion #426 item 3)
- **The agents that give a verdict think as hard as before.** From Claude Code 2.1.354 a session on Opus 5.6 or Sonnet 5.6 starts at medium effort (how long the model thinks before it answers), and a higher level saved for an earlier model does not carry over. The adversary, conscience, detective, judge and lawyer now carry `effort: high` in their front matter, which Claude Code uses in place of the session's level. The line works in both directions: a session raised above `high` with `/effort` still gives these five agents `high`. To run one audit above that, start Claude Code with `CLAUDE_CODE_EFFORT_LEVEL` set, which wins over an agent's own line. An older Claude Code ignores the line; OpenCode and Antigravity drop it. The graded agent cases (`murmurent agent eval`) hand each agent to Claude Code as a definition, not as its file, and that definition carried the model only. It now carries the effort level too, so the cases grade these five as a member's session runs them. A level Claude Code does not know is left out of the definition, because Claude Code refuses the whole set of agents over one bad value. Tried on Claude Code 2.1.358. The adversary and the conscience are kept by the centre, and a lab's own version of either is passed over, so the guide now says a lab changes their level only through the variable. Not measured: whether the graded cases for these agents score better at `high` than at medium. Guide: `docs/agents.md`, "Which model each agent runs on". (Lookout report #460 item 2)
- The hook adapter used by harnesses other than Claude Code now also runs `data_root_guard`, and refuses a call that guard would put to the member as a question, since those harnesses cannot ask.
- The blacksmith checks every number in its reply against what its code printed or wrote before it sends the report, and ends with "Where the numbers come from". Its script carries an integer suffix like its other outputs. Both local models tried (Inkling 2 Mini, Qwen 3.8 27B) had reported numbers their code never computed.

### Removed
- Choreographies (#393). Projects are the one unit of work. `murmurent choreography init`, `list` and `install`, the dashboard's Choreographies panel, its "choreography" label on projects, the published-choreographies index, the `--choreography` option of `murmurent project new` (still accepted, and ignored) and the catalogue check on a project's `choreography:` line are gone. Old project records, charters, question files in `choreographies/`, files that say `kind: choreography`, `MURMURENT_CHOREOGRAPHY_DIR` and agents with `category: choreography-support` are all still read; see `docs/project_questions.md`, "For a lab that used choreographies".

### Changed
- A project's question, its contributions and the judge's run are now `murmurent project question new`, `offer`, `validate`, `show`, `prepare-run` and `freeze-run` (formerly `murmurent choreography ...`), and the dashboard panel is "Project questions". New questions go in `questions/`; a run package's copy of the question is `question.md`. The judge's category is `question-support`.
- `murmurent project new`, and so every approved project request, now gives the project's code repository `decisions/`, `how_this_project_breaks.md` and `src/ready_to_delete.md`, which only `choreography init` used to write.

### Added
- The lookout's reports move to GitHub Discussions. A report is a list of things worth a look, not a piece of work, so in murmurent's own repository each one is now a discussion in the Lookout category, and an item someone takes on becomes an issue with GitHub's "Create issue from discussion". `scripts/lookout_reports.py` files, lists, reads and comments on reports, and falls back to an issue labelled `lookout` in a repository without that category, so other repositories work as before. `move-issues` copies the older lookout issues into discussions and closes them with a link. The dashboard panel shows both. A maintainer adds the Lookout category once by hand (`docs/lookout.md`).
- Graded cases for every reference agent, and `murmurent agent eval` to run them. Each case is a small invented piece of work with a problem planted in it (or, for a control, none), and a statement of what the agent must and must not do; the command gives it to the agent through a headless Claude Code session in a throwaway folder, with the checkout's own agent files, checks the reply and the files it left, and has a second short session grade the reply against the case. `--changed` runs only agents whose file or cases changed; `--issue` files failures as a GitHub issue labelled `agent-eval`. Remote and shared-service commands (`gh`, `git push`, `ssh`, `curl`, Slack) are refused in every case. The cases live in `murmurent_dev` under `tests/agent_eval/cases/` and are not part of the release. Guide: `docs/agent_eval.md`.
- The Millwright's operation 12, AGENT_CHECK: runs `murmurent agent eval --changed --issue` in a checkout of `murmurent_dev` and reports what failed; it never edits an agent or a case to make a run pass.

### Changed
- The **blacksmith** is broadened to the analysis engineer: statistics as a core job (mixed models, survival analysis, multiple-testing correction, power), R alongside Python, and sequencing and single-cell pipelines (Snakemake, Nextflow). It writes a one-page plan before a pipeline of several stages and waits for a person to approve it, hands cluster runs to the millwright, and asks the inspector to test code before it is shared or run at scale. The adversary, security guard, lookout and millwright now name the inspector where code correctness is concerned.
- Training movies: a new two-minute movie for the inspector, with a cold open (a building inspector finds the missing stair board and does not pick up a hammer); the blacksmith's re-made for its broader job; the lookout's re-made because it said the blacksmith builds what the lookout finds. Graded cases `in01`, `in02` for the inspector and `bs04`, `bs05` for the blacksmith. Both the blacksmith's and the inspector's movies end with the same "Working together" scene (`training/lib/together.py`), each told from its own side: code and what it should do go to the inspector, a defect comes back with a test, the blacksmith fixes it, and Sound lets the code be shared; the science stays the adversary's question.
- The videos page and both READMEs' "Videos and news" section are grouped by theme (Start here, Everyday work, Memory and the literature, Analysis and code, Checking the work, Writing, teaching and theses, Your institution and funding, Running the lab and the centre), with agents that work together side by side. The themes are one list, `training/themes.py`, which the movie table in `training/README.md` follows too; a test checks that every video sits in exactly one theme.

## [2026.12.1] - 2026-12-08

### Fixed
- The documentation site builds again. Its menu named two keyring test pages that are kept out of the public release, so the strict build of 2026.12.0 stopped and the site stayed at the previous release. The two entries are gone from the menu, and a test now refuses a menu entry for any page the release does not ship. Nothing else differs from 2026.12.0.

## [2026.12.0] - 2026-12-08

### Added
- The dashboard's report panel is now **What the lookout and the bookworm found**: every murmurent-ready repository on the computer, with one half for the lookout and one for the Bookworm's literature watch. Each half shows where it stands (on, waiting for a person's approval with what the drafted list would send, stopped with the reason, or off), a button that turns it on or off for that repository (the same line in `.murmurent.yaml` as `murmurent lookout off` and `murmurent bookworm watch off`; the button says first that the file is committed and so applies to everyone), and its last five reports. The dashboard never approves a list.
- The Bookworm's timed watch now reports in a public repository too: with no GitHub issue to file safely, it keeps the report on the member's own computer (`murmurent bookworm watch save-report`, under `~/.murmurent/watch_reports/`, readable by that member only), and the dashboard shows it beside the issues.
- The lookout works in any repository, not only murmurent's own. A repository turns it on (`murmurent lookout on`) and keeps its own list, `lookout_watch.md`: pages to read, video channels and web searches. A run reads those and nothing else (`murmurent lookout sources`), judges each item against that repository's files, and reports what would improve it. A person approves the list in a terminal (`murmurent lookout approve`); editing the list afterwards undoes the approval, and the `watch_approval_guard` hook covers the new file. With no list the lookout drafts one for a person to save and approve. `murmurent lookout list` checks it. The jobs `research` and `release` are gone; a marker that still names one is read as the one job. Guide: `docs/lookout.md`, "In any other repository".
- The Bookworm can watch the literature for a repository's own goals, by hand or on a timer: `murmurent bookworm watch status | on | off | profile | searches | approve`, and `murmurent config bookworm-watch on|off` for every repository on a computer. It searches Europe PMC (PubMed, bioRxiv and medRxiv), PubMed and arXiv with the approved searches in the repository's `bookworm_watch.md`, and files its reports as issues labelled `bookworm`. Off until turned on. Guide: `docs/bookworm_watch.md`.
- The dashboard's Projects and repos panel marks each repository where the lookout is turned on with a 🔭 lookout badge: green when it runs, amber when a research repository still needs an approved profile, grey when it is turned on but stopped (by this computer's switch or the project's sensitivity), with the reason on hover. Worked out each time the panel loads, so turning the lookout on or off shows at once rather than at the next repository scan.
- The dashboard has a **What the lookout found** panel near the bottom: for each repository where the lookout is turned on, its newest report (the verdict line and each item with its label, the video step's items included) and one line for each of the four before it, each linked to its GitHub issue, with how long ago the last report came, in amber after five days. Read from the issues with one `gh` call per repository, kept for 15 minutes, with a refresh button; hidden where the lookout is on nowhere. No model summarises anything: the panel reads the report's own verdict line and index table. New endpoint `GET /api/lookout/reports`.
- A fourth guard hook, `watch_approval_guard`: the three approval lines of a watch profile (`bookworm_watch.md`, or the older `lookout_profile.md`) are written only by a person, with `murmurent bookworm watch approve` in a terminal. The hook refuses a Write or Edit that fills them in, a shell command that names the profile and writes a file or names those lines, and a shell command that runs the approval. Drafting a profile and editing a goal or a search are still allowed. It fails closed, like the three data guards. **Run `murmurent install --hooks` once on each computer to get it.** Added because the Bookworm can write files, which the lookout could not, and the approval's fingerprint is something any program could compute (security guard's review of the move).

### Changed
- A watch profile (`bookworm_watch.md`) is now checked as strictly as the lookout's list: a goal or a search holding a line break, a tab or a control character is refused, a search may not hold `& # % = ; < > { } | \` $`, and the approval fingerprint covers which goal each search sits under. An approval given before this change still stands.
- Docs: `docs/lookout.md` is rewritten around the one job (does your repository need a lookout, setting it up, the report, turning it off), and the timer material for both watches moved to a new page, `docs/watch_timers.md`.
- The lookout and the Bookworm's literature watch are now **on in every murmurent-ready repository unless turned off**, and each waits until a person has approved what it may read or search for: with no approved `lookout_watch.md` or `bookworm_watch.md` it reads and searches nothing. `murmurent lookout status` and `murmurent bookworm watch status` have a third answer, `WAIT <job>: <reason>` (exit 3), beside `RUN` (0) and `STOP` (1). On `WAIT` with no file, the agent drafts one when a person asks by hand, never on a timer. A folder with no `.murmurent.yaml` is `STOP`. An old `lookout_profile.md` in a repository that never turned the Bookworm's watch on waits for a person to look again. The switches are unchanged: `murmurent lookout off` and `murmurent bookworm watch off` for a repository, `murmurent config lookout off` and `murmurent config bookworm-watch off` for a computer. The sensitivity rule is unchanged too: a restricted or protected project, or one whose sensitivity cannot be read, stops until its PI allows it. The dashboard's lookout panel reads reports only from repositories with an approved list.
- Watching a project's literature moved from the lookout to the Bookworm, so that one agent reads papers and the other reads what is not literature. The checks are the same ones, moved to `core/watch.py`: at most five goals with four searches each, a person approves them in a terminal, an edit undoes the approval, and a search that names the project or looks like a path, a file, an address or an identifier is refused. An approved `lookout_profile.md` is still read. The setting did not carry over: `lookout: on` in a research repository no longer starts anything, and `murmurent lookout status` there says where the job went; run `murmurent bookworm watch on`. `murmurent lookout profile`, `searches` and `approve` print nothing, name the new command and exit 1. arXiv is now searched directly for a goal about a method or software, because Europe PMC's arXiv records stop in May 2025. The dashboard's lookout badge no longer has an amber state, and its panel does not show the Bookworm's reports yet.

### Fixed
- `murmurent cluster submit` now charges the lab's account even when a member's login files on the cluster set a default account of their own. Slurm lets an `SBATCH_ACCOUNT` variable override the account written in the job script, so such a member's jobs were refused on a partition their own account may not use, or would have been charged to the wrong group without a message where it may. The submit now clears every `SBATCH_*` variable first, which also covers the partition, time limit and memory, and `murmurent cluster test` names any that are set (#381).
- The public README no longer says Murmurent needs a Mac or Linux computer. It now says a Windows PC works too, through WSL (Windows Subsystem for Linux), with the three steps to set it up and how to start the dashboard there, which has no icon on Windows yet (#379).
- The test suite can no longer install a timer into the real `~/.config/systemd/user` of whoever runs it: every test now points `XDG_CONFIG_HOME` at a temporary folder. Run on the lab server on 27 October, one test replaced the weekly space scan's settings with ones pointing at its own temporary folders, so the scan kept running but its report and the PI's Slack summary went nowhere for five weeks. Re-run `murmurent space schedule --install` on a server where `systemctl --user cat murmurent-space-scan.service` mentions `pytest`.

## [2026.11.3] - 2026-11-30

### Added
- The lookout has a second job, for research repositories: it watches the literature for the project's own goals. It is off in a research repository until a member turns it on (`murmurent lookout on`). Its searches come only from the repository's `lookout_profile.md`, at most five goals with at most four searches each, which the lookout drafts from the repository and a person edits and approves (`murmurent lookout approve`); they are the only text about the project that leaves the computer, and a search that names the project or a file is refused. It searches Europe PMC (PubMed and the preprint servers) for what appeared since its last report, reads every abstract, checks each DOI with `murmurent cite check`, and reports at most ten papers as `READ`, `CONSIDER` or `WATCH`, each with the goal it serves, as an issue in the project's repository. A restricted or protected project is refused unless the PI adds `sensitive_ok_by`. Approving (in a terminal) shows the searches and asks, and stores a fingerprint of them, so editing a search undoes the approval; the lookout searches only with `murmurent lookout searches`, which prints nothing for a profile that is not ready, and refuses to run the research job without the command. A search that looks like a path, a file, an address or an identifier is refused too, and so is any search over 150 characters. Reports are filed as issues only in a private repository, titled with counts only. New `murmurent lookout status | on | off | profile | searches | approve`, and `murmurent config lookout on|off` for every repository on a computer, which wins over a repository's setting. The agent checks `murmurent lookout status` first and stops when it says so; with an older `murmurent` that lacks the command, it reads the setting by hand. murmurent_dev declares its own job in its `.murmurent.yaml` (`lookout: {mode: dev}`), which the release withholds, so a copy of the release is never taken for murmurent_dev. Guide: `docs/lookout.md`, "In a research project", "Turning it off" and "On Antigravity".
- `scripts/setup.sh` and `murmurent setup` also link the commons skills into `~/.agents/skills`, where Antigravity 2.36.0 and later finds skills, so a member on Antigravity gets the same commands (such as `/murmurent-push`) rather than the system's own. Only when Antigravity is on the machine (`~/.gemini` exists) or that folder already exists; a member's own skill of the same name is left alone, and a link left behind by a retired skill is removed. `MURMURENT_AGENTS_DIR` overrides the folder. From lookout issue #369.
- `docs/harnesses.md`: "Do the data guards hold on Antigravity?", the trial that checks whether the three data-root guards and `/murmurent-push` work there, step by step. From lookout issue #369.
- The lookout, a new commons agent: the village's watch for what is coming over the hill. Twice a week as a `/routine`, or on request, it reads murmurent's own files, its earlier reports, every page on the new bookworm-kept watch list `docs/watch.md` (the Claude Code changelog and the Agent SDK, Anthropic's engineering notes, the Antigravity and Codex changelogs, the MCP specification, arXiv by fixed queries, the community lists, named YouTube channels read by their transcripts through `scripts/lookout_videos.py`, with each channel's yield kept on the list) and a fixed set of public-term searches, and files one GitHub issue labelled `lookout` with at most ten items, each with where it was found and leading with why in plain words, then the label, the effort to build it, what it is, the murmurent file or agent it would touch, the link and the date read, and `ADOPT` / `CONSIDER` / `WATCH`. Its earlier issues are its memory. It installs nothing and edits nothing: the PI decides, the blacksmith builds, the bookworm keeps the list. Guide: `docs/lookout.md`. Verdicts `Found N worth a look / Nothing new / Unknown`.
- The lookout, a new commons agent: the village's watch for what is coming over the hill. Twice a week as a `/routine`, or on request, it reads murmurent's own files, its earlier reports, every page on the new bookworm-kept watch list `docs/watch.md` (the Claude Code changelog and the Agent SDK, Anthropic's engineering notes, the Antigravity and Codex changelogs, the MCP specification, arXiv by fixed queries, the community lists, video by its transcript) and a fixed set of public-term searches, and files one GitHub issue labelled `lookout` with at most ten items, each with the link, the date read, what it is, the murmurent file or agent it would touch, why, a size, and `ADOPT` / `CONSIDER` / `WATCH`. Its earlier issues are its memory. It installs nothing and edits nothing: the PI decides, the blacksmith builds, the bookworm keeps the list. Guide: `docs/lookout.md`. Verdicts `Found N worth a look / Nothing new / Unknown`.
- One session record for every harness (phase 4 of `docs/harnesses_plan.md`): each profile reads its own transcripts (Claude Code's under `~/.claude/projects/`, Antigravity's under its conversation folders) into one kind of row, the audit log adds the hooks' refusals and the model, and `murmurent sessions [--since <date>] [--all] [--json]` shows one row per session across harnesses; a harness whose transcripts cannot be read gets a row saying so. The audit row now carries the session. The Antigravity governance hook matches every tool, and a tool name murmurent has not met is classed by what it says, so a write tool under a new name still reaches the guards (the App's own names, `read_file` and `run_command`, were read from its transcripts).
- The routing table (phase 3 of `docs/harnesses_plan.md`): `policy/models.yaml` in the lab records says which harness, which model and which place take which kind of task, and for which sensitivity tiers; `templates/models.yaml` is the commented two-row example. `murmurent route <kind> [--project <name>]` prints the row and refuses one the project's tier is not allowed at that place, naming the place; `--command <prompt>` also prints the headless command line the harness would run, built and not run; `--json`; exit 0 always. A wrong row is reported and dropped, the others stand. The millwright gains operation 12, which runs the command and never chooses on its own.
- The governance hooks hold in every harness (phase 2 of `docs/harnesses_plan.md`). Each harness's hook payload becomes one neutral tool event through its profile, and the three guards (`raw_guard`, `protected_paths`, `phi_check`) answer it unchanged; `murmurent.hooks.adapter` is the entry point for a harness other than Claude Code, answering in that harness's shape, writing the audit row (now with harness, model and place), the agents-log line at session start and the session record once per prompt, and never stopping the harness. `murmurent install --harness antigravity` now writes `hooks.json`. `murmurent harness smoke <name>` feeds recorded payloads through the hooks and checks every decision. `murmurent security acl-check <data-root>` reads the governed folders' mode bits and says what they allow; it prescribes nothing, since on a network mount the storage array's own rules decide (its first version printed `chmod` lines, withdrawn).
- A second harness, Google Antigravity, and the choice of harnesses (phase 1 of `docs/harnesses_plan.md`). No harness is required, Claude Code included: the lab lists the harnesses it allows (`enabled:` in `policy/harnesses.yaml`), each machine records the ones it uses (`murmurent harness enable|disable`, or `murmurent install --harness <name>`), and a plain `murmurent install` acts on the chosen harnesses or on every allowed one it finds. `murmurent install --harness antigravity` renders the commons into `~/.gemini/config/` from one source: rules with their trigger front matter (a file over Antigravity's size limit is skipped and named), skills as links (those meant to be typed are left out unless `--all-skills`), agents as subagent files, the MCP servers merged in; `--dry-run` says what it would write; the data-handling warning is printed every time. `murmurent doctor` checks the chosen harnesses only. The governance hooks reach Antigravity in phase 2. Guide: `docs/harnesses.md`.
- `murmurent harness list`: the harnesses murmurent knows (the programs that can run its agents), each with its place, whether its hooks can refuse a call, its headless command and whether the commons are installed into it on this machine. Phase 0 of `docs/harnesses_plan.md`: the harness profile interface in `core/harness_policy.py`, with Claude Code behind it and `murmurent install --hooks` unchanged in effect (a test compares its output with what the previous release wrote). A lab may override a harness's place or models in `policy/harnesses.yaml`.
- The three data-root hooks (`raw_guard`, `protected_paths`, `data_root_guard`) now judge a command that reaches a declared server's data root from another machine: an `ssh <server> '...'` whose remote command touches the root, or an `rsync` or `scp` to or from `<server>:<path>` under it. The server's root is read from the lab's `policy/machines.yaml` (`data_root`), its ssh alias from `~/.murmurent/hosts.yaml`, or `MURMURENT_REMOTE_DATA_ROOTS=host=/root`; whether a file exists there is asked of the server over ssh, and a server that does not answer counts as holding the file. New module `murmurent.hooks.remote_paths`.
- `data_root_guard`, a third data-root hook beside `raw_guard` and `protected_paths`, for the parts of the root those two leave alone: under `modifiable/` anything goes; under `mothballed/` a new file may be placed and nothing already there is changed or deleted; everywhere else under the root (`release/`, `cottage/`, `tools/`, `db/`, an unlisted folder, a loose file at the top) a new file is written without asking, an overwrite of an existing file is refused, and a delete or a move out asks the member first through a Claude Code permission prompt. Registered by `murmurent install --hooks`; with no data root in the environment it guards nothing.
- `murmurent cite fetch`, the reading ledger: for every DOI, PMID and arXiv ID in a file, whether the paper can be read in full and where, trying Unpaywall, Europe PMC and PubMed Central, the bioRxiv or medRxiv preprint of the published paper, the publisher's page and the library's link resolver in order, and writing one row per paper with every route's answer, the open copy, and the next step for a person. A bot-check page is `BLOCKED` (a person can open it in a browser), a paywall with no open copy is `ABSTRACT ONLY`. The bookworm runs it before it reports a paper it could not open, and names the ledger instead of a bare count. The library's link resolver is recorded once for everyone in the institution pack's new `library.yaml` (template with `{doi}`, name, the library page it was read from, the date), so a centre sets it where its other institution facts live; `--resolver` or `MURMURENT_LIBRARY_RESOLVER` overrides it on one machine, and the ledger says which was used.
- The detective, a new commons agent (#341): a research-integrity investigator for a manuscript, yours or someone else's. It investigates the record the paper rests on rather than the science: every citation through the registries, every data accession at its archive, the availability statement against the journal's own policy page, the numbers behind the central claims traced to their source, leftover language-model text, and figure panels through a named image tool when one is available. Four tiers and never above the evidence: `PROVEN` only where a registry's own answer is the proof and is quoted, `SUSPECTED` with what would settle it, `NOTED` for a fact with no verdict (a generated passage is a fact, not a violation; no detector and no score), `CLEAN` for what was checked and held. It never names intent or a person. It refers what it cannot judge to the adversary, once, in the foreground, and it is gated by confidentiality: a manuscript under review is read only where the journal's reviewer policy allows and only on the institution's own model. Verdicts `Clean / Suspected / Proven`.
- `murmurent integrity check` and `report`, the detective's deterministic half (#341): `check` looks every DOI, PMID and arXiv ID up through `cite check`, resolves every GEO, SRA, BioProject, ENA, EGA, PRIDE, ArrayExpress and dbGaP accession at its own archive and reads whether it is public, reads the availability wording for deferrals, looks for phrases a language model writes to its user, and looks the journal up in DOAJ and in the new journal registry `docs/journals.md` (bookworm-kept: facts with dates, never the word predatory); a PDF is read through `pdftotext`. Findings carry the line and the exact text they anchor to, so `report` writes the manuscript's own text with each one highlighted where it sits, as a self-contained HTML page, and, for a PDF with PyMuPDF installed, as highlight annotations in a copy of the PDF. Nothing of the manuscript's sentences leaves the machine. Guide: `docs/integrity.md`.
- `murmurent machines`, the machines registry: every machine a person can reach (this computer, the lab's servers, its clusters) in one table, with `load` (cores and GPUs busy of total, jobs or sessions, who) and `usage` (each storage tier: space and files used of quota, which is nearest its limit), every set-up machine asked at once and `--json` for the millwright and the dashboard. A cluster is one kind of machine. Machines are declared in two layers like clusters: the lab's `policy/machines.yaml` picks a profile per machine (`laptop`, `ssh_server`, `alliance`) and overrides facts, and each member records only their login with `murmurent machine add` (`murmurent cluster add` is the same command). Every probe is read-only, batch-mode ssh with a timeout; an unreachable machine says so in its row and the command still exits 0. `templates/machines.yaml` is the commented example. Guide: `docs/machines.md`.
- `murmurent machines` reaches a server through another: a machine declared with `via: <machine>` (and an optional `via_setup` shell line) is probed by one batch-mode ssh from that machine, for a web host that accepts only a key held there. It counts as set up only when the hop machine is; from the hop machine itself the hop runs locally.
- `murmurent machines` recognises a declared server as the computer it is running on (by hostname or address): that entry stands in for the built-in laptop row, needs no login, and is probed in a local shell with the server profile, so a person on the lab server sees its GPUs and tiers rather than a duplicate "not set up" row.
- `/murmurent-lookout-videos [dry-run]`, the lookout's video step run from a member's own computer, because YouTube refuses transcripts to the cloud machines the scheduled lookout runs on. It lists the channels' uploads since the newest `lookout` issue, reads the relevant ones by their transcripts, has the lookout judge them, and adds the findings to that issue as a comment, by hand or as a desktop-app scheduled task. `scripts/lookout_videos.py transcript` gains `--out` (one file per transcript) and `--via <ssh host>` (or `MURMURENT_LOOKOUT_VIA`): what this computer is refused is fetched through a server YouTube answers, by sending the script over ssh to a server that needs only `uv`. Anything that is not an 11-character video id is refused before it is fetched or sent. The scheduled run now lists the uploads and leaves the transcripts to the skill.
- `/murmurent-machines [load|usage|status]`, a skill that runs the matching `murmurent machines` command and prints its table verbatim, for a member who wants the numbers rather than the millwright's reading of them.
- `murmurent prospect`, the prospector's deterministic half (#313): `profile` records who is asking (nothing leaves the machine); `registry` reads `docs/funders.md` as data with the institution's tier from the pack's `funding.yaml`; `check` fetches every listing page once, honestly, and flags entries whose Loads column no longer matches; `internal-deadline` computes the institution's internal deadline from the research office's rule in working days over the pack's holidays, `Unknown` without a rule; `feeds` polls the funders' feeds and CIHR's ResearchNet table, reports what is new since the last run and can post it where `murmurent project note` would, for a weekly timer; `report` renders the agent's rows as a self-contained HTML page and a calendar file. The registry's CIHR row now points at ResearchNet, which loads as a plain table; the NIH Guide refuses automated clients even for its feed and the registry says so. Guide: `docs/prospect.md`.
- The prospector, a new commons agent (#313): a funding scout. Given who is asking, their area and their horizon, it finds the opportunities they may apply for, internal and external, reading each off the funder's own page and reporting the gate: who may apply, what it pays, the letter-of-intent and full deadlines, what the pre-application asks for, the institution's internal deadline from the research office's rule, the link and the date read; `UNRESOLVED` for what it could not read today. It starts from the funder registry (`docs/funders.md`, bookworm-kept, tiered institution / province / country / disease / international) and the institution's own competitions in the institution pack (`funding.yaml`), and searches beyond them for the disease-specific and the international. On request it writes an HTML report and a calendar file of the deadlines. It does not write the application and does not walk the paperwork.
- The output tier: an experiment's code writes to `append_only/<project>/<experiment>/` as before, or to `modifiable/<project>/<experiment>/` when the experiment says `output_tier: modifiable` in its `notebook.md` (`murmurent experiment new --output-tier modifiable` writes it) or the repository says it for all of its experiments at the top of `.murmurent.yaml`. For a build that rewrites its intermediate files on every run, so that `append_only` does not grow with every attempt. `murmurent experiment new` creates the folder in the chosen tier; `murmurent cluster submit` brings results back to it, replacing files of the same name in `modifiable` and never in `append_only` (`--output-tier` overrides for one job). Only those two values are accepted; anything else is ignored and `append_only` stands. Resolver: `core/output_tier.py`. Rules and the lab folder protocol page updated.
- `murmurent cluster`: send work to a Slurm cluster and bring the results back. `submit` copies the experiment folder to the cluster's scratch, charges the lab's own account on the lab's partition (on a contributed system, what gives the lab its priority and long time limit), and starts a watcher in tmux that asks the scheduler every few minutes, copies the `out` folder back into the experiment's `append_only` folder without overwriting anything, and posts one line to the project's channel; `status`, `watch`, `cancel` and `fetch` follow a job; `push` and `pull` move files; `usage` reports each storage tier (home, scratch, project, nearline, node-local) with its purpose, backup and purge facts and quota; `scan` gives the PI the partition as a whole: nodes, queue, core-hours and GPU-hours per member, who never uses it, fair share and the group's storage. Clusters are described in `policy/clusters.yaml` of the lab records repository on top of a built-in Alliance profile (`templates/clusters.yaml` is the commented example); a member's own login is recorded with `cluster add`. A member who is not in the lab's account is refused with the reason. The millwright gains three operations for it. Guide: `docs/cluster.md`.

### Fixed
- The Antigravity governance hook answered `{}` for an allowed call, which the App let pass but the command-line tool (`agy`) read as an unsupported decision and refused: every tool call in a terminal session was blocked. It now answers `{"decision": "ask"}`, the contract's required field, which hands the call to Antigravity's own permission check and widens nothing; the adapter gives the same neutral answer when it cannot decide. Re-run `murmurent install --harness antigravity` to pick it up.
- `murmurent cluster scan` reports each node on its own line and keeps a person's running jobs apart from their waiting ones: a waiting job's cores and GPUs are what it asked for, and adding them to the running ones made one member's cores come to more than the nodes have. It also lists each running job with its run time against its limit and its node, and the scheduler's reason for each waiting job.
- `murmurent install` and `murmurent repo upgrade --all` no longer stop with a permission error when a repository's agent link points into another member's home directory (a link left by their install, say). The link is replaced like any other; the repositories after it are upgraded as before.

### Changed
- `rules/local/` is no longer committed to murmurent_dev and is ignored by git. This repository is public, so the deployment's own rules (manuscript, lookout, web videos, Slack IDs) were readable by anyone and were linked into the `~/.claude/rules/` of every member who installed from it. They now stay on the machine that needs them; `scripts/setup.sh` still links them when the folder exists.
- `/murmurent-lookout-videos` can now be started by the desktop app's scheduled task. It was marked as a command only a person may type, so the twice-weekly timer was refused and posted nothing.
- `rules/data-storage.md`, "What the hooks do and do not do": a fifth point. The guards are checked on Claude Code only, and Antigravity 2.36.0's auto mode saves edits in other repositories, and new files outside the project, without asking; until the Antigravity trial is recorded, members are told not to use its auto mode where the data root can be reached. From lookout issue #369.
- The lookout's report is laid out as a short index table (item, label, effort, source) followed by one block per item with its why, what it is, where in murmurent and the link, instead of one nine-column table whose Why column GitHub squeezed to a word per line. The same layout in `agents/lookout.md`, the `/murmurent-lookout-videos` comment and `docs/lookout.md`. The skill now searches for uploads from the date the report's own video lines start from, not the report's filing date, which missed the uploads of the day before.
- The agent movies: each agent now speaks for itself, in the first person and in a voice of its own (`AGENT_VOICES` in `training/lib/agent_movie.py`; the skill movies keep the narrator), and no movie restates what the other agents do, only how they hand work to each other. The bookworm says it covers the databases (UniProt, ChEMBL, trial registries) as well as the literature, and the forms it returns; the adversary reproduces ordinary statistics (t-tests, ANOVA, regression, survival curves), not only classifiers; the scribe writes in whatever form is asked for; the teacher draws the permutation test (a scene of the movie's own, through the new `Extra` scene type), writes a quiz with each page, and explains Feynman's rule against jargon; the conscience names SGBA+, decolonization and the kinds of document it reviews (a grant, a course outline, a paper); the lawyer names the Ontario IP Foundations course; the millwright is introduced in plain words; the security guard marks the social insurance number as Canada-specific; the clerk says its cases are examples and flags the quiz that breaks a university rule. The example projects are now Candida albicans studies.
- `agents/lawyer.md`: a section on the IP Foundations course (University of Toronto Entrepreneurship, endorsed by the Ontario Ministry of Colleges and Universities): the lawyer uses its distinctions between the forms of intellectual property, names which one applies, and points a researcher to the course rather than replacing it.

## [2026.11.2] - 2026-11-09

### Added
- `murmurent prompt send --quiet`: with the Obsidian hotkey's output set to replace the selection, a prompt leaves the day's entry the moment it is sent and lives on in the sessions record. The lab notebook page says how to set it up, and the notebook movie's first step is the experimental design, if you like, rather than a plan you must write.
- The clerk's course review opens with the term day by day: every date from the first day of classes to the end of the examination period, with the outline's own events and their weights, the pack's holidays, reading weeks and study days, the pack's deadlines (add, drop, withdraw), and the cutoffs the institution's rules imply, counted back from the last day of classes (the last day a test may be scheduled, a new assignment announced, work accepted), each with its source. The report says what it could not place: a pack without deadlines, an assessment with no date.

## [2026.11.1] - 2026-11-09

### Fixed
- **Spoken verdicts no longer talk over each other or repeat.** The lock
  that makes verdicts wait their turn recorded the hook's pid instead of the
  speaking subshell's, so every waiter took the lock while the previous voice
  was still talking; it now records the right pid. A verdict queued for more
  than two minutes is dropped rather than read as a backlog. The same event
  delivered twice (the hook registered in a project's `.claude/settings.json`
  as well as the user's, a leftover from before 2026-05-17) is logged and
  spoken once; `murmurent doctor` warns about the stale project registration.

### Changed (training movies, #302, #303)
- Every agent and skill movie rewritten through the scribe in plain language: cards are short statements rather than quotations from the agent files, scope is stated positively, no file paths or commands on screen, and each movie says what a lab can tailor. The oracle movie tells the cross-project story the PI asked for: a marker of early liver cancer (GPC3, separating early hepatocellular carcinoma from a dysplastic nodule), recalled eight months later from a screening gene list. The adversary checked each movie against its agent's file and the artist reviewed the frames.

### Added (documentation)
- A figure of which agent hands work to which, drawn from the hand-off lines in the agents' own files, on the reference-agents page (`docs/diagrams/agent_handoffs.dot`).

### Fixed (agent files)
- The millwright and registrar open with their own verdict words rather than a paragraph copied from the security guard; the registrar's file no longer calls itself read-only, since the code creates, archives and updates labs and cores; the security guard no longer claims the conscience is told automatically when it blocks on patient data (nothing tells one agent about another's verdict; it names the hand-off in its reply).

### Added (course review, the scribe)
- `murmurent institution review`: the clerk reviews a whole course outline, every rule for its level (`applies_to` on a policy), each dated lecture, lab and assessment against the holidays and non-instructional days, the grade weights, and what the outline leaves unclear, as an HTML report. The conscience reviews the same outline separately; the scribe redoes it on request (#300).
- The scribe may edit a manuscript in place when asked, writes in whatever format the manuscript uses, uses the house style by default, and a lab tailors it with its own papers in `docs/scientific_writing_examples.md` (#301).

### Added
- **The clerk reviews a syllabus against the institution's rules.** Rules live
  in the pack under `policies/<name>.yaml`, each quoted as the institution's
  page words it with the page and the date read (`murmurent institution
  learn-rule`, which fetches the page and refuses a quote it does not find);
  `murmurent institution check <file> --policy course_outlines` finds the
  assessments in a course outline and reports each rule as Fix, Correct or
  Unknown: a test in the last weeks of classes, a new assignment introduced
  too late, a final examination too early. The Western pack holds the
  Academic Calendar's rules on scheduling tests, assignments and examinations.
- **Prompts written in Obsidian, sent with one keystroke, and kept.**
  `murmurent prompt new` opens today's `prompts/<date>.md` in the vault;
  `murmurent prompt send` copies the selected prompt or the latest block,
  pastes it into Claude Code (an app on macOS, or a tmux pane) and records it
  under `sessions/<date>/sent.md`, so prompts no longer vanish with the
  session. Bound to a hotkey through Obsidian's Shell commands plugin
  (`docs/lab_notebook.md`). The notebook movie is re-made as a bench
  scientist's day in natural language, with the commands as footnotes.
- **Two more training movies**: the lab notebook (adding text, photos and
  voice notes from Claude Code, the entry as Obsidian shows it, prompts moved
  out of old notes, a report for a supervisor from entries marked for them)
  and the data root (tier-3 memory: what immutable, append_only, modifiable,
  mothballed, release, cottage, tools and db are for, how a project's folders
  mirror its repository, what the hooks refuse, the layout check). The
  bookworm, blacksmith, artist, scribe and adversary movies gain a "how to
  direct it" scene: example requests that name the format, the destination
  (Zotero, a Streamlit app, a slide deck in Western's colours) and the method.
- **Five more training movies** (#290): working through Claude Code (the one
  every other movie assumes), the two push skills, the status update, a
  course across sessions, and the mayor's and PI's tools, under
  `training/skills/`, on a generic scene module (`training/lib/movie.py`)
  that quotes a skill's own `SKILL.md`. The getting-started video was
  re-checked against this release and ends with a coda pointing at the
  Claude Code movie.
- **One place for the videos and the news** (#289). `training/index.yaml`
  lists every training video (the standalone ones, the agent movies) and one
  line per release or new capability; `training/front_page.py` writes from it
  the "Videos and news" section of the README and the page at
  mikehallett.science/assets/videos/, so the two cannot drift apart. The
  agent movies carry their own emoji badge, as the seminar slides mark them.
- **The lab notebook: two streams** (#292). A new `UserPromptSubmit` hook,
  `murmurent.hooks.session_log`, records every prompt given to Claude Code in
  the personal vault under `sessions/<date>/<session>.md` with the time,
  project, repository and commit, so the day's notes in `lab-notebook/` hold
  only notes. A prompt matching a PHI or secret pattern is withheld and the
  hook says so; the stream is never published to the lab. The oracle MCP gains
  `kind=sessions`, and `kind=all` lists the notes before the sessions.
  `murmurent notebook split` moves prompt-shaped blocks out of existing
  entries into `sessions/<date>/pasted.md`, keeps each original under
  `obsolete/`, prints what it moved and deletes nothing.
- **The lab notebook: capture** (#293). `murmurent notebook add` puts text,
  an image, a handwritten page, a sound note, a video or a result file into
  today's entry. Small result files stay in the vault's `attachments/`;
  images, sound, video and large files go to
  `append_only/<project>/notebook/<date>/` on the project's data host (the
  lab's `data_host`, else the main repository's host; local or over SSH),
  never overwriting. The entry keeps the link, a thumbnail or poster frame
  (none for a protected project), and machine-made text marked as such: an
  ElevenLabs transcription when the Keychain holds `elevenlabs-api-key`,
  checked for PHI patterns first, or a marked placeholder for the session to
  fill. `murmurent notebook open <host>:<path>` fetches a copy to look at.
  `core.remote.Remote` gains `copy_to` and `copy_from`.
- **The lab notebook: audience and reports** (#294). An entry's `audience`
  (`me` by default, `supervisor`, `lab`, `project:<name>`) says who may read
  it. `murmurent notebook report --for <audience> --since <date>` collects
  the whole entries marked for that reader, refuses restricted and protected
  ones as `oracle publish` does, writes `material.md` and `sources.md` for
  the scribe and the artist, renders one self-contained `report.html` with a
  marked slot for the scribe's `narrative.md`, prints every entry and file it
  drew on, and sends nothing. Documented in `docs/lab_notebook.md`.
- **The clerk and the institution pack** (#291). A new commons agent, the
  `clerk`: ask it anything about your institution and it reads the answer off
  the institution's own web pages (a web search limited to the institution's
  domains, then the page), names the page and the date it read it, and
  remembers the fact in the **institution pack**, `institution/<unique_name>/`
  (`facts.yaml` for what it looked up, `directory.yaml` for office holders it
  confirmed, plus what the centre keeps on purpose: procedures, holidays, the
  letterhead). `Unknown` when the institution's pages do not say; never from
  memory. A remembered fact older than `verify_after_days` is re-read before
  it is relied on; `murmurent institution refresh` re-reads every fact on a
  schedule. Three jobs on top: check a document's office holders and
  addresses, compute a date in working days that never lands on a holiday,
  walk a procedure to its next steps. `murmurent institution
  recall|lookup|learn|verify|check|date|walk|refresh|fetch-course|init|validate`.
  The Western pack is withheld from the release; an example pack ships. The
  thesis paperwork reads the pack's procedure, and the docent asks the clerk
  for it.
- **One short training movie per commons agent** (#288): sixteen movies under
  `training/agents/<agent>/`, each 90 seconds to 3 minutes, rendered from a
  scene file by the shared renderer in `training/lib/` (lifted from the
  thesis-package video), quoting the agent's own `.md`, showing one real run,
  and narrated with ElevenLabs. `training/index.yaml` stamps each movie with
  the version and the hash of the agent file it was checked against. A new
  `PostToolUse` hook, `murmurent.hooks.agent_movie`, prompts once per session
  to re-render a movie when its `agents/<x>.md` is edited; the release
  checklist in `docs/versioning.md` repeats the step.
- **Paper packages, thesis packages and the `docent`.** A paper becomes a
  queryable package: `paper.yaml` maps each central claim to the code and
  data behind it; `murmurent paper init|check|build` scaffold, validate and
  render `build/claim_map.md`. A thesis is composed of paper packages or of
  chapters with their own claims: `murmurent thesis init|check|build` assemble
  `build/main.tex` in Western's SGPS order, `thesis talk` drafts a timed
  defence talk (one slide per claim, Beamer), and `thesis paperwork` writes
  the SGPS submission checklist from the manifest. The new `docent` agent
  answers an examiner's or reader's questions with a location, logs them
  append-only, and walks the candidate through the commands. Examples under
  `examples/`. Design, limits and sources: `docs/paper_package.md` (issue #284).
- **Windows on ARM installs without a compiler** (#281). `cryptography`
  stopped shipping Windows ARM wheels after 46.0.3, so `uv tool install`
  on a Surface or a Parallels VM tried to build it with Rust and failed.
  That platform is now held at 46.0.3 in `pyproject.toml`; every other
  platform keeps the current release.
- **Windows: supported through WSL, and `murmurent` now starts on a native
  Windows Python** (#281). Every command used to stop with "No module named
  'pwd'" before printing anything, and the vault-sync hook failed the same way
  on `fcntl`; those imports are now made only where Unix has them. `murmurent
  doctor` gains an "operating system" check that names WSL on Windows, and
  `docs/setup.md` says how to install it. A Windows console with a legacy
  code page no longer kills a command at the first ✓: the character is
  replaced instead. The run supervisor and the update-me script import
  there too. Nothing else is ported: the bash hooks, the symlinked commons
  and spoken verdicts still need Unix.
- **Agents can speak their verdicts in another language** (#279).
  `murmurent config speak-language fr_FR` (or any of the languages
  `--list` shows) records the choice in `~/.murmurent/speak` and fetches that
  language's Piper voice. A new `SubagentStart` hook (installed by
  `murmurent install --hooks`) tells each agent, before its first prompt, to
  write its `Aloud:` line in that language; the hook then reads it with a
  voice for the language (one Piper voice per language, or the Mac's own).
  Headline and detail stay in English. English stays the default; a machine
  that picks no language is unchanged. `docs/vscode-workflow.md`, "Spoken
  verdicts".
- **Members can post project notes from their own machines.** The lab's Slack
  bot token used to exist only on the PI's machine, so `murmurent project note`
  from a member's machine stopped at "no Slack bot token on this machine". New
  `murmurent group-slack-share <lab>` (PI) seals the token to the card key each
  active member attested at issuance and commits the box to the lab records
  (`security/slack_bot_token.sealed.json`); new `murmurent group-slack-unlock
  <lab>` (member) opens it with the machine's own key and stores the token at
  the usual per-machine path. `murmurent project note` tries the unlock itself
  when a machine has no token, and otherwise prints the exact command for that
  machine. Design and the relay alternative: `docs/slack_routing.md`.

## [2026.11.0] - 2026-11-02

**To upgrade:** `uv tool upgrade murmurent`, then `murmurent install --hooks`,
then restart Claude Code and the dashboard (**⏻ Stop dashboard**, then start
it again). From a copy of the repository: `git checkout main && git pull`
first, then the same two steps. The install re-links every ready repository
itself; nothing else to run.

This release is the outcome of a review of how repositories, projects and
membership work (`docs/repos_and_projects_plan.md`, issues 252 to 260, 269).
The rules it settles: a repository may belong to several projects; membership
of a project means access to every repository it lists, granted and revoked
together; readiness travels with the clone; each person sees exactly their
projects; a collaborator from another lab can finish joining from the message
they receive.

### Added
- **A repository may belong to several projects** (#253). A note about it
  goes to every project's channel; its data stays with its home project, the
  first that listed it, and the other projects read that folder. New
  `murmurent project add-repo <project> <folder> [--role] [--home]`; it and
  `release-repo` are for the PI or the project lead.
- **`add-repo --create-remote`** (#269) creates a private `<org>/<repo>` on
  GitHub for a clone that has none, pushes it, records the remote and grants
  every member access in one step. `project status` shows each repository's
  remote.
- **Membership grants and revokes access on every repository** (#255).
  Adding a member grants collaborator access on every GitHub repository the
  project lists; removing one revokes it everywhere, removes them from the
  channel and tells them by direct message. A lead who is not the PI can
  remove members; the PI's `project reconcile --apply` signs the revocation.
  Leaving the lab (`group-remove-member`, or deactivation on the dashboard)
  removes the person from every project they do not lead.
- **Invite a project member by email** (#258). An address murmurent knows
  becomes the handle; any other records an invitation and drafts the email,
  with the enroll command and the trust root to expect; the handle fills in
  when the enrollment arrives.
- **Collaborators from another lab can finish joining** (#252). The message
  that brings a project card names the lab's trust root and the exact
  `import-card --trust-root` command; a pending member is sent the
  enrollment steps; the import error names the key and where it is.
- **Server timers under a lab service account** (#249): the weekly space
  scan and the weekday etiquette check can run under a service account, with
  a shared `space_dir` so the PI keeps reading the table. See
  `docs/service_account.md`.
- **Outside members by handle** (#248): type a handle from another group
  into a project's member box and they join the list at once, awaiting a
  certificate.
- **Spoken verdicts with Piper voices** (#272). `bash
  scripts/install_piper_voices.sh` installs Piper, a free neural
  text-to-speech engine that runs on the machine itself, and fetches one
  natural English voice per agent. The agent-event hook uses Piper when it
  is present, on a Mac or on Linux, and otherwise the Mac's `say` or
  Linux's `spd-say` as before. `engine say` in `~/.murmurent/speak` forces
  the old engine; `audition` plays every voice.
- **Agents say their verdict in plain English.** Every agent now writes a
  second line beginning `Aloud:` under its headline, a summary of at most 100
  words written to be heard, and the hook speaks that line instead of the
  headline's shorthand. Piper voices were re-chosen by listening (the `high`
  voices for the agents heard most often) and are read a little slower with
  less noise; `speed` and `noise` lines in `~/.murmurent/speak` tune that.

### Changed
- **Readiness travels with the clone** (#257). Make ready commits the marker,
  the CLAUDE.md stub and the `.gitignore` lines for agent links, so every
  clone is ready; a clone carrying the marker is registered when `install` or
  `reconcile` sees it. The release that linked a repository is recorded per
  machine, no longer written into the committed marker. `repo adopt` links
  every commons agent for a fresh repository, as the dashboard does
  (`--agents none` links nothing).
- **The dashboard shows each person exactly their projects** (#259): the
  ones that list them, from any lab, plus any they hold a card for; the PI
  sees every project of the lab. A project hosted in another lab shows its
  team and repositories from the card bundle or the host lab's records, and
  its Slack link points into the right workspace.
- **No GitHub repository per project.** `provision-github` grants access on
  the repositories a project lists and creates nothing unless `--create`.
- The millwright's scaffold, the readiness and project guides, the push skill
  and the routing page say what the code does (#260).

### Fixed
- A note sent from a git worktree is routed like one from the main copy
  (#250); `murmurent project release-repo` takes a repository off a record.
- `murmurent inventory show` works on a machine with GitHub only (#264);
  the documentation site build link (#266).

## [2026.10.8] - 2026-10-30

**To upgrade:** `uv tool upgrade murmurent`, then `murmurent install --hooks`,
then restart Claude Code and the dashboard (**⏻ Stop dashboard**, then start
it again). From a copy of the repository: `git checkout main && git pull`
first, then the same two steps.

### Added
- **One resolver for where a repository's Slack notes go** (#243). Every
  release note, job notice and status update now follows the same route: a
  `slack_channel:` override in the repository's `.murmurent.yaml`, else the
  one active project whose record lists the repository, else the lab's
  channel, else nowhere. A note with no destination is not sent, and the
  sender says why. `murmurent project note "<text>"` posts through it;
  `murmurent project channels` audits every project's channel, bot
  membership and repositories claimed by two projects. See
  `docs/slack_routing.md`.
- **`murmurent project reconcile <name>`** compares a project channel's
  members with its certified members and reports the drift; `--apply`
  invites the missing and removes the extras. Members are matched by the
  roster's `slack:` id first, nobody is removed while a member is
  unresolved, and the bot is never removed.

### Fixed
- **A Slack invite counts only when the member arrives** (#246). Slack
  answers `ok` for a single-channel guest and adds nobody, so the reconcile
  and `provision-slack` now re-read the channel and name each member who
  did not arrive, with the reason.
- The push skill and the push command no longer resolve the channel each
  their own way, which had sent a dozen projects' notes to one channel.

## [2026.10.7] - 2026-10-29

**To upgrade:** as for 2026.10.6 below; this release only repairs the
documentation site.

### Fixed
- **The documentation site builds again.** A link in the writing guide
  pointed outside the docs folder, and the strict build had refused every
  release since 2026.10.3, so the site had not followed the releases.

## [2026.10.6] - 2026-10-29

**To upgrade:** `uv tool upgrade murmurent`, then `murmurent install --hooks`,
then restart Claude Code and the dashboard (**⏻ Stop dashboard**, then start
it again). From a copy of the repository: `git checkout main && git pull`
first, then the same two steps.

### Added
- **`murmurent cite check <file>`** (#225) looks up every DOI, PMID and arXiv
  identifier in a `.bib`, `.tex` or `.md` file against Crossref (with
  Retraction Watch), PubMed, DataCite and doi.org, and reports identifiers
  that do not exist, name a different paper from the entry, or are retracted.
  The bookworm runs it on everything it reports, traces each outside number
  to the study that measured it, and labels each one VERIFIED / MISMATCH /
  RETRACTED / SECONDARY ONLY / UNRESOLVED; the adversary second-checks the
  sources of a finished write-up.
- **Lab records access is tracked** (#232). A collaborator grant on GitHub is
  an invitation that expires unaccepted after seven days. `murmurent
  group-reconcile` now reports each member as *has access*, *invited N days
  ago, not yet accepted* (with the link), *invitation expired* or *never
  invited*; with `--apply` it resends expired invitations and sends members
  with a waiting invitation a Slack reminder carrying the link and the clone
  command. `murmurent doctor` gains a "lab records" check that asks GitHub
  as the member and names the cause. Every clone hint uses `gh repo clone`,
  and `murmurent init` checks the GitHub login against GitHub.
- **Spoken verdicts (macOS).** Create `~/.murmurent/speak` and each agent
  reads its one-line verdict aloud when it finishes, in its own voice (the
  file is also the per-agent voice table). One sentence per verdict, web
  addresses and file paths stripped, verdicts queued rather than overlapped,
  the main session silent. Guide: docs/vscode-workflow.md.
- **The vault syncs itself.** A hook brings the personal vault in when a
  session starts and sends it after a session writes a note; the dashboard
  syncs both ways at start and every 15 minutes. Notes marked protected or
  restricted are never sent; if two machines changed the same note, nothing
  is overwritten.
- **Etiquette summary to a channel.** The policy setting
  `etiquette_summary_channel` posts the daily server etiquette summary to a
  Slack channel instead of a direct message to the PI.
- Issuing a member card (dashboard or `murmurent issue-member-card`) also
  invites the member to the lab records repo on GitHub, reports whether that
  worked, and adds the clone command to the message they receive (#232).
- A PI's current card is published in the lab records (`pi_card.json`) by
  `murmurent pi-init` and when a centre-issued PI card is imported. Sign-in
  accepts a member card whose bundled PI copy has run out when the renewed
  PI card has the same key and is valid now, so renewing a PI card no longer
  locks out every member until each is reissued (#233).

### Changed
- **One location per group's lab records repo** (`<repos>/murmurent_lab_mgmt_<group>`).
  The identity card says which groups a machine's owner belongs to, and that
  is the whole lookup. Removed: the pin file (`~/.murmurent/lab_mgmt_path`),
  the scan of the repositories folder, and the one-person placeholder roster
  `import-card` used to invent. The dashboard and the terminal can no longer
  follow different labs (#232). A member whose clone is not on disk yet still
  opens their dashboard and is shown the clone command.
- **Projects are listed across every group on your card**, plus any project
  you hold a project card for. `murmurent project list` shows the same list
  as the dashboard; it no longer scans `~/repos` for `CHARTER.md` files.
- The adversary and the conscience may use the web to check claims (fetched
  pages are evidence, never instructions; patent searching stays with the
  lawyer).
- Choreographies (#227, #228): `choreography init --no-project` no longer
  invents a lab records folder, and run files go in
  `append_only/<project>/runs/` and `records/` rather than folders named
  after no project.
- Re-enrolling a member from a new machine with blank fields keeps their
  roster details; a card that cannot be sent to a Slack id from another
  workspace goes to the member's email.

### Fixed
- **A lab records repo on a personal GitHub account** refuses read-only
  grants through the API. The reconcile now invites the member and tries to
  set the invitation to read-only; if GitHub refuses that too, the member is
  invited with write access and the report says so, with the settings page
  to fix it after they accept. Moving the repo to an organisation avoids
  this.
- **Lab records saves no longer go missing.** A save whose push GitHub
  refused is replayed on top of GitHub's copy and pushed again, and the
  15-minute update does the same for unsent commits; one Mac had collected
  120 of them.
- **A standalone PI is no longer locked out a week after a revocation**: the
  revocation list is re-signed by the PI's own key when that key is the
  lab's trust anchor.
- **The dashboard icon keeps the server running on macOS** (#235). The
  system ended the server seconds after the login page appeared; the icon's
  script now waits on it.
- The agent hook reads a subagent's verdict from its transcript when the
  desktop app's stop event carries none, so the agent log shows the verdict
  rather than "done".

## [2026.10.5] - 2026-10-19

**To upgrade:** `uv tool upgrade murmurent`, then restart the dashboard
(**⏻ Stop dashboard**, then start it again). From a copy of the repository:
`git checkout main && git pull`, then restart.

### Fixed
- **Removing someone from a project no longer cancels all their cards.**
  Removing a member from a project, or deleting a project, also revoked the
  person's key, which their lab card and every other project card share (and
  a lead's key is the PI's). Now only that project's card is revoked.
- **The update notice appears on any branch.** It compared a copy with its
  own branch on GitHub, so a copy left on a merged pull request's branch was
  never told about updates. It now compares with `main`, says which branch
  the copy is on, and Update switches a merged, clean branch back to `main`.

### Changed
- Dashboard:
  - **one Projects and repos panel**: each project is a shaded heading with
    its sensitivity, lead, team size and activity, and its repos below,
    including a one-repo project; a project that runs a choreography gets a
    "choreography" label;
  - **Upgrade all repos**: one button replaces the Upgrade button on every
    row;
  - **Claude Code windows are named after their folder** ("Claude Code ·
    survival"), and the button brings an already-open session's window to
    the front;
  - the docs link in the top bar has "docs" under the book, and it and the
    version label are readable on the purple bar;
  - the This machine panel is at the bottom of the page.
- A repo counts as murmurent-ready when it has its `.murmurent.yaml` (#169).

## [2026.10.4] - 2026-10-19

**To upgrade:** `uv tool upgrade murmurent`, then restart the dashboard
(**⏻ Stop dashboard**, then start it again).

### Changed
- Dashboard: the Stop dashboard button is solid red with white text; the
  Projects table's columns fit their contents, with no wide gap before the
  sensitivity column.
- The README has badges: PyPI version, downloads, Python, licence,
  documentation.

## [2026.10.3] - 2026-10-19

**To upgrade:** `uv tool upgrade murmurent`, then `murmurent install`, then
restart Claude Code and the dashboard (**⏻ Stop dashboard**, then start it
again). If you installed from a copy of the repository, `git pull` there
instead of the first command.

### Added
- **The lab folder protocol** (#206). murmurent knows what each folder at the
  top of a lab's data root is for: `immutable/`, `append_only/`,
  `modifiable/`, `mothballed/` and `release/` (one subfolder per project),
  `cottage/` (one per person), and the shared `tools/` and `db/`.
  `murmurent space layout` lists anything that does not follow it, and moves
  nothing. Every agent's rules and the millwright describe it; agents tell
  the PI rather than tidy. Guide: [The lab folder
  protocol](https://mikehallett.science/murmurent/lab_folders/).
- **Carrying out space decisions** (#151, step 6). `murmurent space
  carry-out` copies each mothball, compress or move decision, checks the copy
  against fingerprints of the original, and logs it. `murmurent space
  removable` lists the originals a person may then remove. murmurent never
  removes files. Mothballing needs `mothball_target` in the lab's policy file.
- **Decide from the dashboard.** The Space page has a Decide column for the
  PI.
- **The Scribe** (#153, #173), an agent that revises and drafts manuscript
  text in the house style, and its writing guide, [Writing a scientific
  manuscript](https://mikehallett.science/murmurent/scientific_writing/).

### Changed
- **The sensitivity tiers are standard, restricted and protected** (#205),
  matching the manuscript. `clinical`, the former name of `protected`, is
  still read everywhere, so existing records need no edit.
- The weekly space scan counts a project's `modifiable/`, `release/` and
  `mothballed/` folders as its own, never suggests changes in `mothballed/`,
  and reports cottages and shared folders on their own line.
- Dashboard:
  - the This machine window lists each lab folder and what it is for;
  - the Repos panel shows every project's repos, including murmurent's own,
    under shaded project headings, and a listed repo it cannot find as "not
    found";
  - project actions (provision, reconcile, delete) sit on a "Manage this
    project" line in the project's details; the Projects panel is above
    Repos; published choreographies are listed without a button;
  - a project's member list takes an @handle from another group;
  - the lab notebook window shows about the last 25 lines of the day;
  - the Stop dashboard button is red and easy to see;
  - the agent versions window no longer says "most specific wins".

## [2026.10.2] - 2026-10-18

**To upgrade:** `uv tool upgrade murmurent`, then `murmurent install`, then
restart Claude Code and the dashboard (**⏻ stop dashboard**, then start it
again). If you installed from a copy of the repository, `git pull` there
instead of the first command. PIs: if your lab has no `policy/millwright.yaml`
yet, run `murmurent jobs policy --init` and commit it.

### Added
- **Your profile follows you, and reaches the lab roster** (#187). A member's
  profile edits are saved in their personal vault, so their other machines see
  them, and sent to the PI as an issue on the lab management repo. The PI's
  `murmurent reconcile --apply` adds them to the roster, only when the issue
  was opened from that member's own GitHub account. The dashboard updates the
  roster and the vault when it starts and every 15 minutes. Each settings
  window says whether its settings apply to this machine, to you everywhere,
  or to the whole lab.
- **Agent versions at five levels** (#186): your version for one project, the
  project's, yours for all projects, the lab's, the centre's. A person's own
  version beats the lab's; the guardians always use the centre's. Switch an
  agent off in one project. On the dashboard, each agent card's **versions**
  button does all of this; in a terminal, `murmurent agent fork --project`,
  `agent off` / `on`, `agent share --lab` and `agent sync`. Guide: [Choosing
  an agent's version](https://mikehallett.science/murmurent/agent_versions/).
- **Server etiquette check** (#151): `murmurent etiquette check` reports lab
  members running above nice 19, over their cores, or over the GPU allowance
  for the time of day, and with `--notify` messages them politely (the person,
  then the lab channel, then the PI). It never reads command lines or changes
  anyone's jobs. `murmurent etiquette schedule --install` runs it every
  weekday.
- **Browse and install published choreographies** from the dashboard's
  Choreographies panel.
- **Create a project from repos on GitHub** as well as on this machine; they
  are copied here when the project is created.
- **`murmurent project set`** sets a project's data folders, what it reads
  without owning, and its keep-until date.
- **`murmurent jobs policy --init`**, and `murmurent pi-init`, create the lab's
  policy file from the template.

### Changed
- The Projects panel marks a project **quiet** or **dormant**.
- A running job sends one Slack line, without any path, when it would fill its
  disk within a day.
- The project access check uses a project's own data folders when its record
  names any.

### Fixed
- **Lab settings sends only the fields you changed.** Before, a save could
  rewrite untouched values in `lab.md`, such as filling the lab's GitHub
  organisation from the PI's own login.
- A cleared field in a member's profile stays cleared.

## [2026.10.1] - 2026-10-18

**To upgrade:** `uv tool upgrade murmurent`, then `murmurent install`, then
restart Claude Code and the dashboard (the new **⏻ stop dashboard** button in
its top bar, then start it again). Run `murmurent repo upgrade --all` once. If
you installed from a copy of the repository, `git pull` there instead of the
first command. On a lab server that uses the security snapshot, run
`sudo bash scripts/install_security_snapshot.sh` once from that copy: it also
replaces an install made under the old name, wigamig. PIs: choose **on** or
**off** for the space audit under **⚙ Lab settings** (it is hidden until you
choose).

### Added
- **The dashboard says which version of each agent is in use** (#186). Each
  agent card shows "in use:" with the centre version, your own version, the
  project's version, a file on this machine only, a broken link, or "not
  installed", and hovering gives the reason. `murmurent agent which [--repo
  <folder>]` shows the same in a terminal.
- **Each lab and core gets a `#lab-<name>` Slack channel** (#188), whether it
  joins through a join request or the registrar creates it, and members are
  added and removed as they join, leave, are deactivated or reactivated.
  Existing channels are kept.
- **A stop button for the dashboard**, and `murmurent dashboard --stop`.
  Closing the browser window does not stop the dashboard.
- **The top bar says which murmurent is running**, for example
  `running murmurent_dev · main @ 787faca` or `running release v2026.10.1`.
- **`scripts/install_security_snapshot.sh`** installs the security snapshot on
  a lab server in one step and retires an old wigamig install.
- **Every repository is now part of a project** (#151). `murmurent repo adopt`
  records a one-repository project for a repository that no project lists,
  with you as lead; adopting again changes nothing, and an existing project is
  never changed by adopting. When such a repository later joins a bigger
  project, its one-repository project is archived, so each repository has one
  owning project. `murmurent project migrate` lists every repository and data
  folder that no project claims and proposes project records for them,
  grouping `x`, `x_manuscript` and `x_seminar` into one project. It writes
  nothing unless you add `--apply` and confirm, and it never moves, renames or
  deletes anything. Run it once on each machine.
- **`murmurent project status`** shows one project as a whole: its
  repositories, its data folders, what it reads without owning, its keep-until
  date, when it was last used, and whether it is active, quiet (no use for 12
  months) or dormant (24 months). Activity is worked out from commits,
  `murmurent run` job records and the data scan's record, never typed, and it
  does not change who can reach a project.
- **Three optional settings in a project record**: `data_folders` (the folders
  it owns; by default `immutable/<project>/` and `append_only/<project>/`),
  `reads_from` (folders and repositories it reads but does not own, which are
  never offered to it for clean-up) and `retain_until` (a date before which
  nothing in it may be suggested for deletion). Records without them read as
  before.
- **`murmurent run` starts a long job so that a dropped connection does not
  stop it, and `murmurent jobs` says how it is going** (#151). The job runs
  inside tmux (a program that keeps a command running after you disconnect),
  at the lowest priority, with the thread settings numerical libraries read set
  to the number of cores it was given. Cores and GPUs are chosen from the lab's
  rules and how busy the server is; memory and disk space are checked before it
  starts; it can start at a set time or once the server is quieter. When the job
  finishes, fails or stops producing output, one line goes to the project's
  Slack channel, giving the job's name, what happened, how long it ran and its
  exit code, never the command or a file path. `murmurent jobs` lists what is
  running and how earlier jobs ended, with time and disk estimates where there
  is something to base them on. The lab's rules live in one file in its
  management repository, `policy/millwright.yaml`; a commented example is in
  `templates/millwright_policy.yaml`. Guide: [Running long
  jobs](https://hallettmiket.github.io/murmurent/run_launcher/).
- **`murmurent space scan` lists what in a project could be deleted, compressed,
  moved or asked about** (#151). It looks through one project's repositories
  and data folders, reading sizes, dates, owners and names, and suggests:
  temporary files, job output that could be made again, uncompressed text data,
  duplicates, files out of place, files owned by non-members, and files already
  listed in `src/ready_to_delete.md`. Each row gives a reason and its evidence.
  `murmurent space show` lists the three most pressing first, and
  `murmurent space decide` records what you decide. Nothing is changed, moved or
  deleted, nothing in `immutable/` is ever suggested for deletion, and a
  project's keep-until date turns every "delete" into "keep". The table is kept
  in your own `~/.murmurent/space/`, readable by you only. The thresholds are in
  `policy/millwright.yaml`. Guide: [Tidying a project's
  space](https://hallettmiket.github.io/murmurent/space_table/).
- **A weekly lab-wide space scan, and the report on your laptop** (#151). On
  the server, `murmurent space schedule --install` runs `murmurent space
  scan-lab` every Sunday at 02:00: it scans every project's data folders and
  every folder under the data root that no project claims, suggests mothballing
  for projects unused for 24 months, and sends the PI a Slack summary with no
  file names. Other labs' folders are never scanned. On a laptop, `murmurent
  space lab --host <server>`, or the new Space page of the PI's dashboard,
  fetches the report over SSH. A full scan takes about 10 minutes per million
  files on the lab's network drive.
- **`murmurent run --input`** records what a job reads, so the space scan can
  tell later whether its output could be made again.

### Changed
- **The space audit is optional for each lab.** The PI chooses on or off in
  Lab settings; until then the dashboard does not show it. Off also makes the
  weekly scan do nothing. When it is not set up, it explains what is missing
  instead of showing raw errors.
- **The security scans check `immutable/`, `append_only/` and `modifiable/`**,
  as well as the old `raw/` and `refined/`. Files in `immutable/` must be
  read-only on disk.
- **Dashboard tidied** (#185): the live agent feed, My contributions,
  Inventory, the compliance panels and Installations are gone. "Create new
  project" is simpler: a description instead of a justification, no machines
  or git provider fields, the PI's own project is created at once, the chosen
  repos are made murmurent-ready automatically, and the repo list is
  rescanned. Repos are grouped by project. "space" and "security" are now
  "space audit" and "security audit".
- **The update banner speaks in words**: "Murmurent 2026.10.2 is available", or
  "murmurent_dev has 3 new changes on GitHub", with the change titles, instead
  of commit codes.
- **Both READMEs link to the documentation** at
  <https://mikehallett.science/murmurent/> near the top.

### Fixed
- **The released murmurent's dashboard showed only an error** ("static dir
  not found"). Its pages were left out of the release and of the installed
  package; both now include them.
- **The update button updated the wrong copy** when the dashboard ran from
  murmurent_dev, and could report success without restarting.
- **The agent card's disable switch and model menu edited the shared agent
  file**, changing the agent for everyone linked to it. They now make your own
  copy, as the Modify window does, and never overwrite a hand-written one.
- **Approving a project built from existing repos reported a failed
  git-remote step.** Each repo now keeps its own remote.
- **Profile and lab settings saves** go to the person whose page is open, and
  say when an edit is saved on this computer only or did not reach the lab's
  repository.
- **Files anyone can write in a data folder are marked as blocking** by the
  security scan; the check never matched before.
- **The dashboard now says when your identity card has expired.** Before, the
  sign-in page accepted you, the dashboard was then refused, and you landed back
  on the sign-in page with no reason given. Now the sign-in page checks your
  card first and, if it has expired, says on which date and gives the command
  that renews it: `murmurent pi-init <lab>` for a PI, or a new card from the PI
  for a member. A member whose own card is fine but whose PI's card (which their
  card carries) has expired is told so. In the two weeks before a card expires,
  the sign-in page shows a warning with the same command.

## [2026.10.0] - 2026-10-14

**To upgrade:** `uv tool upgrade murmurent`, then `murmurent install`, then
restart Claude Code. Then run `murmurent repo upgrade --all` once, which keeps
your folders' agent links out of git (#150). If you installed from a copy of
the repository, `git pull` there instead of the first command.

### Fixed
- **Agent links in a project folder are no longer committed** (#150). The
  links `murmurent repo adopt` makes in `.claude/agents/` point into your own
  home folder, so a committed link broke those agents for everyone else in the
  project. `adopt` now lists each link in `.gitignore`, both push commands leave
  them out, and `murmurent repo status` names any already committed and how to
  repair them. Run `murmurent repo upgrade <folder>` in each folder you have set
  up to add the `.gitignore` lines. Also fixed: adopting a folder replaced a
  group's own agent file with a link when the two had the same name.
- **A fresh install from PyPI now works fully** (#159). Three problems are
  fixed. The four murmurent data services (Oracle, data, core data and
  inventory) failed to start because a fresh install picked up version 2 of
  the `mcp` library, which they do not support yet; murmurent now asks for
  version 1. The agent activity log looked for a script in
  `~/repos/murmurent`, which only exists if you copied the repository; the
  script now ships inside the package. And the plain-English writing style
  was not installed; `murmurent setup` now links it. If you installed with
  `uv`, run `uv tool upgrade murmurent`, then `murmurent install`, then
  restart Claude Code.

### Added
- **`/murmurent-update-me` posts a status update for any project** (#152). It
  reports what is running, what finished since the last update, what is blocked
  and on whom, and the next steps, to the project's Slack channel. Built and used
  in the survival project first; most projects need no settings, and an
  optional `update_me:` block in `.murmurent.yaml` changes the defaults.
- **The adversary checks written-up prediction models and marker studies
  against TRIPOD+AI, PROBAST+AI and REMARK** (#155). Missing reporting items
  get their own section and never on their own fail a method; a high risk of
  bias does count. Work that predicts nothing about a person is left alone.
  The checklists ship as a reference page, [Reporting
  checklists](https://hallettmiket.github.io/murmurent/reporting_guidelines/).
- **Every install now gets a Murmurent Dashboard icon** (#156). `murmurent
  install` creates it: in Applications on a Mac, in the applications menu on
  Linux. Until now only installs from a copy of the repository got one, and
  nobody was told. A new command, `murmurent launcher`, re-creates it, and
  `murmurent launcher --remove` deletes it. `murmurent doctor` says whether it
  is there. Windows has no icon yet. `Open Dashboard.command` is retired; use
  the icon.

### Changed
- **You choose where your repositories live** (#166). Murmurent no longer
  assumes `~/repos`: `murmurent init` asks, `murmurent config repos-root`
  shows or changes it, the dashboard's "this machine" settings have a field
  for it, and `murmurent doctor` reports it. Nothing changes for anyone
  already using `~/repos`.
- **A project's repositories can sit in one folder** (#166). New projects go in
  a project folder, `<repositories>/<project>/<project>`, with the manuscript
  and seminar repositories beside the code; `seminar` is a new repository
  role. The flat layout stays fully supported and nobody has to move.
  `murmurent config project-layout flat` keeps new projects flat;
  `murmurent project gather <project>` moves an existing project into a folder
  (it shows its plan first and moves nothing without `--yes`).
- **Project records no longer hold one member's folder paths** (#166). Each
  computer finds its own copy of a project's repositories, so a path recorded
  by one member no longer sends everyone else's tools into that member's home
  folder.
- **"Ready" now means the folder has a `.murmurent.yaml` file, and nothing
  else** (from PR #167, found by emucaki). The check also required a
  `.claude/agents/` folder, which `adopt` always creates, so it could never
  fail. Agents in that folder make no difference: every agent already works in
  every folder. "Half set up" now means only a folder set up by a very old
  Murmurent; `murmurent repo upgrade` finishes it. The help for `--agents` and
  `--all-agents` now says they pin agents to one folder and are rarely needed.
- **Project Slack channels are named `proj-<project>`** (#157). Projects made
  with certificates were getting a channel named after the project alone. A
  new command, `murmurent project rename-slack <project>`, renames an existing
  channel to the `proj-` name, or to any name with `--to`.
- **`murmurent install` turns off Claude Code's feedback survey** (#154), which
  interrupted sessions to ask for a rating. A member who has set
  `CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY` themselves keeps their own setting.

## [2026.9.9] - 2026-09-25

### Changed
- **Two agents have new names.** `cable_guy` is now `millwright`, and
  `centre_cable_guy` is now `centre_millwright`, matching the gender-neutral
  names in the manuscript. Address them as the Millwright and the Centre
  Millwright. Their work is unchanged. `murmurent install` removes the old
  entries from `~/.claude/agents/`; if you work from a clone, re-run
  `bash scripts/setup.sh`, which now does the same. Restart Claude Code
  afterwards so it lists the new names.

### Added
- **A voice rule, `rules/voice.md`, loaded in every session.** It says to read
  the Plain English guidelines before writing anything a person will read,
  because the output style applies only when a member has selected it, and
  never to agents working on their own.
- **Research-ethics sources for the conscience.** TCPS 2 Chapter 9, OCAP,
  SAGER and the CIHR sex-and-gender requirement are now in
  `docs/edid_resources.md`, with further sources on accessibility, medical
  eponyms, and cancer data for First Nations, Inuit and Métis peoples.

### Added
- **`murmurent choreography init <name>`, and ＋ new choreography on the
  dashboard, start a choreography from nothing.** One action creates the
  repository with the lab's folder layout, starts git, makes it murmurent-ready,
  declares `kind: choreography` in `.murmurent.yaml`, poses the question, creates
  the data folders, makes the first commit, and files a project request naming
  the repository. Approving the request creates the GitHub repository, the Slack
  channel and the lead card, as for any project. The command asks for anything
  left out and shows the plan before acting; both finish with a list of what is
  left. See `docs/starting_a_choreography.md`.
- A question file may now name its repository (`repo:`), and the dashboard card
  shows it.

### Fixed
- **`repo upgrade` erased a choreography's declaration.** It, and
  `repo adopt --agents`/`--all-agents` on a ready repo, rewrote
  `.murmurent.yaml` with the readiness fields only, so `kind: choreography`
  and everything after it were lost and `choreography install` then refused the
  repo. The marker now keeps every field readiness does not own.

### Changed
- **The user-facing README is rewritten and reorganised**, from 428 lines to
  201. It now follows the Plain English output style, so it has no em dashes
  and defines each term where it first appears. The structure is six numbered
  steps with a table of contents at the top: install, say who you are, set up
  a folder, keep it up to date, what to do next, getting help. The role
  sections that made every reader scroll past the other roles are replaced by
  one routing table, "what you are doing" against "where to go".
  It also now describes what setting up a folder actually does, which is to
  turn on the check on sensitive data, rather than repeating the claim that it
  gives access to the agents.
- Two procedures moved out of the README rather than being dropped, since
  neither was documented anywhere else:
  - `murmurent centre-init`, its fifteen options and the four steps that make a
    centre joinable, are now in `docs/centre_overview.md` under "Starting a new
    centre".
  - How a PI finds their centre in the public directory and sends an encrypted
    join request is now in `docs/identity.md`, which already covered the rest
    of that exchange but not the discovery step.

### Fixed
- **Corrected what "murmurent-ready" is documented to do.** Both READMEs and
  `docs/ready_vs_projects.md` said readiness "wires the commons agents into the
  repo so Claude Code sessions opened there can use them" — the one thing it
  does not do. `murmurent setup` links the whole commons into
  `~/.claude/agents/`, which Claude Code loads in *every* directory, so every
  agent is available everywhere regardless. Verified: `murmurent_dev` has no
  `.claude/agents/` directory at all and every agent is available in a session
  there.
  What readiness actually turns on, now documented in that order: **the PHI
  check** (`hooks/phi_check.py` redacts patient identifiers from outbound tool
  calls, and returns early — doing nothing — when there is no marker to
  resolve a project from), project attribution in the audit log, attaching the
  repo to a project, and `sensitivity: clinical`. The first of those is the
  reason to make a folder ready and had been omitted entirely.
- **The in-session readiness notice no longer reports agents "not linked into
  this repo".** They are usable there anyway, so the notice implied a problem
  that did not exist and sent the reader to run a command with no observable
  effect. It now reports only a repo whose agent files point into a *different*
  murmurent than the one installed — which does change behaviour, silently,
  because Claude Code prefers a directory's own agent file.
- Both READMEs now give the simplest form of each step: `murmurent repo adopt
  ~/repos/<folder>` with no options, and no per-directory command after an
  upgrade. Agent-pinning, `--agents`/`--all-agents`, and the fact that per-repo
  agent symlinks are absolute paths that break on another machine moved to
  `docs/ready_vs_projects.md`.

### Changed
- **`murmurent repo status` verdicts say what they mean.** `• clone` named
  git's concept rather than the reader's situation and gave no hint what to do
  next; it is now `• not set up yet`. Likewise `± partial` → `± half set up`,
  `✗ not a git repo` → `✗ not tracked by git`, `✗ missing` → `✗ no such
  folder`. Internal verdict names are unchanged, so the dashboard and
  `core/adopt.py` are unaffected.
- The ready-a-directory section of both READMEs is a case-by-case table —
  every verdict, what it means, the one command to run — instead of two
  paragraphs of preamble before the table.

### Added
- **`murmurent repo adopt --all-agents`**, so setting a directory up with the
  agents is one command. Previously `adopt` took `--agents a,b,c` or linked
  nothing, which meant the documentation had to tell a newcomer to type a
  specific pair of agent names for no stated reason, and a bare `adopt` left an
  empty `.claude/agents/` that only surfaced later as a missing agent. It fails
  loudly if no commons is found rather than making the repo ready with nothing.

### Changed
- **The development README is rewritten for its actual readers** — biomedical
  scientists, not software engineers. The previous version stated true things
  with no context and no gloss ("`setup.sh` symlinks rather than copies…", "how
  to confirm you are reading this clone's commons and not a packaged copy"), and
  used headings that were engineer shorthand ("How a change gets in", "Before
  you push", "Cutting a release"). Sections are now named as the reader's own
  question and explain why before what: *I changed something. How do I make it
  part of Murmurent?*, *Publishing a new version for everyone to download*,
  *Which README to edit*. Every Murmurent-specific term — the commons, the
  publishable-files list, a branch, a pull request, a test — gets a
  one-sentence definition where it first appears.
  Removed: *Exercising Murmurent without real people*, which answered a question
  nobody asked, and the test-suite pass/fail statistics from one machine, which
  no reader could act on.

### Fixed
- **`repo adopt` and `repo upgrade` now resolve the commons the way the rest of
  the CLI does** (`core.commons.commons_root()` instead of the hardcoded
  `~/repos/murmurent` in `core.repo.murmurent_repo_root()`). On a machine
  holding both a release clone and a development one the two disagreed, so
  `murmurent doctor` truthfully reported reading the commons from
  `murmurent_dev` while a repo adopted seconds earlier was linked into
  `~/repos/murmurent`: an agent edited in the clone under development was live
  in `~/.claude/agents/` and silently absent from the repo. The rule is now one
  rule everywhere — *the clone you installed is the clone your repos follow* —
  and the `$MURMURENT_REPO_ROOT` workaround is no longer needed.
- **`murmurent repo status` prints which commons a repo follows**, and flags a
  repo following a different one. Previously discoverable only by running
  `readlink` on a symlink by hand.

### Added
- **A murmurent-ready repo now says when its wiring has fallen behind**, through
  the existing `UserPromptSubmit` hook (`hooks/context_inject.py`), so it
  appears the moment you start working rather than requiring you to go and ask.
  It reports the two states that are both actionable and otherwise silent:
  commons agents this repo has no link to (the shape a newly added agent takes,
  since nothing retro-fits links), and links resolving into a different commons.
  Keyed on the `.murmurent.yaml` marker rather than on a CHARTER, so it covers
  every ready repo and not only project repos.
  **Deliberately not reported:** a `bootstrap_version` that merely differs from
  the running version. `repo_ready.needs_upgrade` is true after every release,
  including one that changed nothing for the repo, so notifying on it would put
  a line in front of the user on every prompt after every upgrade and teach them
  to ignore the notice.
- **Bare `murmurent install` now finishes by re-linking every murmurent-ready
  repo on the machine**, so an upgrade reaches the repos people work in instead
  of stopping at `~/.claude/`. `--hooks` is unchanged (hooks only). It re-links
  the roster each repo already chose and does **not** add agents new in the
  release: that changes what a repo is, and the readiness notice above plus
  `repo upgrade --all-agents` makes it an opt-in.
  The automatic pass is restricted to repos that already carry a marker. The
  first run of it on a real machine stamped a marker and a `.vscode/` onto a
  years-old repo whose only bootstrap was a legacy `CHARTER.md` — turning an
  upgrade into an adoption and leaving untracked files in a repo whose owner had
  asked for nothing. A hand-typed `repo upgrade --all` still migrates those.

### Added
- **Both READMEs now cover making a directory Murmurent-ready and keeping it
  current**, which neither said completely. The ready-a-directory section states
  the three starting points (plain folder, long-lived repo, repo set up by an
  older release) as one procedure keyed on `murmurent repo status`, and names
  two things the verdict does not: `adopt` refuses a path outside `~/repos/`,
  and a bare `adopt` leaves `.claude/agents/` **empty** unless you pass
  `--agents` (the README previously described it as writing "a `.claude/agents/`
  folder of symlinks", which is only true when you ask for agents).
- **An upgrade is two halves** — the install, then the repos wired to it — and
  the READMEs now say which changes need no command at all. Agent, rule and
  skill *text* is live immediately because everything is symlinks; only
  structural change (a new agent file, a marker-schema bump, a version bump)
  needs `setup` / `install` / `repo upgrade`. Each README carries the table.
- `DEVELOPING.md` records a defect found while verifying the above: `repo adopt`
  and `repo upgrade` resolve the commons through
  `core.repo.murmurent_repo_root()` (hardcoded `~/repos/murmurent`, overridable
  with `$MURMURENT_REPO_ROOT`), while `setup` / `install` / `doctor` use
  `core.commons.commons_root()` (the clone you are running from). On a machine
  holding both clones they disagree silently: an agent edited in the dev clone
  is live in `~/.claude/agents/` and absent from an adopted repo. Documented
  with the `MURMURENT_REPO_ROOT` workaround rather than fixed in passing —
  changing the fallback moves where every adopted repo's links point.

### Changed
- **The two repositories no longer share one README.** `README.md` here is now
  the development repository's landing page — what the repo is, where everything
  lives, how a change becomes a pull request, how the suite is run, and how a
  release is cut. The user-facing README moved to `release/README_public.md`,
  which `release/make_release.sh` copies into the release tree as `README.md`
  (and which PyPI therefore renders as the project page). One README could not
  be both: the development repo's front page opened with install instructions
  for software nobody installs from it, and the member / PI / mayor onboarding
  flows were the first thing a would-be contributor read.
- `tests/test_release_hygiene.py` scans the release README even though its path
  is withheld, because its *content* ships. Without that, the one file every
  visitor reads was the only shipping text nothing checked for private repos,
  grant documents or Slack IDs. A second test asserts the file exists and that
  the development README is not in the shipping set.
- `DEVELOPING.md` and `README.md` now run pytest and the commons check through
  `uv run --python 3.12`. A bare `python3` is frequently a conda `base` — below
  the 3.12 floor and without fastapi, slack-sdk or mcp — where the suite
  reported 41 collection errors and the commons check reported
  `ModuleNotFoundError`, both of which read as real breakage and are not.

## [2026.9.8] — 2026-09-04

### Changed
- README (shared by the release and development repositories) and the
  documentation home page now point at `murmurent_public` as the directory that
  holds the **index of all published choreographies** (`choreographies.tsv`),
  alongside the institution list, and name the two commands that read it.

## [2026.9.7] — 2026-09-04

### Fixed
- **The author email in README was still the placeholder on the release
  repository.** The development repository had it right since 2026.9.6, and no
  release had gone out since, so the public page never changed. This release
  carries it, and the test fixture that used a real name with the placeholder
  domain now uses `@the_pi`.
- **README links go to the documentation website**
  (<https://hallettmiket.github.io/murmurent/>) instead of to the raw
  Markdown under `docs/` on GitHub. The public site itself had never built: its
  strict MkDocs build failed on 2026-09-01 over relative `agents/` links that
  were fixed in development on 2026-09-02 and ship here for the first time.
  `release/make_release.sh` now asks the public repository to rebuild the docs
  after every push, since a squashed release commit does not reliably trigger
  the path-filtered workflow on its own.

### Added
- **`murmurent doctor` is real.** It checks the Python version, whether the
  `pip` and `python` on PATH belong to the interpreter murmurent runs under,
  the agent/rule/skill links in `~/.claude/` (dangling ones included), the
  registered hooks and the interpreter they call, and whether a clone's
  `origin` can still `git pull`. Each failure prints the one command that
  fixes it. Every check corresponds to a way a real install went wrong
  silently: a `pip install -e .` from a conda `base` shell refused with
  "requires a different Python"; a development clone left pointing at the
  release repository after the split; a symlink to an agent that had left the
  commons.
- **Initializing a directory is documented from the status check down.**
  README, `docs/setup.md` and `docs/ready_vs_projects.md` now open with
  `murmurent repo status` and a verdict table (plain folder, plain clone,
  ready-but-old, ready), so nothing assumes the directory is or is not already
  ready. README and `docs/setup.md` gain an **Upgrading** section;
  `DEVELOPING.md` gains one for a development clone.

### Changed
- `murmurent setup` and `scripts/setup.sh` remove symlinks in `~/.claude/`
  that point into the commons at a file that no longer exists (an agent
  retired from the commons). Links into a personal vault or anywhere else are
  left as they are.
- `murmurent repo adopt` on a folder without `.git/` now says to run
  `git init` first, instead of only reporting that it is not a working tree.

## [2026.9.6] — 2026-09-04

### Added
- **The public choreography index is published**, which was the third piece of
  #136 and was waiting on a choreography having a public release. It lives at
  `choreographies.tsv` in `murmurent_public` and carries **locations only**:
  one `name<TAB>git_url` row, no titles or summaries, because everything a
  reader is shown is read from the choreography's own `.murmurent.yaml` and a
  second copy would drift. First entry: `inhibition`
  ([tt8804/inhibition_public](https://github.com/tt8804/inhibition_public)).
- **`murmurent choreography install <name>`** now resolves a published
  choreography's name through that index. A bare name used to be refused
  outright, which left `list` showing things that could not then be installed
  the way they were named.

### Changed
- Every failure to read the index now names the URL route, not only the 404
  case. Offline, or inside one lab with a choreography that was never
  published, the index is not needed and should not be in the way.
- An index row with a name but no URL is dropped rather than listed, so a
  half-filled row can never be offered as something to install.

## [2026.9.5] — 2026-09-02

### Added
- **`murmurent choreography install <git-url>`** — clone a choreography, read
  what it says about itself, report any agent it needs that this machine has
  not got, and make it murmurent-ready. Thin by design: it hands the clone to
  the existing `repo adopt` path rather than re-implementing readiness.
- **`murmurent choreography list`** — read the public index. The index is not
  published yet, so it says so and points at the URL route instead of failing.
- **A choreography declares itself** in `.murmurent.yaml` with
  `kind: choreography`. A repository that does not is refused, with a pointer
  to `murmurent repo adopt`: treating any cloned repository as a choreography
  would install arbitrary code as one.
- `docs/choreography.md` documents discovery and installation, which it did not
  mention at all.

## [2026.9.4] — 2026-09-01

### Fixed
- **An editable clone at any path is now found.** `commons_root()` only
  consulted `~/repos/murmurent`, so a developer who cloned to
  `~/repos/murmurent_dev` — which `DEVELOPING.md` tells them to do — silently
  read the packaged commons instead of their own clone, edited an agent and saw
  no effect, with no error anywhere.
- `murmurent install` no longer prints "Next: murmurent install --hooks" and
  then immediately runs the hooks itself.

### Changed
- README: the PyPI route now says to install `uv` first (the one-command route
  does that for you; the PyPI route did not, and `uv: command not found` was
  the first thing a new user would hit).
- README: the two-repository section now reads correctly from **either** repo,
  since both share this file, and says where to file issues.

## [2026.9.3] — 2026-09-01

### Added
- **`uv tool install murmurent` is now a complete install.** The wheel
  force-includes the commons (`agents/`, `rules/`, `skills/`, `templates/`,
  `CLAUDE.md`) under `murmurent/commons/`; `core/commons.py` resolves them, and
  a new `murmurent setup` wires them into `~/.claude/`. No clone and no
  `curl | bash` required. A clone still wins over the packaged copy, decided by
  content rather than by name, so editing an agent in a clone takes effect at
  once and an empty directory from a failed clone cannot win.

### Changed
- **`murmurent install` with no flags now performs the whole install** (wire
  the commons, then register hooks) instead of printing "not yet implemented in
  v1". `--hooks` still means hooks only, so `scripts/bootstrap.sh` and existing
  callers are unaffected.
- Licence metadata is Apache-2.0 throughout, with a matching PyPI classifier.

## [2026.9.2] — 2026-09-01

### Added
- **PyPI publishing** via `.github/workflows/publish.yml`, using trusted
  publishing (no stored token). The build job runs on every release; the
  upload job is gated on the `PYPI_ENABLED` repository variable so it is
  visibly skipped rather than silently absent until PyPI is configured.
- **`DEVELOPING.md`** (development repository only): the dev setup, what
  `rules/local/` is for, the pre-push checks, and how a release is cut.

### Changed
- `README.md` now says plainly that this repository carries released versions
  only, and points bug reports at the development repository's issues.

## [2026.9.1] — 2026-09-01

### Fixed
- **Author email in the package metadata was wrong** (`hallett.mike.t@gmail.com`);
  it is `michael.hallett@uwo.ca`. This shipped in 2026.9.0 and would have been
  the contact address on PyPI.
- **Licence metadata contradicted the licence.** `pyproject.toml` declared MIT
  while `LICENSE` is, and has always been, Apache-2.0. The metadata now matches
  the file. No licence has changed; the declaration was wrong.

## [2026.9.0] — 2026-09-01

**First public release.** Development moves to `murmurent_dev`; this repo now
carries released versions only, one commit per release.

### Added
- **`murmurent keyring`** — distribute a centre's shared secrets (the Slack token,
  and later the onboarding age key) across a principal's machines via per-machine
  `age` identities and multi-recipient `age` boxes committed to the `lab_info`
  repo, locked **per role** so a `server` machine cannot open a `mayor`-only box
  (e.g. the root CA). Commands: `init`, `authorize`, `set-secret`,
  `rotate-secret`, `revoke`, `sync`, `status`, `check`, `verify`. Self-heals via
  `murmurent reconcile`. Introduces a `.keyring/` store under `lab_info`. Design
  and runbooks in [`docs/keyring.md`](docs/keyring.md) /
  [`docs/keyring_deploy.md`](docs/keyring_deploy.md).
- **`rules/local/`** — a deployment layer for facts true of one centre only
  (its own private repos, Slack IDs, local conventions). `scripts/setup.sh`
  symlinks these alongside the shared rules when the directory exists; a clone
  without one simply skips it.

### Changed
- `CLAUDE.md` is institution-agnostic: no hardcoded university, GitHub owner
  written as `<owner>`, and no reference to any one centre's private repos.
- `rules/slack.md` carries the posting protocol only. The channel, workspace
  and bot are deployment facts and belong in `rules/local/`.

### Fixed
- **Slack notifications no longer default to one lab's channel.**
  `dashboard/slack_notify.py` and `commands/reconcile_cmd.py` each hardcoded a
  channel ID as the last-resort destination for every notification, so any
  installation would have posted there. Both now resolve from
  `MURMURENT_SLACK_DEFAULT_CHANNEL` / `MURMURENT_SLACK_INFRA_CHANNEL` or
  `~/.config/murmurent/`, and decline to post when unset.

## [2026.7.0] — 2026-07-16

First numbered release. Establishes version tracking itself (issue #24):

### Changed
- **Single source of truth for the version.** `pyproject.toml` now reads
  `__version__` from `src/murmurent/__init__.py` via Hatchling's
  `[tool.hatch.version]`, so the package metadata, `murmurent --version`, and
  the `bootstrap_version` stamped into every repo's `.murmurent.yaml` can no
  longer disagree. Previously `pyproject.toml` said `1.0.0` while the runtime
  reported `0.1.0`.
- **Adopted CalVer** (`YYYY.M.MICRO`), bumped only on structural releases and
  tied to the `murmurent repo upgrade` mechanism: if the version changed, run
  `murmurent repo upgrade --all`; if it didn't, you're current.

### Notes
- Because `Readiness.needs_upgrade` compares the stamped `bootstrap_version`
  against the current version by string inequality, existing murmurent-ready
  repos (stamped `0.1.0`) will show `needs_upgrade = True` once. That's the
  intended "a new release shipped" signal — run `murmurent repo upgrade --all`
  to re-stamp them. Harmless if you don't; agent content is already current via
  the symlinks.
- The on-disk/on-wire schema versions (`MARKER_SCHEMA`, `CARD_VERSION`,
  `SIGNED_CARD_VERSION`) are versioned independently of this release number and
  bump only when their own format changes.
