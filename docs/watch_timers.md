# Running the watches on a timer

Murmurent has two watches for a repository: the [lookout](lookout.md), for
new tools, models and releases, and the [Bookworm's
watch](bookworm_watch.md), for new papers. Each can be asked by hand at any
time. This page is about having them run by themselves.

## Which kind of timer

| What runs | Where its timer runs | Why |
|---|---|---|
| The lookout, in your own repository | your own computer | the run needs the `murmurent` command, which checks that a person approved the list before anything is read |
| The Bookworm's watch, in any repository | your own computer | the same |
| The lookout, in murmurent's own repository | Anthropic's machines (a cloud scheduled task) | its list is a public page, so nothing needs checking on your computer |
| The lookout's video step, for murmurent's repository | your own computer | YouTube refuses transcripts to cloud machines |

A cloud run in your own repository would not work: the `murmurent` command
is not installed there, so both agents stop and read nothing.

## On your own computer

A **local scheduled task** in the Claude desktop app runs a prompt in a
folder on a schedule, on this computer, while it is awake and the app is
open.

First check that the desktop app is at a version listed in
[If you use the Claude desktop app: update it](setup.md#installing-the-cli-and-commons-all-users)
in the setup guide, which also gives the reason.

Before you set one, the watch must be ready: `murmurent lookout status` (or
`murmurent bookworm watch status`) in the repository says `RUN`. If it says
`WAIT`, a person has not approved the list yet, and a timed run would do
nothing. See [setting up the lookout](lookout.md#setting-it-up-in-a-repository)
or [setting up the Bookworm's watch](bookworm_watch.md#setting-it-up).

1. Open **Scheduled** in the app's sidebar and choose **New task** (or ask a
   session to create one).
2. Folder: the repository.
3. Prompt, one task per watch:

   | Watch | Prompt |
   |---|---|
   | Lookout | `lookout, what is new for this repository? File the report.` |
   | Bookworm | `bookworm, anything new for this project? Report as your instructions say for a timed run.` |

4. Schedule: twice a week for the lookout; once a week is usually enough
   for the Bookworm, since each run looks back to its last report (30 days on the
   first run).
5. Run it once by hand and read what it produced. Nobody is there to approve
   a permission prompt on a timed run, so check that it ran through, and
   allow the commands it asked for (`murmurent lookout status`, `murmurent
   lookout sources`, `murmurent lookout report list`, `murmurent lookout
   report post`, `murmurent project note`, and for the Bookworm `gh issue
   list`, `gh issue create`, `gh repo view`, `murmurent bookworm watch status`, `searches`, `save-report` and
   `murmurent cite check`).

**Where the reports go.** The lookout files its report as a GitHub
discussion in the repository's Lookout category or, where that is not possible,
as an issue labelled `lookout`. The Bookworm files one labelled `bookworm` when
the repository is private, and keeps the report on your computer when it is
public. The dashboard's **What the lookout and the bookworm found** panel
shows all of them.

Create the labels once in each repository:

```bash
gh label create lookout --color 1D76DB --description "The lookout's reports: new tools worth a look"
gh label create bookworm --color 5319E7 --description "The bookworm's watch: new papers for this project"
```

**When a timed run finds the watch waiting or turned off**, it reads
nothing, files nothing and says why in one line. It never drafts a list on a
timer. Delete a task you no longer want (the app's **Scheduled** page):
turning a watch off stops it reading, but the task still wakes up.

## In the cloud: murmurent's own lookout

Murmurent's own lookout runs as a Claude Code **cloud scheduled task** (Claude Code called
these routines until November 2026; `/routines` still works and `/schedule`
is the current name). It runs on Anthropic's machines, in a fresh clone of
the repository's default branch, on a schedule kept on your claude.ai
account, not in any file. Two consequences shape the prompt below: the
clone has none of your machine's files, so the agent is read from the
repository rather than from `~/.claude/agents/`; and the `murmurent` command
is not installed there, so the report is on GitHub alone and no
Slack note is posted (GitHub's own notifications carry it). A cloud session
is also refused the GitHub interface that creates discussions, so the report
arrives as an issue labelled `lookout`; `murmurent lookout report
move-issues`, from your own computer, turns it into a discussion.

Set it up once, from any Claude Code session:

1. Type `/schedule the lookout, twice a week` and answer the questions it
   asks. Repository: this one. Cadence: Monday and Thursday, a few minutes
   past seven, Toronto time, which as a cron line is
   `CRON_TZ=America/Toronto 7 7 * * 1,4` (a run exactly on the hour can start
   late, so the docs suggest a minute past).
2. Give it this prompt:

   ```
   You are the lookout. Read agents/lookout.md in this repository and follow
   it exactly as your instructions: read CLAUDE.md, docs/agents.md,
   docs/harnesses.md and the Unreleased section of CHANGELOG.md first, then
   the earlier reports (python3 scripts/lookout_reports.py list), then every
   page on docs/watch.md, then its fixed searches. File one report with
   python3 scripts/lookout_reports.py post --title "Lookout: <date>: <the
   verdict's one line>" --body-file <file>, with at most ten items in the
   report table and the two closing sections. That command decides where
   the report goes (a discussion in the Lookout category, or an issue
   labelled lookout where this machine may not create a discussion); never
   file it any other way. Install nothing, enable nothing, edit nothing, commit
   nothing. If you could read nothing, file nothing.
   ```

3. Run it once by hand with `/schedule run` and read the report it files.
   `/schedule list` shows it; claude.ai/code/routines pauses or deletes it.

### The network setting

The scheduled run reaches only the sites its **cloud environment** allows
(a cloud environment is the sandbox the run works in, with its own list of
permitted sites). The default, called **Limited**, allows package
registries, GitHub and a few cloud services, which leaves out about half
the watch list: the video channels, arXiv, and the Antigravity, MCP and
Codex pages. The first scheduled run found this (issue 360). The setting
lives on your claude.ai account, so it is changed in the browser, once:

1. Go to claude.ai/code/routines, click the lookout's task, open the menu
   beside its name and choose **Edit**.
2. Find the **Cloud environment** row, below **Trigger** or under
   **Advanced settings > General**. Hover over the environment in the list
   and click the settings icon on its right.
3. Under **Network access**, keep **Limited** and leave **Allow package
   managers** ticked: the run needs it to install the transcript package.
4. Enter these in **Allowed domains**, one per line (a leading `*.` covers
   every subdomain):

   ```
   youtube.com
   *.youtube.com
   arxiv.org
   *.arxiv.org
   antigravity.google
   modelcontextprotocol.io
   developers.openai.com
   ```

5. Click **Save changes**. The next run uses the new setting.

**Full** access would also work and allows every site. **Limited** with
this list is the safer choice: the lookout reads pages written by
strangers, and a short list limits where a run could send anything. An
environment that opens read-only is shared by your organization; an Owner
changes it under **Cloud environments** in the admin settings.

**GitHub is the exception.** A cloud run reaches `github.com` through a
gateway that serves only the repositories attached to the task, so no
entry in the list opens another repository's releases page or commits
feed. The lookout reads those sources from their files on
`raw.githubusercontent.com`, which the default list already allows; the
[watch list](watch.md#reading-from-the-scheduled-run) names the file for
each.

After changing the setting, run the task once by hand and read the issue it
files: its `UNRESOLVED` line names whatever is still out of reach. YouTube
refuses transcript requests from cloud machines even when the site itself
is allowed, so the video channels are read from your own computer instead
(next section).

Twice a week is enough: a changelog gains a handful of entries in three
days, and a report that arrives more often is a report nobody reads. A
centre that wants another cadence changes the schedule line.

**Check it is still scheduled.** Claude Code 2.1.329 (19 November 2026)
changed how saved scheduled tasks are stored: most saved by earlier versions
need scheduling again. The lookout's first run found this, which is why it
is written here. When a report has not arrived for a week, `/schedule list`
or claude.ai/code/routines shows whether the task still exists; if not,
create it again. The same applies to the reconcile routine.

## Video from your own computer

YouTube answers the scheduled run's request for a channel's list of uploads
but refuses its request for a transcript (seen on 2026-11-26: every one was
sent to a bot check). The scheduled run therefore lists the uploads and
leaves the transcripts to `/murmurent-lookout-videos`, a skill you run on
your own computer. It finds the newest lookout report, lists what each
channel uploaded since that report, reads the relevant uploads by their
transcripts, has the lookout judge them here, and adds what it found to the
report as a comment. `/murmurent-lookout-videos dry-run` shows the comment
without posting it.

**When YouTube refuses your computer too.** A home connection is often
refused as well. Name a server of yours that YouTube does answer, once, in
the `env` block of `~/.claude/settings.json`:

```json
"MURMURENT_LOOKOUT_VIA": "<ssh host>"
```

The video script then sends itself over ssh to that server for the
transcripts this computer could not get, and the server sends back the text.
The server needs only `uv`; nothing is installed there and nothing of
murmurent is read. Only an 11-character video id is ever sent. The judging
stays on your computer, which is why this is safe for a server that holds
lab data, where letting the cloud run log in to it would not be.

**On a timer.** In the Claude desktop app, a local scheduled task runs the
skill for you, on this computer, while it is awake and the app is open:

1. Open **Scheduled** in the sidebar and choose **New task** (or ask a
   session to create one).
2. Folder: your murmurent repository. Prompt: `/murmurent-lookout-videos`.
3. Schedule: Monday and Thursday mornings, an hour or two after the
   scheduled lookout, so its report exists. If it does not yet, the comment
   goes on the newest lookout report and says which.
4. Run it once by hand and read the comment it adds. Nobody is there to
   approve a prompt on a timed run, so check it ran through.

## On Antigravity

Antigravity can run the lookout on a timer with `/automation` (a cron
schedule; each run a fresh conversation), but this has not been tried.
Things to know before trying it: it is in the Antigravity app only; an
unattended run refuses anything that needs approval, so grant `murmurent
lookout status`, `murmurent lookout sources`, `murmurent lookout report list`
and `murmurent lookout report post` beforehand; it uses
the Flash model unless another is chosen, which matters for judging papers;
and its documentation does not say whether the computer must stay awake.
Write the prompt as the cloud routine's is written ("read `agents/lookout.md`
and follow it"), so it does not depend on Antigravity calling the agent by
name. Record the trial in the agent's `harnesses:` entry.

## When a report has not arrived

1. `murmurent lookout status` or `murmurent bookworm watch status` in the
   repository: `STOP` and `WAIT` each give the reason.
2. The task itself: the app's **Scheduled** page for a local task,
   `/schedule list` or claude.ai/code/routines for the cloud one. A local
   task runs only while the computer is awake and the app is open.
3. The dashboard panel says how long ago each repository's last report
   came.
