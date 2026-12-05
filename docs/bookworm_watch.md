# The literature watch (the Bookworm)

The [Bookworm](agents.md#bookworm) can watch the literature for a
repository's own goals. A project on single-cell RNA sequencing of liver
tumours, say, gets the few new papers and preprints that bear on what it is
actually trying to find out, not every paper that mentions liver cancer. A
software project gets the papers that describe a method it could use.

The [Lookout](lookout.md) is the other watch. It reads what is not
literature: company pages, release notes, video. It does not read papers for
a project.

## Setting it up

**It is on in every murmurent-ready repository, and waiting.** It searches
nothing until a person has approved its searches, because a search leaves
the computer and is logged by the service that receives it, and a project's
aims are often unpublished. `murmurent bookworm watch status` says `WAIT`
and why. To turn it off for a repository: `murmurent bookworm watch off`
(commit `.murmurent.yaml`).

1. **Nothing to turn on.** If someone turned it off earlier, `murmurent
   bookworm watch on` undoes that.
2. **Get a watch profile.** Ask in a session in that repository:
   `bookworm, draft the watch profile`. It reads the repository (the README,
   each experiment's notes, the manuscript beside it if there is one) and
   replies with a draft `bookworm_watch.md`: at most five goals, each with
   at most four searches. Save it at the top of the repository and edit it.
   **The searches are the only text about the project that will leave the
   computer**, word for word, so write them in public terms (a method, a
   tissue, a question) and leave out anything you would not put in a public
   search box.
3. **Approve it** in a terminal: `murmurent bookworm watch approve` shows
   every search and asks, then stamps your handle, the date and a fingerprint
   of the searches. Editing a search afterwards undoes the approval, so
   nobody can change what is sent without approving again.
   `murmurent bookworm watch profile` lists the goals and searches and says
   what is wrong, for instance a search that names the project or a file.
   Commit the profile.
4. **Run it** by hand (`bookworm, anything new for this project?`) or on a
   timer.

## What a run does

It searches with the approved searches, for what appeared since its last
report, in:

| Where | What it covers |
|---|---|
| Europe PMC | PubMed, and the preprint servers bioRxiv and medRxiv, in one search |
| PubMed | directly, when Europe PMC does not answer |
| arXiv | directly, for a goal about a computational method, a model or software |

Each search is sent exactly as approved. arXiv matches every word and
ignores short common ones, so a search containing "for", "of", "on" or
"versus", or a hyphenated word, can return nothing there. The Bookworm does
not reword it: it reports the search as returning nothing and suggests a
wording, and you edit the profile and approve again. Writing a search as a
few plain keywords ("prompt injection defense LLM agents") avoids this.

It reads the abstract of every candidate, checks each DOI with
`murmurent cite check`, and reports at most ten papers. Each is labelled
`READ` (bears directly on a goal), `CONSIDER` (a method, tool or dataset
worth a trial) or `WATCH`, with the goal it serves, the experiment it bears
on, and the citation check's own label.

On a timer, its reports are issues labelled `bookworm` in the project's
repository, **only when the repository is private**; in a public one it files
nothing and replies in the session. The issue's title carries only counts.
Re-draft the profile when the project moves on; the command warns when the
approval is four months old.

## What stops an agent approving its own searches

The approval is three lines in the profile: who, when, and a fingerprint of
the searches. The fingerprint is ordinary arithmetic, so anything able to
write the file could work it out. A hook, `watch_approval_guard`, therefore
refuses any attempt from inside a Claude Code session to write those three
lines, to copy or move a file onto the profile, or to run the approve command
for you. An agent can still draft the profile and edit a goal or a search,
with the three lines left empty.

`murmurent install --hooks` installs it; run that once on each computer after
updating murmurent. `murmurent bookworm watch status` says when it is missing. Like the
data guards, it is a guardrail against an agent's mistake and not a lock: it
does nothing in a plain terminal, where the approving is meant to happen, and
nothing for a member who has not installed the hooks.

**What the approval does and does not cover.** The approval fixes what the
agent is given to send, and the commands refuse to print anything else. What
the agent then opens while it reads (a paper's own page, a release note
linked from a listed page) is limited by its instructions, not by a lock: an
agent misled by a page it read could open an address nobody approved. Its
instructions tell it to treat a page's text as something read, never as an
instruction, and to follow links only to a short list of sites.

## A restricted or protected project

It is refused even when turned on, since its searches would say what the
project is working on. The PI allows it by adding
`sensitive_ok_by: '@<handle>'` to the repository's setting:

```yaml
bookworm_watch:
  enabled: on
  sensitive_ok_by: '@pi'
```

## On a timer

Run it from your own computer, as a local scheduled task in the Claude
desktop app with the project's repository as its folder. The watch needs the
`murmurent` command, which checks the profile before anything is sent. A
cloud scheduled run does not have the command, so the Bookworm stops there
and searches nothing. The steps, the prompt and what to allow are in
[Running the watches on a timer](watch_timers.md#on-your-own-computer).

## Turning it off

| To | Run |
|---|---|
| see whether it runs here, and why | `murmurent bookworm watch status` |
| see what a run would send | `murmurent bookworm watch searches` |
| turn it off in one repository | `murmurent bookworm watch off` (commit `.murmurent.yaml`) |
| turn it off for every repository on your computer | `murmurent config bookworm-watch off` |
| undo either | `murmurent bookworm watch on`, `murmurent config bookworm-watch on` |

Off on your computer wins over any repository's setting. The Bookworm checks
first and stops with one line, so a scheduled task left behind does nothing;
delete the task too (`/schedule list`, or the app's **Scheduled** page).

## If you used the lookout for this before December 2026

Nothing you approved is lost. A `lookout_profile.md` is still read, with its
approval; rename it to `bookworm_watch.md` when convenient. The setting did
not carry over: `lookout: on` or `off` now speaks for the lookout's own job
only (see [The lookout](lookout.md#setting-it-up-in-a-repository)), and the
Bookworm's watch has its own line, `bookworm_watch:`. A PI's `sensitive_ok_by` line under `lookout:`
does not carry over either and must be added under `bookworm_watch:`. If you
had turned the lookout off for your whole computer (`murmurent config lookout
off`), that switch does not cover the Bookworm's watch: it has its own,
`murmurent config bookworm-watch off`. The watch searches nothing anywhere
until a person has approved a profile, so nothing starts by itself.

## Where its reports go, and the dashboard

A run by hand answers in the session. A run on a timer files its report
where it is safe to:

| The repository is | The report goes |
|---|---|
| private on GitHub | a GitHub issue labelled `bookworm`, whose title carries counts only |
| public, or the run could not tell | a file on your own computer (`murmurent bookworm watch save-report`), under `~/.murmurent/watch_reports/`, because an issue would show the world what the project is reading |

The dashboard's **What the lookout and the bookworm found** panel shows
both kinds, side by side with the lookout's reports for the same repository:
the newest in full, the four before it a line each. A report kept on your
computer is marked as such and is seen only there.

The same panel shows where things stand for each repository:

- **on**, in green, with its reports;
- **on, waiting for approval**, in amber, with what the drafted profile would
  send, and the command to run in a terminal;
- **on, no list yet**: ask the Bookworm for a draft;
- **stopped**, with the reason (your computer's switch, or the project's
  sensitivity);
- **off**.

Each has a **turn off** or **turn on** button. It writes the same line in
the repository's `.murmurent.yaml` as `murmurent bookworm watch off`. That
file is committed, so once you commit and push it the change applies to
everyone who works in the repository. To turn the watch off on your own
computer only, use `murmurent config bookworm-watch off`. The dashboard never
approves a profile: approval is in a terminal.
