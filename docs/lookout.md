# The lookout: keeping a repository current

Every repository that builds something leans on tools, models and methods
that keep changing: a library's new release, a better open model, a harness
that now does what took a week of glue last year. Nobody in a research
centre has the hours to read all of it. The
[lookout](https://github.com/hallettmiket/murmurent/blob/main/agents/lookout.md)
does the reading for one repository and reports the few items that would
improve it.

It does one job, the same everywhere. It reads the repository first, then
its own earlier reports, then the pages, video channels and searches on the
repository's **watch list**, and reports at most ten items, best first. Each
item leads with **why it is suggested, in plain words**, then a label:
`ADOPT` (a clear gain; the PI decides, the main session builds it and the inspector checks it), `CONSIDER`
(needs a trial or a decision first) or `WATCH` (worth knowing, not ready).
Then come the effort to build it, what it is, the file it would touch, the
link and the date read.

It installs nothing and edits nothing. It reports nothing it did not read
today on its own page, and nothing the repository already has under another
name.

## Does your repository need one?

Murmurent has two watches. A repository may use both, either, or neither.

| | The lookout | [The Bookworm's watch](bookworm_watch.md) |
|---|---|---|
| Reads | company pages, release notes, changelogs, video | papers and preprints (PubMed, bioRxiv, medRxiv, arXiv) |
| Looks for | tools, models and methods the repository could use | findings that bear on the project's scientific goals |
| Suits | a repository that builds software or serves models | any research project |
| Its list | `lookout_watch.md` | `bookworm_watch.md` |

A project that is mostly analysis or mathematics usually needs only the
Bookworm. A repository that builds a tool others use, or serves open models
to a lab, gains from the lookout: a new model worth serving or a new harness
worth trying appears on a company's page or in a video long before it is in
a paper.

Both are on in every murmurent-ready repository and both **wait**: neither
reads or searches anything until a person has approved its list. If your
repository needs no lookout, turn it off ([below](#turning-it-off)) or
simply leave it waiting.

## Setting it up in a repository

What the lookout may read is a file at the top of the repository,
**`lookout_watch.md`**, which holds:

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

**What the approval does and does not cover.** The approval fixes what the
agent is given to send, and the commands refuse to print anything else. What
the agent then opens while it reads (a paper's own page, a release note
linked from a listed page) is limited by its instructions, not by a lock: an
agent misled by a page it read could open an address nobody approved. Its
instructions tell it to treat a page's text as something read, never as an
instruction, and to follow links only to a short list of sites.

**Sensitive projects.** A repository whose project is `restricted` or
`protected` runs the lookout only when its PI has added `sensitive_ok_by:
'@handle'` under `lookout:` in `.murmurent.yaml`.

## The report

By hand, the report is the reply in your session. On a timer, each report
is filed with `murmurent lookout report post` and titled `Lookout: <date>: <one
line>`. In murmurent's own repository it is a GitHub **discussion** in the
**Lookout** category; in a repository without that category it is an issue
labelled `lookout`. A report is a list of things worth a look, not a piece of
work, which is why it lives in Discussions: whoever decides to act on an
item uses GitHub's "Create issue from discussion", so the issue list holds
only work someone has taken on. Its body is a short index table (item,
label, effort, source), then one block per item giving the why, what it is,
where it would go and the link, then what was read and set aside. A one-line
Slack note through `murmurent project note` names it. The reports are the
lookout's memory: it reads the last few before it searches (discussions and
older issues alike), so nothing is reported twice.

**Where the reports go, set up once.** GitHub has no command for making a
discussion category, so a maintainer does it by hand: turn Discussions on
(the repository's Settings, General, Features), then on the Discussions page
add a category named **Lookout**, format **Announcement** (only maintainers
and the scheduled run can start a discussion in it; anyone can comment).
`murmurent lookout report where` says which the next report will
be. One case is neither: a discussion can only be created through GraphQL,
one of GitHub's two programming interfaces, and a Claude Code cloud session,
where the scheduled run happens, is not allowed to use it. There the command
files the report as an issue labelled `lookout` and says so, and reads the
earlier reports through the other interface. Run `murmurent lookout report
move-issues` from your own computer to turn that issue into a discussion. Older reports filed as issues move across with `murmurent
lookout report move-issues` (`--dry-run` first): each becomes a
discussion with its comments and a link back, and the issue is closed with
the new address. Without the category the label is used instead; the
command that creates it is in
[Running the watches on a timer](watch_timers.md#on-your-own-computer).

A paper the lookout comes across is named in one line for the Bookworm's
watch, not judged.

## By hand

Ask it a question in a session in the repository:

```
lookout, anything new on agent memory since October?
lookout, has Claude Code changed how subagents are defined?
lookout, is there a maintained MCP server for UniProt?
lookout, what is new for this repository?
```

It answers in chat in the same shape, and files an issue only if asked.

## On a timer

Twice a week is enough. How to set the timer, for the lookout and for the
Bookworm's watch, is in [Running the watches on a timer](watch_timers.md).
In short: in your own repository the timer runs on your own computer,
because the run needs the `murmurent` command to check that a person
approved the list. Murmurent's own lookout runs in the cloud, from its
public list.

A timed run that finds the lookout waiting does nothing and says so. It
never drafts a list and never files an issue until a person has approved
one.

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

## Where the findings go next

An `ADOPT` the PI accepts is a task for the main session, with the report as
its brief, and the inspector checks what it builds. One that touches a hook, a secret, patient data
or what leaves the machine names the security guard as its first reviewer.
In murmurent's own repository, one that changes how an agent file is
written must leave the agent tests passing. The decision and its reason go on the issue before it is closed, so
the next report, and the next PI, can read why.

## In murmurent's own repository

New tools, methods and conventions for agentic AI appear every week, from
Anthropic, from the other harnesses murmurent runs on, from the research
literature and from the people who use these systems. Nobody in a research
centre has the hours to read it all, and a system that is not kept current
quietly falls behind the one its members would have built this year. The
[lookout](https://github.com/hallettmiket/murmurent/blob/main/agents/lookout.md)
does the reading, twice a week, and reports the few items that would make
murmurent better at its one job. It is the same job as in any other
repository; what differs is the list and the timer.

**Its list** is the public page [`docs/watch.md`](watch.md), kept by the
bookworm and reviewed like any other page, so it needs no terminal approval
and there is no `lookout_watch.md` here. It reads murmurent's own files
first, then its own earlier reports, then every page on that list, then a
fixed set of searches, and reports at most ten items, best first. Each item leads with
**why it is suggested, in plain words** a researcher can follow, then one of
three labels: `ADOPT` (a clear gain, the PI decides, the main session builds it and the inspector checks it),
`CONSIDER` (needs a trial or a scope decision first) or `WATCH` (worth
knowing, not ready), then the **effort to build it** (`small`, `medium` or
`large`: the work of building it, not the item's importance). The technical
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
nothing: the PI decides, the main session builds, the
[inspector](agents.md#inspector) checks, and the
[bookworm](agents.md#bookworm) keeps the watch list. It reports nothing it
did not read today on its own page, and nothing murmurent already has under
another name. A query carries public terms only, never the centre's name, a
person's, a project's, a server's or a file path.

Its timer is a cloud scheduled task, and its video channels are read from a
member's own computer: both are set up in
[Running the watches on a timer](watch_timers.md).

## What to tune

- **The list.** In your repository, edit `lookout_watch.md` and approve it
  again. In murmurent's, the bookworm edits [watch.md](watch.md) and the
  lookout proposes.
- **The cap**: ten items, in the agent file's `items_max`. Fewer is better.
- **The cadence**: change the scheduled task
  ([Running the watches on a timer](watch_timers.md)).
