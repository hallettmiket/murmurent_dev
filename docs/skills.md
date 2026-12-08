# The skills (slash commands)

A **skill** is a set of instructions for one job that you start by typing a
slash command in a Claude Code session, for example `/murmurent-push`. The
skills below come with murmurent and are available in any session once
`scripts/setup.sh` (or `murmurent setup`) has linked them into
`~/.claude/skills/`. Each links to its own file, which says exactly what it
does.

| You type | What it does |
|---|---|
| [`/murmurent-push`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-push/SKILL.md) | Stage, commit and push one repository, safely. It leaves out per-machine files and files that look like secrets, refuses large files that belong in `append_only/`, never touches `immutable/` or `append_only/`, and posts a note to the project's Slack channel. Use it in any repository that has a `.murmurent.yaml` file |
| [`/murmurent-project-push`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-project-push/SKILL.md) | The same for every repository a project owns, in one go. A repository that fails a check is held back and the rest go ahead; you get one summary and one Slack note. See [Project-wide push](cli_manual.md#project-wide-push-managed-mirrors) |
| [`/murmurent-update-me`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-update-me/SKILL.md) | Post a plain-English status update for the project to its Slack channel: what is running, what finished, what is blocked and on whom, and what is next. `dry-run` shows the text without posting. See [Creating a project](project_intra.md) |
| [`/murmurent-machines`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-machines/SKILL.md) | Show the load on every machine you can reach, as a table. `usage` shows storage instead; `status` only says which machines answer. See [The machines you can reach](machines.md) |
| [`/murmurent-lookout-videos`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-lookout-videos/SKILL.md) | The lookout's video step, run from your own computer: reads the new videos on the watch list's channels by their transcripts and adds what it finds to the lookout's latest report. See [Video from your own computer](watch_timers.md#video-from-your-own-computer) |
| [`/murmurent-course`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-course/SKILL.md) | Teach you a subject over several sessions, remembering what you have already shown you know. Start it by typing `teacher course <subject>`, not the slash command. See [Teacher](agents.md#teacher) |
| [`/murmurent-admin`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-admin/SKILL.md) | For a mayor or registrar: reload murmurent's purpose from the code and documentation before changing the centre's administration, the join flow or provisioning |
| [`/murmurent-onboard`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-onboard/SKILL.md) | For a mayor or registrar: handle an encrypted join request that arrived by email. It decrypts and files the request, shows who is asking, and, once you say so, approves it and creates the group's Slack channel, GitHub repository and file permissions, or declines it |
| [`/murmurent-reset`](https://github.com/hallettmiket/murmurent/blob/main/skills/murmurent-reset/SKILL.md) | Back up `~/.murmurent`, then reset this machine's murmurent state to a fresh start. `--dry-run` shows what it would do. Credentials and other projects' installs are kept unless you ask otherwise. See [Install and setup](setup.md) |

## Skills from elsewhere

Murmurent names two skills it does not ship, because they belong to others:

- **`deep-research`**, Anthropic's, for reviewing a whole field. The main
  session runs it and the Bookworm then checks every citation in its report.
  See [Reviewing a field](agents.md#reviewing-a-field-deep-research-then-the-bookworm).
- **`grilling`**, for working out what to do next by question and answer.
  Install it with `npx skills add mattpocock/skills`.

No agent needs either one. An agent uses an outside skill only when it is
present, and does the job another way when it is not.
