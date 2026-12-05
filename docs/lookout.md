# The lookout: keeping a repository current

The lookout does one job, in whatever repository it is run: it reads the
places where new tools, models, releases and techniques appear, and reports
the few that would improve that repository. It began in murmurent's own
development repository, and most of this page describes it there. From
December 2026 any repository can turn it on with a list of its own: see
[In any other repository](#in-any-other-repository).

## In murmurent's own repository

New tools, methods and conventions for agentic AI appear every week, from
Anthropic, from the other harnesses murmurent runs on, from the research
literature and from the people who use these systems. Nobody in a research
centre has the hours to read it all, and a system that is not kept current
quietly falls behind the one its members would have built this year. The
[lookout](https://github.com/hallettmiket/murmurent/blob/main/agents/lookout.md)
does the reading, on a schedule, and reports the few items that would make
murmurent better at its one job.

**What it does.** It reads murmurent's own files first, then its own earlier
reports, then every page on the [watch list](watch.md), then a fixed set of
searches, and reports at most ten items, best first. Each item leads with
**why it is suggested, in plain words** a researcher can follow, then one of
three labels: `ADOPT` (a clear gain, the PI decides, the blacksmith builds),
`CONSIDER` (needs a trial or a scope decision first) or `WATCH` (worth
knowing, not ready), then the **effort to build it** (`small`, `medium` or
`large`: the blacksmith's work, not the item's importance). The technical
part follows: what the thing is, the murmurent file or agent it would touch,
the link and the date read. A **Source** column, in two or three words, says
where each item was found, so a reader sees at a glance which sources earn
their place.

**Video.** People who publish near-daily videos on Claude Code techniques
are on the watch list as named channels. The lookout reads what each one
uploaded since the last report from the channel's own feed and reads the
relevant uploads by their transcripts, with `scripts/lookout_videos.py`;
never the title alone, never as watched. Each report says, per channel, how
many uploads were read and what came of them, and the bookworm keeps that
as the channel's yield, so which channels are worth following is learned
over the months rather than guessed now. An empty run
still lists what it read, so silence is never ambiguous.

**What it does not do.** It installs nothing, enables nothing and edits
nothing: the PI decides, the [blacksmith](agents.md#blacksmith) builds, the
[bookworm](agents.md#bookworm) keeps the watch list. It reports nothing it
did not read today on its own page, and nothing murmurent already has under
another name. A query carries public terms only, never the centre's name, a
person's, a project's, a server's or a file path.

## The report, as an issue

When run as the routine, each report is one GitHub issue in the murmurent
repository, labelled `lookout` and titled `Lookout: <date>: <one line>`,
with a short index table (item, label, effort, source), one block per item
giving the why, what it is, where in murmurent and the link, and the two
closing sections as its body, and a one-line
Slack note through `murmurent project note` naming it. The issues are the
lookout's memory: it reads the last few before it searches, so nothing is
reported twice. Close an issue when its items are decided; the lookout reads
closed issues too.

Create the label once, in the repository:

```bash
gh label create lookout --color 1D76DB --description "The lookout's reports: new techniques worth a look"
```

## The schedule

The routine is a Claude Code **cloud scheduled task** (Claude Code called
these routines until November 2026; `/routines` still works and `/schedule`
is the current name). It runs on Anthropic's machines, in a fresh clone of
the repository's default branch, on a schedule kept on your claude.ai
account, not in any file. Two consequences shape the prompt below: the
clone has none of your machine's files, so the agent is read from the
repository rather than from `~/.claude/agents/`; and the `murmurent` command
is not installed there, so the report is the GitHub issue alone and no
Slack note is posted (GitHub's own notifications carry it).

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
   the earlier issues labelled lookout, then every page on docs/watch.md,
   then its fixed searches. File one GitHub issue in this repository,
   labelled lookout, titled "Lookout: <date>: <the verdict's one line>", with
   at most ten items in the report table and the two closing sections. Install
   nothing, enable nothing, edit nothing, commit nothing. If you could read
   nothing, file no issue.
   ```

3. Run it once by hand with `/schedule run` and read the issue it files.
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
your own computer. It finds the newest lookout issue, lists what each
channel uploaded since that issue, reads the relevant uploads by their
transcripts, has the lookout judge them here, and adds what it found to the
issue as a comment. `/murmurent-lookout-videos dry-run` shows the comment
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
   scheduled lookout, so its issue exists. If it does not yet, the comment
   goes on the newest lookout issue and says which.
4. Run it once by hand and read the comment it adds. Nobody is there to
   approve a prompt on a timed run, so check it ran through.

## In any other repository

Any repository that builds something can have the lookout watch for what
would improve it. A repository that serves open models to a lab, say, wants
to hear of a new model worth serving or a new harness worth trying, and most
of that appears on company pages, release notes and video, not in papers.
(Papers are the Bookworm's: see [The literature watch](bookworm_watch.md). A
repository may have both, either, or neither. Many need no lookout at all.)

The difference from murmurent's own repository is where the list comes from.
There it is the public page [`docs/watch.md`](watch.md). Anywhere else it is
a file at the top of the repository, **`lookout_watch.md`**, which holds:

| Part | What it is |
|---|---|
| `about` | one or two lines on what the repository is for; read when judging, never sent anywhere |
| `sources` | pages to read: a changelog, a release page, a project's news page. Each has a name, an `https://` address and what to read on it |
| `videos` | YouTube channels, read by their transcripts; each a name and the channel's id |
| `searches` | web searches, in public terms: a kind of tool, a method, a kind of model |

**A run fetches those pages and channels and sends those searches, word for
word, and nothing else.** They are the only text about the repository that
leaves the computer, so a person approves them first, in a terminal.

To set it up:

1. Nothing to turn on: the lookout is on in every murmurent-ready
   repository, and **waiting**. It reads nothing outside until a person has
   approved a list. `murmurent lookout status` says `WAIT` and why.
2. Ask for a draft: `lookout, draft the watch list`. It reads the
   repository, makes no web call, and replies with a `lookout_watch.md` for
   you to save at the top of the repository. Its addresses come from what
   the model remembers, so open each one. Or start from a blank:
   `murmurent lookout list --template > lookout_watch.md`.
3. Edit it. `murmurent lookout list` checks it and shows what a run would
   read. It refuses an address that is not a plain public `https://` page (no
   `?` or `#` part, no port, no login), a value written over more than one
   line, a
   search that names the project or looks like a file, a path or an
   identifier, and more than 25 pages, 15 channels or 12 searches.
4. `murmurent lookout approve`, in a terminal. It shows every page, channel
   and search and asks. Commit the file.
5. Run it: `lookout, what is new for this repository?`

Editing anything in the list afterwards undoes the approval, and the next
run reads nothing until you approve again. That includes `about`, the names
and the "what to read" notes, because a run reads them too. Text below the
list is yours and a run does not read it. An approval older than 120 days still
works and says it is getting old.

**Why the approval cannot be written by an agent.** The approval is three
lines in the file. A hook, `watch_approval_guard`, refuses any tool call in
a Claude Code session that would fill them in or run the approve command, so
an agent misled by a page it read cannot approve its own list. Install it
with `murmurent install --hooks`. Like the data guards it is a guardrail for
an agent's mistake, not a lock: it sees only tool calls made inside a
session.

**The report** has the same shape as above, with "Where in the repository"
in place of "Where in murmurent". On a timer it is a GitHub issue labelled
`lookout` in that repository; by hand it is the reply. A paper the lookout
comes across is named in one line for the Bookworm's watch, not judged.

**Sensitive projects.** A repository whose project is `restricted` or
`protected` runs the lookout only when its PI has added `sensitive_ok_by:
'@handle'` under `lookout:` in `.murmurent.yaml`.

**On a timer.** Run it from your own computer (the desktop app's scheduled
tasks), in the repository, with the prompt "read the lookout's instructions
and follow them". The run needs the `murmurent` command, because that is
what checks the approval; without it the lookout stops.

## Turning it off

| To | Run |
|---|---|
| see whether it runs here, which job and why | `murmurent lookout status` (`RUN`, `STOP`, or `WAIT` when it is on but its list is not approved) |
| turn it off in one repository | `murmurent lookout off` (commit `.murmurent.yaml`) |
| turn it off for every repository on your computer | `murmurent config lookout off` |
| undo either | `murmurent lookout on`, `murmurent config lookout on` |

The dashboard's **Projects and repos** panel marks each repository where the
lookout has not been turned off with **🔭 lookout**: green when it runs,
amber when it is waiting for a person to approve its list (it reads nothing
until then), grey when it is stopped by your computer's switch or the
project's sensitivity. Hover over it for the reason.

Near the bottom of the dashboard, **What the lookout and the bookworm
found** lists every murmurent-ready repository on your computer with two
halves, one for the lookout and one for the [Bookworm's
watch](bookworm_watch.md). Each half shows:

- where it stands: on (green), on and waiting for approval (amber, with what
  the drafted list would send and the command to run), on with no list yet,
  stopped (with the reason), or off;
- a **turn off** or **turn on** button. It writes the same line in the
  repository's `.murmurent.yaml` as `murmurent lookout off`. That file is
  committed, so once you commit and push it the change applies to everyone
  who works in the repository; the button says so before it acts. To turn
  the lookout off on your own computer only, use `murmurent config lookout
  off`;
- its last five reports, so a report is not missed when nobody opens GitHub:
  the newest in full (its one-line verdict, and each item with its label,
  the video step's items included), the four before it one line each, and a
  link to every report. It says how long ago the last one came, in amber
  when that is more than five days for the lookout.

Repositories where neither agent has a list yet are folded into one line
each at the bottom. The panel reads issues with `gh` only for repositories
that have an approved list, keeps them for 15 minutes (**↻ refresh** reads
them again), and says why in place of the reports when a repository cannot
be read (no GitHub remote, `gh` not signed in). The dashboard never approves
a list: approval is in a terminal.

Off on your computer wins over any repository's setting. The lookout checks
first and stops with one line, so a scheduled task left behind does nothing;
delete the task too (`/schedule list`, or the app's **Scheduled** page). A
cloud run cannot see your computer's setting, only the repository's.

## On Antigravity

Antigravity can run the lookout on a timer with `/automation` (a cron
schedule; each run a fresh conversation), but this has not been tried.
Things to know before trying it: it is in the Antigravity app only; an
unattended run refuses anything that needs approval, so grant `murmurent
lookout status`, `gh issue list` and `gh issue create` beforehand; it uses
the Flash model unless another is chosen, which matters for judging papers;
and its documentation does not say whether the computer must stay awake.
Write the prompt as the cloud routine's is written ("read `agents/lookout.md`
and follow it"), so it does not depend on Antigravity calling the agent by
name. Record the trial in the agent's `harnesses:` entry.

## By hand

Ask it a question in any session:

```
lookout, anything new on agent memory since October?
lookout, has Claude Code changed how subagents are defined?
lookout, is there a maintained MCP server for UniProt?
```

It answers in chat in the same shape, and files an issue only if asked.

## Where the findings go next

An `ADOPT` the PI accepts is a task for the blacksmith, or for a session,
with the issue as its brief. One that touches a hook, a secret, patient data
or what leaves the machine names the security guard as its first reviewer.
One that changes how an agent file is written must leave the agent tests
passing. The decision and its reason go on the issue before it is closed, so
the next report, and the next PI, can read why.

## What to tune

- **The watch list** ([watch.md](watch.md)): the pages. A centre on another
  harness adds its changelog; one with a field the searches miss adds a
  query. The bookworm edits; the lookout proposes.
- **The cap**: ten items, in the agent file's `items_max`. Fewer is better.
- **The cadence**: edit the task with `/schedule update` or on claude.ai/code/routines.
