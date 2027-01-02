---
date: 2026-05-05
tags: [murmurent, manual]
---

# Murmurent CLI: User Manual

> Working draft. Companion to [[group_level]] design.
> Updated as new commands emerge in the design conversation.
> Re-read in full before every edit; keep it consistent with [[group_level]].
>
> **⚠ Project lifecycle superseded (2026-07):** the `project new / admit /
> release` flow below predates the certificate-based project model. Projects
> are now a set of *existing* repos + machines + certified members, created
> from the dashboard and managed with the identity commands in the next
> section: see [project_intra.md](project_intra.md).

## Overview

The Murmurent CLI manages the configuration that lets your local Claude Code instance act as a member of a murmurent-enabled group. It does **not** run agents: it manages agent installation, group membership, role assignments, projects, and the day-to-day verbs that touch group artefacts.

Design choice: a thin CLI is preferred over a GUI until a concrete onboarding need demands one.

## Conventions

- All commands accept `--help`.
- A row marked **Not built yet** describes a planned command. Today it only prints "not yet implemented in v1" and changes nothing.
- The CLI uses your GitHub identity for attribution; assignments and approvals are signed where possible.
- Where a command is restricted (PI-only, lab_manager-only), this is enforced by the lab-management repo's branch-protection rules, not by the CLI alone: the CLI's check is a first line of enforcement only.

## Installation

For **first-time** setup as a new member, follow [Install & setup](setup.md): `murmurent install`, then `murmurent init` and your membership card.

For **subsequent** installs (e.g. on a second machine, or after a fresh OS) where the member is already registered:

```
murmurent install
```

Effects:
- Links Murmurent's agents, rules and skills into `~/.claude/`, and leaves any file of your own in place.
- Registers the MCP servers in `~/.claude.json`.
- Registers the data guards in `~/.claude/settings.json`, also for commands a skill runs as it loads, and adds permission rules that keep Claude Code's file tools away from Murmurent's secrets. See [Install & setup](setup.md).
- With `--hooks`, does only the two steps above about MCP servers and hooks, and links nothing.
- Links the plain-English writing style into `~/.claude/output-styles/` (select it with `/config` → *Output style*).
- Turns off Claude Code's feedback survey in `~/.claude/settings.json`, unless you set `CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY` yourself.
- Creates the **Murmurent Dashboard** icon (skip with `--no-launcher`). `murmurent launcher` re-creates it; `murmurent launcher --remove` deletes it; `--local-model` does the same for the icon of the [model on this computer](harnesses.md#a-model-on-your-own-computer-in-one-click); `--user <handle>` makes it always open as that handle.

`murmurent install` does **not** generate an age key or push a member profile: those are one-time onboarding events.

### This computer's settings

Stored in `~/.murmurent/machine.yaml`. Each applies to this computer only.

| Command | Effect |
|---|---|
| `murmurent config repos-root [FOLDER]` | Show, or set, the folder where this computer keeps its git repositories (default `~/repos`). Setting it moves nothing |
| `murmurent config project-layout [nested\|flat]` | Show, or set, where new projects go: `nested` (one project folder holding its code, manuscript and seminar repositories; the default) or `flat` (each repository directly in the repositories folder). Existing projects are not moved |
| `murmurent config speak-language [CODE] [--voice NAME] [--list]` | Show, or set, the language agents speak their verdicts in on this computer (a Piper language code such as `fr_FR`; `en` is English, the default). Writes the `language` line of `~/.murmurent/speak` and fetches that language's voice when Piper is installed; `--list` shows the languages with a voice, `--voice` names a Piper voice for one the table lacks |

## Command reference

### Agents

| Command | Effect | Notes |
|---|---|---|
| `murmurent agent which [--repo <path>]` | Show which version of each agent Claude Code will use, and where it comes from | One row per agent: **centre version**, **your version** or **your agent** (from your vault), **project version** (committed in the repo), **local file** (this machine only), **broken link**, or **not installed**. `--repo` describes a session started in that repo, whose own `.claude/agents/` wins |
| `murmurent agent eval [<agent>...] [--case ID] [--changed] [--dry-run] [--issue]` | Run the reference agents' graded cases against the agent files of a murmurent_dev checkout | One line per case, `PASS` or `FAIL` with the reason; records under `~/.murmurent/agent_eval/`. `--changed` runs only agents whose file or cases changed since their last run; `--issue` files failures as a GitHub issue labelled `agent-eval`. Exit 1 when any case failed. See [Testing the agents](agent_eval.md) |
| `murmurent agent eval-box [--check] [--model-socket PATH]` | On Linux, fetch the image of the sealed box that OpenCode graded cases run in (once for each machine). With `--check`, fetch nothing: try from inside the box to read your folders, reach the network and write outside the case's folder | Where the image is, or one line per attempt and exit status 1 if any succeeded |
| `murmurent agent eval ... --repeat N --label NAME` | Run the chosen cases N times, each as a run of its own, under a name (a model's, say). A model does not answer the same way twice, so one run says little; three is a fair least. `--harness <name>` and `--model <name>` run the cases on another program or model. |
| `murmurent agent eval-compare <base> <new>` | Set two sets of graded runs side by side: for each case, in how many runs each side passed, the totals, and how often a difference that size would arise by chance. Each side is a label or run names separated by commas. `--json` for the numbers. See [`agent_eval.md`](agent_eval.md), "Comparing two models". |
| `murmurent agent eval --set NAME` | Run the cases a named set lists (`tests/agent_eval/sets/NAME.yaml`). `model_trial` is the set every model is compared on. |
| `murmurent agent eval-runs [--label NAME RUN...]` | List the graded runs recorded on this machine with their label, model and score; with `--label`, give earlier runs a label. |
| `murmurent agent list` | List installed agents in `~/.claude/agents/` | Each shown as **linked** (commons symlink), **forked** (personal copy), or **user-file**; forks also show upstream/local drift status |
| `murmurent agent fork <name> [--force] [--project P]` | Replace a commons agent's symlink with an editable personal copy | Preserved across commons upgrades; canonical copy in the vault's `agent_forks/` (rides `murmurent vault sync` to your other machines; legacy `~/.murmurent/agent_forks/` when no vault), hardlinked into `~/.claude/agents/`. `--force` re-snapshots from the current commons. `--project P` keeps the copy in your vault's `projects/P/agents/`, for that project only |
| `murmurent agent sync [--repo PATH] [--all]` | Install the version of each agent that should win | The lab's into `~/.claude/agents` unless you have your own; project and per-project versions into a repo; agents switched off there. See [Choosing an agent's version](agent_versions.md) |
| `murmurent agent off <name> --project P` / `on` | Switch an agent off (or back on) for you in one project | Becomes Claude Code's `Agent(<name>)` deny rule in the repo's `.claude/settings.local.json`. Guardians cannot be switched off |
| `murmurent agent share <name> --lab` / `--repo PATH` | Make the version you use the lab's (PI only) or a project's | `--lab` commits it to the lab-management repo's `agents/`; `--repo` copies it into `.murmurent/agents/` for you to commit |
| `murmurent agent drift [<name>]` | Merge indicator for forks | Per fork: `UP-TO-DATE` / `LOCAL-ONLY` / `UPSTREAM` / `DIVERGED` / `ORPHANED`, plus a summary of forks needing review |
| `murmurent agent unfork <name> [--force]` | Restore the commons symlink, dropping the personal copy | Prompts if local edits would be lost, unless `--force` |
| `murmurent agent relink` | Re-link the vault's personal agents (symlinks) + forks (hardlinks) into `~/.claude/agents/` | Run after a vault pull on another machine (`scripts/setup.sh` also runs it). Migrates a legacy `~/.murmurent/agent_forks/` into the vault once; idempotent and non-destructive |
| `murmurent agent new <name> [-d "..."] [--model M] [--tool T]` | Create a personal agent of your own, kept in your vault. It is never part of the shared set |  |

### Preferences

Personal preferences profile lives at `~/.claude/murmurent-preferences.yaml` (local; never committed to group repos). Sets standardised cross-cutting fields once across all installed `personal` agents. See [Tool preferences](group_level.md#tool-preferences-defaults-overrides) for the controlled vocabulary.

| Command | Effect |
|---|---|
| `murmurent preference show` | **Not built yet.** Print the effective preferences profile |
| `murmurent preference set <field> <value>` | **Not built yet.** Set a standardised field; warns if `<field>` is not in the centre + guild vocabulary |
| `murmurent preference unset <field>` | **Not built yet.** Remove a field (agents fall back to registry default) |
| `murmurent preference validate` | **Not built yet.** Check the profile + every installed agent's `defaults` against the controlled vocabulary; prints warnings (typos, unknown enum values, missing-but-expected fields) |

### Groups

| Command | Effect |
|---|---|
| `murmurent group list` | **Not built yet.** List groups visible from your identity |
| `murmurent group join <group>` | **Not built yet.** Request membership; PI approves |
| `murmurent group leave <group>` | **Not built yet.** Remove yourself from a group |
| `murmurent group-slack-share <group>` *PI* | Seal the lab's Slack bot token to each active member's attested card key and commit it to the lab records (`security/slack_bot_token.sealed.json`), so members can post notes from their own machines. Re-run after adding a member or rotating the token |
| `murmurent group-slack-unlock <group>` | Member: open the token the PI shared, with this machine's key, and store it at `~/.config/murmurent/groups/<group>/slack-token`. `murmurent project note` tries this itself when the machine has no token; `--check` only reports |
| `murmurent group-setup <group> --set <key>=<value>` *PI* | Fill in a group's post-creation details, written to its `lab.md` (repeatable `--set`; interactive without `--set`). Keys: `github`, `github_org`, `notebook_host`, `notebook_path`, `slack_workspace`, `slack_invite_url`, `data_host`, `data_raw`, `data_refined`. Setting `github=<org>/<repo>` also fills `github_org` when unset, clearing the "no GitHub org configured" warning |
| `murmurent group-slack-setup <group> [--token T] [--invite-url URL]` *PI* | Connect your lab's own Slack workspace: walks you through making a bot token, checks it against Slack, and stores it at `~/.config/murmurent/groups/<group>/slack-token`. See [Group Slack setup](group_slack_setup.md) |
| `murmurent group-reconcile <group> [--apply]` *PI* | Compare the group's members with its Slack workspace and GitHub repository and report who is missing. `--apply` adds the missing GitHub collaborators; Slack on a free plan cannot invite by program, so it prints the invite link |
| `murmurent group-remove-member <group> <handle> [--delete] [--yes]` *PI* | Remove a member: out of the group's Slack channel, off its GitHub repository, and marked `removed` in the roster (`--delete` removes the roster file instead) |
| `murmurent group-init-toolkit <group> [--dir D] [--create-repo OWNER/REPO]` *PI* | Create the group's private toolkit repository, `<group>_toolkit`, where group agents that replace the commons agents live. `--create-repo` also makes the private GitHub repository and records it on the group |

### Members of the lab

| Command | Effect |
|---|---|
| `murmurent member list` | List every member with their status |
| `murmurent member add <handle> --full-name "..."` *PI* | Add a member to the roster, the lab's list of its members |
| `murmurent member deactivate <handle>` / `activate <handle>` *PI* | Mark a member inactive, or active again |
| `murmurent request join <project> [--reason "..."]` | Ask the PI to admit you to a project |
| `murmurent request list [--all]` | Your own requests; with `--all`, every pending one (PI) |
| `murmurent request approve <id>` / `decline <id> --reason "..."` *PI* | Approve a request, which adds the person to the project, or decline it with a reason |

### Roles (PI-only commands marked)

| Command | Effect |
|---|---|
| `murmurent role list [--group <g>]` | **Not built yet.** List roles and current operators |
| `murmurent role describe <role>` | **Not built yet.** Print charter, cardinality, current operators |
| `murmurent role assign <role> <member>` *PI* | **Not built yet.** Open a role-transition issue |
| `murmurent role revoke <role> <member>` *PI* | **Not built yet.** Open a revoke issue |
| `murmurent role transfer <role> <from> <to>` *PI* | **Not built yet.** Open a transfer issue |
| `murmurent role ack <issue>` | **Not built yet.** Acknowledge a proposed assignment (proposed operator) |

### Identity & project certificates (current model)

| Command | Who | Effect |
|---|---|---|
| `murmurent init` | everyone | One-time identity setup (handle, official/institutional handle, email, GitHub, Slack) |
| `murmurent enroll [--group <g>] [--project <p>]` | member | Proof-of-possession request to send to the PI / project lead |
| `murmurent pi-init <lab>` | PI | Self-issue your PI ID; become your lab's trust root |
| `murmurent issue-member-card <enroll.json> --group <g>` | PI | Sign a member card (DM'd on Slack by default) |
| `murmurent import-card <bundle.json> [--trust-root <r>]` | anyone | Verify + store a card you were issued (PI / member / lead / project) |
| `murmurent whoami` | anyone | Your verified identity + trust root |
| `murmurent issue-project-lead-card <handle> --project <p>` | PI | Delegate a project to its creator (the lead) |
| `murmurent project-add-member <handle-or-email> --project <p> [--enrollment <f>] [--no-open-mail]` | lead | Sign a member into a project (cert + DM + channel invite + access on every repository). A handle with no key on file (someone from another group) is put on the member list at once, awaiting a certificate, and is sent the enrollment steps; `--no-pending` refuses instead. An email address murmurent does not know records an invitation and drafts the email to send (opened in your mail client unless `--no-open-mail`); the handle fills in when the enrollment arrives |
| `murmurent project-remove-member <handle> --project <p> [--no-dm]` | PI or lead | Remove a member: revoke their project card (a lead's removal waits for the PI's `project reconcile --apply`), remove them from the channel and from every GitHub repository the project lists, and tell them by direct message. Lists what it could not do |
| `murmurent project-whoami` | anyone | Prove which projects this machine's cards certify you for |
| `murmurent project-unarchive --project <p>` | PI | Bring a deleted project back (certs stay revoked; re-issue) |
| `murmurent revoke-project --project <p>` | PI | Revoke every card issued for a project |
| `murmurent member-audit` | PI | Check every roster member holds a valid certificate |
| `murmurent crl` / `murmurent revoke` | PI/mayor | Inspect / extend the revocation list |
| `murmurent identity-init [--rotate]` | anyone | Create this machine's signing key, your murmurent ID. Normally made for you on your first command; `--rotate` replaces it, after which you need a new card |
| `murmurent identity-card <handle> [--out FILE]` | mayor | Write a card holding a member's netname and their own group's role, to hand to them |
| `murmurent identity-import <card-file>` | member | Import the card the mayor gave you (`-` reads standard input), so this machine knows your role |
| `murmurent issue-pi-card <enroll.json> [--handle H] [--out FILE]` | mayor | Sign a PI's card with the centre root key, after checking the enrollment and that the handle is a registered PI or leader |
| `murmurent issue-project-card <enroll.json> --project <p> [--lab L] [--out FILE]` | PI | Sign a card that binds a member's key to one project of a lab you lead |
| `murmurent project-repair-lead <project> [--lab L]` | PI | Repair an older project that refuses to add members with "no lead card for project"; revokes nothing and is safe to repeat |
| `murmurent centre-pin <unique_name> [--hub-dir D] [--fingerprint F]` | member | Fetch a centre's published signing key and revocation list from your `murmurent_public` copy and trust it on this machine. Confirm the fingerprint with the mayor by another route and pass it as `--fingerprint` |

### Projects

| Command | Effect |
|---|---|
| `murmurent project list` | List projects you are a member of |
| `murmurent project describe <name>` | Charter, MEMBERS, status |
| `murmurent project status [<name>]` | One project as a whole: its repositories, data folders, what it reads without owning, its keep-until date, when it was last used, and whether it is active, quiet or dormant. With no name, the project of the repository you are in. See [Every repository is in a project](ready_vs_projects.md#every-repository-is-in-a-project) |
| `murmurent project set <name> [--data-folder F]... [--reads-from F]... [--retain-until DATE] [--clear data-folders\|reads-from]` | Set a project's data folders, what it reads without owning, and its keep-until date | Commits and pushes the project record |
| `murmurent project add-repo <name> <folder-or-repo> [--role R] [--home] [--create-remote]` *PI or lead* | List one more repository on a project's record. A repository may be in several projects: a note about it goes to each project's channel, and its data stays with the project that listed it first (the others read its folders) unless `--home` moves it here (#253). `--create-remote` creates a private `<org>/<repo>` on GitHub for a clone with no remote (`<org>` from `lab.md`), pushes, records the remote and grants every member access; without it, a clone with no remote is named with that hint (#269) | Commits and pushes the project record; `--create-remote` creates a GitHub repository |
| `murmurent project release-repo <name> <repo>` *PI or lead* | Take a repository off a project's record, so the project no longer claims it; the clone on disk is untouched (#250) | Commits and pushes the project record |
| `murmurent project migrate [--apply] [--yes]` | List every repository and every folder directly under `immutable/` and `append_only/` that no project claims, and propose project records for them (`x`, `x_manuscript` and `x_seminar` become one project `x`). Writes nothing without `--apply`, and asks before writing (`--yes` skips the question). Never moves, renames or deletes anything |
| `murmurent project new <name> --charter <file> --members <list>` *PI/proposer* | Create a new project |
| `murmurent project members <name>` | Print MEMBERS |
| `murmurent project admit <name> <member>` *PI* | Add a member to an older project's `CHARTER.md` and `MEMBERS` files on this machine. It gives no access: for that, issue a project card (see [Identity & project certificates](#identity-project-certificates-current-model)) |
| `murmurent project release <name> <member>` *PI* | **Not built yet.** Remove a member |
| `murmurent project pause <name>` *PI* | **Not built yet.** Mark inactive |
| `murmurent project resume <name>` *PI* | **Not built yet.** Mark active |
| `murmurent project end <name> --reason <r>` *PI* | **Not built yet.** Terminal event |
| `murmurent project archive <name>` *PI* | **Not built yet.** Archive repo + data |
| `murmurent project gather <name> [--yes]` | Move a project's repositories on this computer into one project folder. Shows the plan and moves nothing without `--yes`; never overwrites; lists anything to fix by hand |
| `murmurent project note "<text>" [--project <name>] [--dry-run]` | Post a short note (a release note after a push) to the channel this repository's notes belong in: its project's channel, else the lab's; never a shared channel. Prints where it went or why it was not posted. `--dry-run` shows the destination only |
| `murmurent project channels` | Audit every project's Slack channel: id, name, archived or not, whether the bot is in it; lists repositories in more than one project (a note about one goes to each project's channel) and projects with no channel. Read-only |
| `murmurent project channel [--project <name>]` | Print the project's Slack channel id, one per line when the repository is in several projects, or fail with the reason (no channel yet) |
| `murmurent project workspace-check <name>` *PI* | Report which of the project's certified members are in the Slack workspace, and so who still needs the invitation link |
| `murmurent project invite-guests <name>` *PI* | Invite members from other groups into the project's channel as guests. Where the Slack plan does not allow guests, it prints the invitation link |
| `murmurent project backfill` / `migrate-charters [--keep]` | For older projects: copy `CHARTER.md` projects into the current project records. `migrate-charters` then deletes each charter file whose copy was checked; `--keep` keeps them |
| `murmurent project provision-slack <name>` *PI* | Create the project's private Slack channel, named `proj-<name>`, and invite its certified members. Idempotent |
| `murmurent project rename-slack <name> [--to <channel>]` *PI* | Rename the project's Slack channel to `proj-<name>`, or to the name given. For channels made before 2026.10.0 without the `proj-` prefix (#157) |
| `murmurent project provision-github <name> [--create] [--org <org>]` *PI* | Give the project's certified members collaborator access on every GitHub repository it lists. Creates nothing unless `--create`, which makes a private `<org>/<name>` repository for a project with no repository yet |
| `murmurent project reconcile <name> [--apply]` *PI* | Compare the project's Slack channel and the collaborators of every GitHub repository it lists with its certified members. Reports drift and what it could not do (members with no GitHub login, refused calls); `--apply` invites the missing, removes the extras, and revokes the cards of members a lead removed. Nobody is swept from the channel while any member's Slack account is unresolved |

### Project-wide push + managed mirrors

Back up **every** repo a project owns in one go, with the same per-repo safety
pre-flight as `/murmurent-push` (secret scan, secret-shaped names, governed-data
+ large-file guards). A repo that fails is blocked; the rest proceed. Exit codes:
**0** all clean · **1** partial · **2** nothing pushable / project not found.

| Command | Effect |
|---|---|
| `murmurent project push [--project <name>] [-m <msg>] [--detail]` | Commit + push every repo of a project; one plain-language summary + one Slack note to the project channel |
| `murmurent project mirror add <repo> <dest> [--project <name>]` | Record a GitHub mirror for a repo — an `org/name` shorthand (→ GitHub HTTPS) or a full git URL (e.g. `git@…`). Idempotent |
| `murmurent project mirror remove <repo> <dest> [--project <name>]` | Drop a recorded mirror (the working clone's git remotes are left as-is) |
| `murmurent project mirror list <repo> [--project <name>]` | List a repo's recorded mirrors |

**Mirrors** are extra push destinations beyond the primary `origin` — the
inter-group case where each lab's org wants its own copy. Each is managed as an
explicit `mm-mirror-<slug>` git remote, created/synced idempotently at push time;
`origin` is **never** touched, and no silent multiple-push-URLs are used, so each
destination's success/failure is reported **separately** ("also backed up to
labB: ✔ / ⚠ could not reach — tell your PI"). A mirror failure never rolls back
or blocks the primary push; it only downgrades the exit code to **1**.
Authentication is whatever your `git`/`gh` already has for that org.

### Repos (cross-machine inventory + adopt)

Terminal twin of the dashboard's **Repos** panel. All three commands
use the same core modules as the panel (`core.repo_inventory`,
`core.adopt`), so the two surfaces can't drift. **"Murmurent-ready" and
"a project" are two different things**: see
[`ready_vs_projects.md`](ready_vs_projects.md) for that distinction.

| Command | Effect |
|---|---|
| `murmurent repo list [--host <name>]` | Every git clone on **this** machine, each with its readiness verdict (`✓ ready` when it has a `.murmurent.yaml` marker, otherwise `• not set up yet`). Issue #94: this machine only, so remote hosts are skipped; view another machine's repos on its own dashboard ([Remote dashboard access](remote_dashboard.md)) |
| `murmurent repo status <path-or-name> [--host <name>]` | Is this repo murmurent-ready? A path is checked directly (local, or on `--host` over SSH); a bare name is searched on this machine only (another machine's repos are seen on its own dashboard). Ready means the `.murmurent.yaml` marker is present; `.claude/agents/` plays no part. `partial` means only a legacy `CHARTER.md` setup (run `repo upgrade`). Also lists agent links that git tracks, with the repair (#150). Exit 0 = ready, 1 = not ready, 2 = not found (scriptable) |
| `murmurent repo adopt <path> [--lab <slug>] [--agents a,b] [--all-agents] [--host <name>] [--no-commit]` | Make an existing clone **murmurent-ready**: writes the `.murmurent.yaml` readiness marker and a `CLAUDE.md` stub, links the agents (every commons agent for a repository with no marker yet, as the dashboard does; `--agents` names fewer), lists the links in `.gitignore` so they stay on this machine, and commits the marker, stub and `.gitignore` so every clone is ready (`--no-commit` leaves that to you). Every repository belongs to a project, so when no project lists this one, adopt also records a one-repository project for it, with you as lead; an existing project is never changed. Adopting again changes nothing. See [Every repository is in a project](ready_vs_projects.md#every-repository-is-in-a-project) |
| `murmurent repo upgrade [<path> \| --all] [--add-agents a,b] [--all-agents]` | Bring ready repos up to the current Murmurent release: converts legacy `CHARTER.md` bootstraps to the marker, migrates the marker schema, re-links commons agents, and records on this machine which release linked each repo (`~/.murmurent/repo_bootstrap.yaml`, no longer written into the committed marker). `--all` also registers any clone that arrived with its marker. Agent *content* updates never need this: symlinks track the commons clone automatically |
| `murmurent repo private add <pattern>` / `remove <pattern>` / `list` | Mark a repository (by name, or a pattern of paths such as `~/personal/*`) private on this machine: it is never scanned, shown on the dashboard or published. The repository itself is not touched |

### Experiments

Experiments follow the lab project structure: `exp/<integer>_<slug>/` in the project repo, with immutable and append-only data on the lab VM.

| Command | Effect |
|---|---|
| `murmurent experiment new --project <project> --name <slug> [--output-tier append_only\|modifiable]` | Scaffold `exp/<next-int>_<slug>/` with `README.md`, `run_all.py` skeleton, `notebook.md` template; create `$MURMURENT_DATA_ROOT/immutable/<project>/<exp>/` and the output folder in the chosen tier (`append_only/` by default, `modifiable/` for working data that may change; the repository's `.murmurent.yaml` may set `output_tier:` as its default); open `notebook.md` in Obsidian |
| `murmurent experiment list [--project <project>]` | List experiments and their `status` |
| `murmurent experiment status <project> <slug> --set <state>` | Update the `status` field on a notebook entry |
| `murmurent experiment ingest <project> <slug> <source> [--instrument <t>] [--accept] [--dry-run]` | Classify files in `<source>` as raw vs derived (instrument profile + generic patterns), present for mandatory review, then copy: raw → `$MURMURENT_DATA_ROOT/immutable/<project>/<slug>/` (chmod a-w), derived → `.../append_only/<project>/<slug>/instrument_outputs/`. Compute SHA-256; update `immutable_data:`, `instrument_outputs:`, `checksums:` in `notebook.md`. **A file already filed is never replaced**, in either folder: the same name with the same content is left alone and reported; the same name with different content is refused for that file, the rest are still filed, and the command exits 1. To file a new version, give it a new name ending in the next number (`plate.csv`, then `plate_2.csv`). Two files in `<source>` with one name (in different sub-folders) would land on the same name, so both are refused; `--dry-run` warns of this. |
| `murmurent experiment attach <project> <slug> <file>` | **Not built yet.** Place a documentation file (photo of paper notebook page, sketch) into the appropriate subfolder; downsamples camera photos; never used for data files |

### Lab in the loop

A **loop** is one question worked in cycles of design, make, test and analyze.
Bench work is asked for in a written **job memo** and comes back as a table in
an **assay format**, a file that says which columns, units and controls a
result must hold. Full page: [Lab in the loop](lab_loop.md). The four commands
marked **terminal** sign a record: they show what is being signed, ask, and
refuse when no person is at a terminal to answer. Every command takes
`--repo PATH` (default: the repository the current folder is in).

| Command | Effect |
|---|---|
| `murmurent assay list [--json]` | The assay formats this project can use, with version and source: the project (`loops/assay_formats/`), the lab's records, or murmurent (`plate_viability`, `qpcr`, `binding`). A file that looks like a format and is not read as one (`.yml`, capital letters, a link that leads nowhere, a folder) is listed as "not read", and the command exits 1 |
| `murmurent assay show <name> [--header] [--json]` | What a result table for that assay must hold; `--header` prints the first line of a blank table |
| `murmurent assay new <name>` | Start a format in `loops/assay_formats/<name>.yaml` as a commented file to edit; never replaces one |
| `murmurent assay check <table.csv> --assay <name> [--memo ID] [--samples CSV] [--json]` | Check a table against a format. Prints `OK`, `OK WITH FLAGS`, `FAILED RUN` or `NOT ACCEPTED`, a verdict for each plate, every problem and every flag. Exits 0, 0, 3, 1. Changes nothing. In a protected project, or one whose sensitivity is not on record, it prints nothing a row holds |
| `murmurent loop new <loop> [--project P] [--kind hypothesis\|selection] [--question T] [--designated @h ...] [--involvement people_led\|shared]` | Start a loop: `loops/<loop>/loop.md`, an empty reference set, and cycle 1 with its experiment folder `exp/<n>_<loop>_c01/`. Needs the data root and a project record with a sensitivity. Refuses `model_driven`, which is not built |
| `murmurent loop approve [<loop>]` | **Terminal.** The project's lead signs the loop record |
| `murmurent loop design [<loop>]` | Start the current cycle's `design.md` from the template and print which agent to ask for what |
| `murmurent loop audited [<loop>] --verdict <line> --report <file>` | Record the adversary's audit of the design as it stands: the verdict line, a copy of the report, the fingerprint of what was audited. A design changed afterwards needs a new audit |
| `murmurent loop approve [<loop>] --design [--reason T]` | **Terminal.** A designated member signs the design. Signing again after a first return is recorded as an amendment and needs `--reason` |
| `murmurent loop memo new [<loop>] --stage make\|test --assay <name> --assign <who> [--to member\|lab\|core\|remote_lab] [--due D] [--protocol PATH] [--reagent R ...] [--agreement T] [--request-id ID] [--predictions F] [--repeat-of ID]` | Write a draft memo (`C01-T1`: cycle 1, first test memo) and its sample list. Needs a signed design |
| `murmurent loop memo list [<loop>] [--cycle N] [--json]`, `murmurent loop memo show <memo>` | The memos of a cycle and the state of each; one memo with its signature, history and the first line of the table to send back |
| `murmurent loop memo counsel <memo> --verdict <line>` | Record the lawyer's verdict on what a memo sends out of the project |
| `murmurent loop approve [<loop>] --memo <memo>` | **Terminal.** A designated member signs the memo; the lead, for work that leaves the project |
| `murmurent loop memo send <memo>` | Signed to sent. Compares the memo's reagents with the lab's stock by name. Work leaving the project needs its agreement, counsel and the lead's signature first |
| `murmurent loop memo agree\|start <memo>`, `murmurent loop memo propose <memo> --change T --reason T`, `murmurent loop memo decline <memo> --reason T` | The person the memo is for agrees, starts, proposes a change to the protocol, or declines |
| `murmurent loop return <memo> [<table.csv>] [--original PATH ...] [--report FILE] [--supersedes K --reason T]` | File what came back, where the data root is: originals to `immutable/<project>/<exp>/<memo>/return_<k>/`; the table, the two parts of the report and a manifest to the same path under `append_only/`. **Nothing already filed is ever replaced**; a corrected file is a new numbered return that names the one it replaces (`--supersedes`). A table that is not UTF-8 text, and a link among the originals, are refused before anything is filed. The table is checked; exits 0 for `OK` and `OK WITH FLAGS`, 3 for `FAILED RUN`, 1 for `NOT ACCEPTED`, and the files are filed whatever the verdict |
| `murmurent loop memo accept <memo> [--close-failed \| --admit-despite-failure] [--reason T]` | **Terminal.** A designated member who did not do the work signs the return: accepted, closed as a failed run (kept out of the primary analysis), or a failed run admitted as a recorded deviation by a second designated member with a written reason |
| `murmurent loop analyze [<loop>] [--with-reading]` | Build the next **context pack**: one numbered folder under `append_only/`, never overwritten, holding the question, the signed design, every memo and return of the cycle with its final state, each admitted table and the first part of each report. `--with-reading` builds a second pack that adds the researchers' reading, after the primary analysis is written. Starts no agent and no model |
| `murmurent loop decide [<loop>] --next\|--repeat\|--stop --reason T [--outcome complete\|failed\|inconclusive]` | **Terminal.** End the cycle: writes and signs `decision.md`, writes a pointer under `decisions/`, sets the notebook's `status`, and opens the next cycle unless stopping. What would stop the next cycle from opening is asked before anything is signed; if the command signs and then stops, running it again opens the cycle and signs nothing twice |
| `murmurent loop status [<loop>] [--json]` | Where each loop stands: cycle, stage, what is signed, who it waits on. Worked out from the records each time |
| `murmurent loop check [<loop>] [--json]` | Check every record against its rules: what is missing, what is unsigned, which signature a later change has undone. Where the data root can be reached, each filed table is checked again against its assay format and compared with what its manifest and its memo's history say. Exits 1 on a problem. Changes nothing |

### Lab notebook

The daily notebook in your vault: notes in `lab-notebook/<date>.md`, the
prompts you gave Claude Code recorded by a hook in `sessions/<date>/`. Full
page: [The lab notebook](lab_notebook.md).

| Command | Effect |
|---|---|
| `murmurent notebook add <text or file> [--project P] [--host H] [--handwritten] [--kind K] [--note T] [--sensitivity S] [--date D] [--dry-run]` | Put a line of text, a photo, a handwritten page, a sound note, a video or a result file into today's entry. Small result files stay in the vault's `attachments/`; images, sound, video and large files go to `append_only/<P>/notebook/<date>/` on the project's data host, never overwritten; the entry keeps the link, a thumbnail or poster frame (none for a protected project), and any transcription or description marked as machine-made |
| `murmurent notebook open <host>:<path> [--no-open]` | Fetch a copy of a file the notebook links to into `~/.murmurent/notebook_cache/` and open it |
| `murmurent notebook split [--dry-run]` | Move pasted prompts (long second-person paragraphs) out of existing entries into `sessions/<date>/pasted.md`; each original kept under `obsolete/`; prints every move; deletes nothing |
| `murmurent notebook report --for <supervisor\|lab\|project:<name>> --since <date> [--until <date>] [--out DIR] [--title T]` | Collect the whole entries whose `audience` admits the reader, refuse restricted and protected ones, write `material.md` + `sources.md` for the scribe and artist, render one self-contained `report.html`, list every entry and file drawn on; sends nothing |

### Inventory

Inventory is served by the **`inventory` MCP server**, not by CLI subcommands. Any agent in CC calls these tools directly:

| Tool | Effect |
|---|---|
| `inventory_list(filter)` | List reagents matching a filter (`low`, `out`, `expired`, `expiring`, `expiring:<days>`, `all`) |
| `inventory_show(name)` | Print frontmatter + body |
| `inventory_provision(plan_path)` | Compute `plan ∩ inventory`; report gaps and expiring lots |
| `inventory_set(name, fields)` *lab_manager* | Update fields; auto-bumps `last_updated` |
| `inventory_add(name, vendor, catalog_no, ...)` *lab_manager* | Create a new reagent file |
| `inventory_order(name)` *lab_manager* | Open an order issue in the lab-management repo |

The `last_updated` field is set by the MCP on every write, by a pre-commit hook for direct edits, and by a GitHub Action on push as a backstop for web-UI edits.

### Squads (subgroups)

| Command | Effect | Authority |
|---|---|---|
| `murmurent squad form --scope <project\|experiment\|sea> --target <name> --lead @<handle> --members <list>` | **Not built yet.** Create a squad with a lead and members | PI for project; project lead for sub-squads |
| `murmurent squad list [--scope <s>] [--member @<h>]` | **Not built yet.** Browse squads | Anyone |
| `murmurent squad describe <name>` | **Not built yet.** Print charter, lead, members, audit | Anyone |
| `murmurent squad invite <name> @<handle>` | **Not built yet.** Propose adding a member | Lead |
| `murmurent squad release <name> @<handle>` | **Not built yet.** Remove a member | Lead |
| `murmurent squad transfer-lead <name> @<new>` | **Not built yet.** Open a lead-transfer issue | PI for project; project lead for sub |
| `murmurent squad dissolve <name>` | **Not built yet.** End the squad | Lead, with PI sign-off for project-level |
| `murmurent squad promote <name> --to <scope>` | **Not built yet.** Upgrade scope (e.g. experiment → project) | PI |

### SEAs

Operational verbs (request → claim → complete; see also Finalisation below):

| Command | Effect |
|---|---|
| `murmurent sea request --to <member-or-squad> --kind <skill\|experiment\|analysis> --description <...>` | File an SEA request |
| `murmurent sea list [--mine] [--incoming] [--outgoing]` | Browse SEAs |
| `murmurent sea claim <id>` | Declare you'll perform an offered SEA |
| `murmurent sea complete <id> --delivery <path>` | Mark operational completion with a delivery artefact |
| `murmurent sea decline <id> --reason <r>` | Refuse with reason |

### Finalisation (analysis stages)

Finalisation works for a SEA today. For an experiment or a project it is planned: `murmurent finalize experiment` and `finalize project` only say so.

| Command | Effect | Authority |
|---|---|---|
| `murmurent sea examine <id>` | Trigger common agents to write their sections of the deliberation document | Squad lead |
| `murmurent sea conclude <id> [--statement <path>]` | Close the deliberation; optionally promote a statement to a finding | Squad lead with squad approvals |
| `murmurent finalize sea <id>` | Umbrella: runs `examine` then `conclude` end-to-end | Squad lead |
| `murmurent sea reopen <id>` | Re-open a concluded deliberation (e.g. when new evidence arrives) | Squad lead |

### Discussions

| Command | Effect | Authority |
|---|---|---|
| `murmurent discuss new --project <p> --topic <t> [--participants <list>]` | **Not built yet.** Scaffold `discussions/<date>_<topic>.md`, open in editor | Any project member |
| `murmurent discuss list [--project <p>] [--open]` | **Not built yet.** Browse discussions; `--open` filters to non-decided | Anyone |
| `murmurent discuss close <id> --outcome <decided\|open\|blocked\|tabled> [--decision <text>]` | **Not built yet.** Set the outcome on a discussion | Project lead (for `decided`) |

### Teach (protocols and skills)

| Command | Effect | Authority |
|---|---|---|
| `murmurent teach protocol --name <n> [--scope project\|group\|center] [--from-experiment <p> <e>]` | **Not built yet.** Scaffold a protocol; `--from-experiment` extracts a draft from a notebook entry | Author at project scope; group lead promotes to group; PI to centre |
| `murmurent teach skill --name <n> [--scope group\|center]` | **Not built yet.** Scaffold a Claude Code skill | Group lead at group scope; PI at centre |
| `murmurent teach promote <name> --to <wider-scope>` | **Not built yet.** Move a protocol or skill to a wider scope | Group lead / PI |

### Freeze

| Command | Effect | Authority |
|---|---|---|
| `murmurent freeze create <project> --purpose <text> [--include-raw]` | **Not built yet.** Compute manifest, create tag, encrypt bundle. Tag created only after PI approves the manifest PR. | Project lead initiates; PI approves |
| `murmurent freeze list <project>` | **Not built yet.** List past freezes with their purposes and dates | Anyone with project access |
| `murmurent freeze restore <project> <tag> [--to <path>]` | **Not built yet.** Extract a freeze into a temp location for inspection (read-only; never modifies the live project) | Anyone with project access |

### Sensitivity and compliance

| Command | Effect | Authority |
|---|---|---|
| `murmurent project sensitivity <project> [--set <standard\|restricted\|protected>]` | Read or change the tier in an older project's `CHARTER.md`. It does not change the project's record, which is what the patient-data check reads: see [A folder holds patient data](install_special_cases.md#a-folder-holds-patient-data) | Nothing enforces who may run it, or asks for approval, including when the tier is lowered |
| `murmurent compliance status [--project <p>]` | **Not built yet.** Show your compliance state per project (required + elected controls; missing items in red) | Member |
| `murmurent compliance certify <cert-name> --expires <date>` | **Not built yet.** Record a certification (e.g. TCPS 2) on your member profile | Member; PI verifies |
| `murmurent audit verify <repo>` | **Not built yet.** Walk the audit chain, verify signatures and tamper-evident hash chain | Anyone with repo access |
| `murmurent secret rotate <scope> <name>` | **Not built yet.** Rotate and re-encrypt a secret (`personal`, `group`, or `project` scope) | Scope-appropriate authority |
| `murmurent breach <project> --description <text>` | **Not built yet.** Open a breach incident in the lab-management repo; notify PI; start the PHIPA 24-hour clock; draft the IPC notification | Any project member |

### Project questions

| Command | Effect |
|---|---|
| `murmurent project question new --question … --poser … --title … --candidate-key … --criteria …` | Pose a question for a project |
| `murmurent project question offer <question.md> --contribution <slug>` | Attach a contribution to a question |
| `murmurent project question validate <question.md>` | Check every attached contribution reports on the question's candidate key |
| `murmurent project question show <question.md>` | Print the question, its criteria and its contributions |
| `murmurent project question prepare-run <question.md>` | Gather everything the judge needs into one run package |
| `murmurent project question freeze-run <question.md> --result <file>` | Keep a permanent record of a run and the judge's result |

The full workflow is in [Assembling a question](assembling_a_question.md).

### Long jobs

| Command | Effect |
|---|---|
| `murmurent run [options] -- <command>` | Start a long job inside tmux (so a dropped connection does not stop it) at priority `nice 19`, with thread limits set and cores and GPUs chosen from the lab's rules and the server's load. Writes a job card under `~/.murmurent/runs/` and posts one line to the project's Slack channel when the job finishes, fails or stalls (never the command or a file path) |
| `murmurent run --cores N --gpus N --memory 64G` | Ask for cores, GPUs and memory. Requests above the lab's allowance are capped or refused, and the reply says why |
| `murmurent run --out <folder> --expect-disk 500G` | Check the output folder's free space, and refuse a job whose stated output would not fit |
| `murmurent run --input <path> [--input <path> ...]` | Record what the job reads, so the space scan can tell later whether its output could be made again |
| `murmurent run --at 22:00` / `--when-load-below 150` / `--wait` | Start later: at a time, once the server is quieter, or as soon as there is room |
| `murmurent run --exception "<reason>" --until <time>` | Go above your allowance after asking in the server channel; recorded on the card |
| `murmurent run --session <name>` | Put the job in a new window of an existing tmux session |
| `murmurent run --no-notify` / `--dry-run` | No Slack line / show what would be chosen and start nothing |
| `murmurent jobs [--all]` | What is running, waiting and recently ended, with estimates |
| `murmurent jobs show <id or name>` | Everything recorded about one job |
| `murmurent jobs stop <id or name>` | Stop a job: asked to end cleanly, then by force 30 seconds later |
| `murmurent jobs policy [--init]` | The lab's rules in force; `--init` creates `policy/millwright.yaml` from the template if the lab has none |
| `murmurent etiquette check [--notify]` | Lab members running above nice 19, over their cores or GPUs | Reports only unless `--notify`: a direct message, then the lab channel, then the PI. Never reads command lines or changes jobs |
| `murmurent etiquette schedule --install [--notify] [--at 11:00]` / `--remove` | Run the check every weekday under your account | Recorded in `policy/scheduled_jobs.md` |
| `murmurent jobs restart <id or name> [--wait]` | Run a job again from its card |
| `murmurent jobs policy` | The lab's rules in force (from `<lab-mgmt>/policy/millwright.yaml`) and where they came from |

The full guide is [Running long jobs](run_launcher.md).

### The shared issue queue

Issues a project member marked ready, taken one at a time by a member's own
Claude Code session in a separate copy of the repository, and returned as a
draft pull request for a different person to review. Guide:
[`issue_queue.md`](issue_queue.md).

| Command | What it does |
|---|---|
| `murmurent queue status [path]` | `RUN` or `STOP` with every reason; exit 0 and 1. `RUN` needs `queue: on` in `.murmurent.yaml` on the default branch on GitHub, a rule on that branch that requires a pull request with an approving review, sensitivity `standard` across the marker and every project that lists the repository, and `gh` signed in with write permission. |
| `murmurent queue on` / `off` | Write the switch into `.murmurent.yaml`, keeping its comments; `on` also creates the four labels. Takes effect once merged into the default branch. |
| `murmurent queue list [--json]` | Ready, claimed (until when), needs review, needs a person, and not ready. An issue with no valid stamp is shown by number and reason only. Finds labelled issues, issues with a queue comment in the last 30 days, and issues this computer picked. Reads only. |
| `murmurent queue ready <issue>... [--long]` | Show each issue's title and text as a session would be given them, with what the website hides and every link, ask, and stamp what was shown. Terminal only; an edit to the issue undoes the stamp. |
| `murmurent queue show <issue> [--json]` | One issue's place in the queue, and its record and report if this computer picked it. |
| `murmurent queue pick <issue> [--lease 4h]` | Claim the issue (four hours unless set, at most 24), make a worktree at `.claude/worktrees/issue-<n>` on branch `queue/issue-<n>`, and print the task. |
| `murmurent queue renew <issue> [--lease 4h]` / `release <issue>` | Hold the issue longer, or give it back at once. |
| `murmurent queue submit <issue> [--tests "..."] [--unsure "..."] [--yes-names]` | Read the claim again, check every commit on the branch, show the names and addresses the commits carry and wait for a yes (asked at the terminal, or given with `--yes-names`; with neither it stops), push the commit that was checked, open a draft pull request, post the report. A branch the check stops is not pushed; exit 1. Safe to run again. |
| `murmurent queue submit <issue> --needs-person "..."` / `--failed "..."` | End the run with a question or a reason. Nothing is pushed. |
| `murmurent queue submit <issue> --dry-run` / `--json` | Show what would be pushed and posted and change nothing / print the report's fields. |
| `murmurent queue clean <issue> [--discard]` | Remove the issue's worktree and local branch. Refuses to lose work that exists nowhere else unless `--discard`. |

### Funding search (the Prospector)

The deterministic half of the [prospector](agents.md#prospector). Guide:
[`prospect.md`](prospect.md).

| Command | What it does |
|---|---|
| `murmurent prospect profile new <name> --who student\|postdoc\|early_pi\|pi --field "..." [--terms a,b] [--citizenship ...] [--horizon-months 12]` | Record who is asking; nothing leaves the machine. `show`, `list`. |
| `murmurent prospect registry [--tier t] [--feeds]` | The funder registry (`docs/funders.md`) as data, with the institution's tier from the pack's `funding.yaml`. |
| `murmurent prospect check [--tier t]` | One honest GET per listing page; flags entries whose Loads column no longer matches. Exit 1 when any does. |
| `murmurent prospect internal-deadline <YYYY-MM-DD> [--kind tri_agency]` | The institution's internal deadline from the research office's rule, in working days over the pack's holidays; `Unknown` without a rule. |
| `murmurent prospect feeds [--post] [--dry-run]` | Poll the funders' feeds and CIHR's ResearchNet table; report what is new since the last run; `--post` routes it like `murmurent project note`. |
| `murmurent prospect report rows.yaml [--out dir] [--slug s]` | Render the agent's rows as a self-contained HTML page and a calendar file of the deadlines. |

### The lookout

Whether the [lookout](agents.md#lookout) runs in a repository, and the
repository's own watch list. Guide: [`lookout.md`](lookout.md).

| Command | What it does |
|---|---|
| `murmurent lookout status [path]` | `RUN <job>`, `STOP <job>: <reason>` or `WAIT <job>: <reason>` (on, but its list is not approved yet), with why; exit 0, 1 and 3. Jobs: `dev` (murmurent_dev, which declares it in its `.murmurent.yaml`; on; its list is `docs/watch.md`) and `watch` (any other repository; on unless turned off; its list is its own `lookout_watch.md`). |
| `murmurent lookout on` / `off [path]` | Turn it on or off for this repository (`lookout:` in `.murmurent.yaml`). |
| `murmurent lookout list [path]` | Check the repository's `lookout_watch.md` and show what a run would read, with any problem; exit 1 when it is not ready. `--template` prints a blank one. |
| `murmurent lookout sources [path]` | Print what a run may read, one per line (`about`, `page`, `video` or `search`, tab-separated). Only from an approved list in a repository where the lookout runs; otherwise nothing, and exit 1. `--videos` prints the channels in the form `scripts/lookout_videos.py` reads. |
| `murmurent lookout approve [path]` | Show every page, channel and search and ask; then stamp the list as approved. Terminal only. |
| `murmurent config lookout [on\|off]` | Show, or turn on or off, for every repository on this computer; off wins. |
| `murmurent config install-guard [on\|off]` | Show, or turn on or off, the check before an agent installs a Python package on this computer. On unless turned off. Guide: [`install_guard.md`](install_guard.md). |
| `murmurent lookout report where` | Say whether the next report will be a GitHub discussion or an issue, with the address. |
| `murmurent lookout report post --title T --body-file F` | File a report and print its address. |
| `murmurent lookout report list [--limit N]` / `view <url>` | The newest reports first, or one report with its comments. |
| `murmurent lookout report comment <url> --body-file F` | Add a comment to a report. |
| `murmurent lookout report move-issues [--dry-run]` | Copy each open issue labelled `lookout` into a discussion, then close the issue with the new address. |

### The Bookworm's literature watch

Whether the [Bookworm](agents.md#bookworm) watches the literature for a
repository's goals, and the profile a run searches with. Guide:
[`bookworm_watch.md`](bookworm_watch.md). These were `murmurent lookout
profile`, `searches` and `approve` until December 2026.

| Command | What it does |
|---|---|
| `murmurent bookworm watch status [path]` | `RUN watch`, `STOP watch: <reason>` or `WAIT watch: <reason>` (on, but its searches are not approved yet), with why and the state of the profile; exit 0, 1 and 3. |
| `murmurent bookworm watch save-report [path] [--file F]` | Keep a watch report on this computer (from `--file` or standard input), where the dashboard shows it. For a timed run in a public repository, which files no issue. |
| `murmurent bookworm watch on` / `off [path]` | Turn it on or off for this repository (`bookworm_watch:` in `.murmurent.yaml`). On unless turned off. |
| `murmurent config bookworm-watch [on\|off]` | Show, or turn on or off, for every repository on this computer; off wins. |
| `murmurent bookworm watch profile [path] [--template]` | List the profile's goals and the searches a run may send, and what is wrong with it; exit 1 when it is not ready. `--template` prints a blank `bookworm_watch.md`. |
| `murmurent bookworm watch searches [path]` | The searches a run may send, as `goal<TAB>search`, only from a ready, approved profile and only where the watch is on; nothing and exit 1 otherwise. The Bookworm searches with this output only. |
| `murmurent bookworm watch approve [path]` | In a terminal: shows every search and where it is sent, asks, then stamps your handle, the date and a fingerprint of the searches. Editing a search afterwards undoes the approval. |

### Clusters

Send work to a Slurm cluster and bring the results back. Guide:
[`cluster.md`](cluster.md). Clusters are described in `policy/clusters.yaml`
of the lab records repository (`templates/clusters.yaml` is an example).

| Command | What it does |
|---|---|
| `murmurent cluster list` | The clusters the lab names, and whether you have recorded a login. |
| `murmurent cluster add <cluster> --ssh-host <login>@<address>` | Record your own login for a cluster (in your `hosts.yaml`). |
| `murmurent cluster test [--cluster c]` | Log in and check that you may charge the lab's account. |
| `murmurent cluster policy [--cluster c]` | The cluster's settings: account, partitions, storage tiers, polling. |
| `murmurent cluster submit [--name n] [--cores N] [--gpus N] [--memory 32G] [--time 2h] [--out dir] [--output-tier append_only\|modifiable] -- <command>` | Copy this folder to the cluster, run the command as a job, start a watcher. Results come back to the experiment's output folder in its tier. |
| `murmurent cluster status [<id>]` | Where a job stands (asks the scheduler), or every cluster job. |
| `murmurent cluster jobs [--all]` | Every cluster job, newest last. The same as `cluster status` with no job named; `--all` includes jobs that ended long ago. |
| `murmurent cluster watch <id> [--once]` | Poll until the job ends; then copy results back and post to Slack. |
| `murmurent cluster cancel <id>` | Ask the scheduler to stop a job. |
| `murmurent cluster fetch <id> [--to dir]` | Copy a job's results and log back here (never overwrites). |
| `murmurent cluster push <local> <remote>` | Copy a file or folder to the cluster; `{scratch}`, `{project}`, `{home}` work in the path. |
| `murmurent cluster pull <remote> <local> [--overwrite]` | Copy from the cluster; `--overwrite` is refused under the governed data folders. |
| `murmurent cluster usage [--cluster c]` | Your storage on each tier, with what each is for, and your jobs. |
| `murmurent cluster scan [--days 30]` | For the PI: nodes, queue, use per member, idle members, fair share, group storage. Report only. |

### Machines

The machines you can reach, their load and their storage, in one table. Guide:
[`machines.md`](machines.md). Machines are declared in `policy/machines.yaml`
of the lab records repository (`templates/machines.yaml` is an example); a
cluster is one kind of machine and keeps its facts in `policy/clusters.yaml`.

| Command | What it does |
|---|---|
| `murmurent machines [--json] [--no-check]` | One row per declared machine: kind, your login or the setup hint, reachable or not, last checked. |
| `murmurent machine add <name> --ssh-host <login>@<address>` | Record your own login for a machine (in your `hosts.yaml`). `murmurent cluster add` is the same. |
| | A machine declared `via` another is probed from there; it needs that machine set up as well. |
| `murmurent machines load [--json]` | Every set-up machine at once: cores busy of total, GPUs busy of total, jobs or sessions, who. |
| `murmurent machines usage [--json]` | Every storage tier on every set-up machine: space and files used of quota, which tier is nearest its limit. |
| `/murmurent-machines [load\|usage\|status]` | In a Claude Code session: run the matching command and show the table verbatim. |

### Harnesses

The programs that can run murmurent's agents (Claude Code, Google
Antigravity and OpenCode). No harness is required. Guide: [`antigravity_harness.md`](antigravity_harness.md); plan:
[`harnesses_plan.md`](harnesses_plan.md). A lab may change a harness's place
or models in `policy/harnesses.yaml` of its records repository.

| Command | What it does |
|---|---|
| `murmurent harness [list] [--json]` | One row per harness: where its model runs (its place), whether its hooks can refuse a call, its headless command, and whether the commons are installed into it on this machine, with what is missing. Read-only. |
| `murmurent harness enable <name>` / `disable <name>` | Record that this machine uses, or no longer uses, a harness (`harnesses:` in `~/.murmurent/machine.yaml`). `disable` uninstalls nothing. A harness the lab has not enabled is refused. |
| `murmurent route [<kind>] [--project <name>] [--command <prompt>] [--json]` | The lab's routing table (`policy/models.yaml`): which harness, model and place take a kind of task, for which sensitivity tiers. With a kind: the row, refused when the project's tier is not allowed at that place. `--command` also prints the headless command line the harness would run, not run. Without a kind: every route. |
| `murmurent sessions [--since <date>] [--all] [--json]` | One row per session across every harness on this machine: start, end, harness, model, place, project, tool calls, refusals. From each harness's own transcripts and the audit log. A harness whose transcripts cannot be read gets a row saying so. Read-only. |
| `murmurent harness smoke [<name>]` | Feed the recorded hook payloads of a harness (`templates/hook_payloads/`) through the governance hooks in a scratch data root and check every decision. Exit 1 on a disagreement. |
| `murmurent security acl-check [<data-root>]` | What the mode bits of `immutable/` and `append_only/` say: owner, group, mode, set-gid and sticky bits, in words. Read-only, prescribes nothing: on a network mount the storage array's own rules decide, and a change is a request to its administrators. `--json`. |
| `murmurent install --harness <name> [--dry-run] [--all-skills]` | Render the commons into that harness (repeatable) and record the choice. `--dry-run` says what would be written. `--all-skills` also links the skills meant to be typed by a person, which Antigravity cannot keep from the model. A plain `murmurent install` acts on the chosen harnesses, or on every allowed one it finds. |
| `murmurent install --harness opencode --model-socket <path>` | Also set OpenCode's model: the one a lab server offers at that Unix socket (a file on this machine that programs connect through). Asks the server which model it serves, sets up the connector, and remembers the socket for later installs. `--model-url <http://...>` is for a model server with a web address on this computer. Standard and restricted work only |
| `murmurent install --harness opencode --model-socket <path> --model-socket <path>` | For a lab server that offers each model at its own socket: give every socket. OpenCode then lists every model and opens with the first socket's; choose another inside OpenCode or with `opencode --model lab/<name>`. One connector passes each request to the socket of the model it names. See [`harnesses.md`](harnesses.md), "Several models on one lab server". |
| `murmurent install --harness opencode --short-rules` | Give OpenCode only the short set of rules, for a small model that follows a few rules more reliably than many. The set is the list a person keeps in `rules/short/keep.yaml`. The choice is remembered on this machine; `--full-rules` gives every rule again. See [`harnesses.md`](harnesses.md), "A shorter set of rules for a small model". |

### Papers and theses

A paper as a queryable package, and a thesis composed of them; see
[`paper_package.md`](paper_package.md).

| Command | What it does |
|---|---|
| `murmurent paper init <dir> --title ... [--author ...] [--lab ...]` | Scaffold a paper package: `paper.yaml`, `main.tex`, `CLAUDE.md`, `queries/`, marker. Never overwrites. |
| `murmurent paper check [<dir>] [--strict]` | Every claim has its code, data and figure; exits 1 on an error (or a warning with `--strict`). |
| `murmurent paper build [<dir>] [--pdf]` | Write `build/claim_map.md`; with `--pdf`, run latexmk on the source. |
| `murmurent thesis init <dir> --title ... [--candidate ...]` | Scaffold a thesis package with SGPS front matter and chapter stubs. |
| `murmurent thesis adopt <thesis.tex> <dir> [--title ...] [--candidate ...]` | Turn one monolithic thesis `.tex` into a package: preamble kept, SGPS front matter and chapters split, a draft claim per figure, figures and `.bib` files copied. The source folder is not changed. |
| `murmurent thesis check [<dir>] [--strict]` | Check the thesis and every paper package in it: front matter and its word limits, chapter order, permissions, sensitivity. |
| `murmurent thesis build [<dir>] [--pdf]` | Assemble `build/main.tex` in the SGPS order and `build/claim_map.md` for every chapter. |
| `murmurent thesis talk [<dir>] [--minutes 20] [--pdf]` | Draft the defence talk: `build/talk_plan.md` (timed, one slide per claim) and `build/talk.tex` (Beamer). |
| `murmurent thesis paperwork [<dir>]` | Write `build/paperwork.md`: the submission checklist from the institution pack's `thesis_examination` procedure (the built-in SGPS seed when no pack is found), deadlines from the defence date, board, forms, Veritas and final-submission steps. |

### The institution pack

Dated, sourced facts about the institution that the clerk answers from; see
[`institution_pack.md`](institution_pack.md). The pack is chosen by `--pack`,
else `$MURMURENT_INSTITUTION_PACK`, else the centre's `unique_name` under
`institution/`.

| Command | What it does |
|---|---|
| `murmurent institution init <unique_name> --name ... --domain ... [--seed-thesis]` | Scaffold a pack; `--seed-thesis` writes `procedures/thesis_examination.yaml` from the seed built into murmurent. Never overwrites. |
| `murmurent institution validate [--pack P]` | Every fact has `source` and `date_read`, every source is inside the pack's domains, dates parse; lists stale facts. Exits 1 on an error. |
| `murmurent institution show <office\|procedure\|holiday\|term\|deadline\|course\|letterhead\|packs> [key]` | One thing from the pack with its source, date and age note; `Unknown` with the nearest facts when absent. |
| `murmurent institution recall <question>` | What the pack already holds on a question, best match first. |
| `murmurent institution lookup <question> [--max-pages N]` | Look for pages on the institution's own site that mention the question, without a web search. |
| `murmurent institution learn <question> --answer A --source URL [--evidence E]` | Remember a fact read on one of the institution's pages. The page is fetched and must state it. `--office`, `--title` and `--email` record an office holder instead. |
| `murmurent institution learn-rule <policy> --id I --says TEXT --source URL` | Remember a rule, quoted as the page words it. |
| `murmurent institution verify <key>` | Re-read one remembered fact from its page now, and renew its date if the page still says so. |
| `murmurent institution review <file> [--level undergraduate\|graduate] [--term T] [--html OUT] [--markdown]` | A whole course outline: the term day by day (every date with the outline's events, the pack's holidays and deadlines, and the cutoffs the rules imply), then every policy for the level, the schedule against the pack's holidays and non-instructional days, the grade weights, what is unclear. Writes an HTML report (default `outputs/clerk/<name>_review.html`); exits 1 on a `Fix`. |
| `murmurent institution check <file> [--pack P]` | Office holders, emails, postal codes, colours and fonts in a document against the pack. `Correct / Fix / Unknown` per finding; exits 1 on a `Fix`. |
| `murmurent institution date <YYYY-MM-DD> --days N [--pack P]` | N working days before (negative) or after the date, skipping weekends and the pack's holidays; says which holidays it skipped. `--days 0` moves a holiday to the next working day. |
| `murmurent institution walk <procedure> [--anchor DATE] [--variant doctoral] [--done 1,2] [--next]` | The steps with their forms and deadlines counted from the anchor date. |
| `murmurent institution fetch-course <SUBJECT> <number> [--apply]` | Run the pack's course fetch rule for one course; `--apply` caches it in `courses.yaml`. |
| `murmurent institution refresh [--apply] [--kind office ...]` | Re-read every fact from its source, inside the pack's domains only, and report confirmed, changed and unreachable facts with their dates. Dry run; `--apply` stamps today's date on confirmed facts and refreshes the course cache. A changed fact is reported, not rewritten. |

### Space

| Command | Effect |
|---|---|
| `murmurent space scan [project] [--no-checksums]` | Look through one project's repositories and data folders and list what could be deleted, compressed, moved or asked about, most pressing first. Reads sizes, dates, owners and names; changes nothing. The table is kept in `~/.murmurent/space/`, readable by you only |
| `murmurent space show [project] [--category C] [--owner O] [--min-size 10G] [--all]` | The table from the last scan: emergencies, the top three, then every row waiting for a decision |
| `murmurent space rows [--project P] [--category C] [--suggestion S] [--owner O] [--min-size 10G] [--limit N] [--offset N] [--json]` | Rows waiting for a decision, largest first, a page at a time |
| `murmurent space decide <row> keep\|delete\|mothball\|compress\|move\|undo [--note …]` | Record your decision on one row. Nothing is carried out; see `carry-out` |
| `murmurent space carry-out [project] [--row N] [--to <place>] [--apply]` | Carry out mothball, compress and move decisions: copy, check the copy against fingerprints of the original, and log it. Shows the plan unless `--apply` is given. Never removes an original |
| `murmurent space removable [project]` | Originals a person may now remove: those whose copy was checked, and rows decided `delete`. Projects with a keep-until date in the future are listed as held. Removes nothing |
| `murmurent space gaps [project]` | Cases the lab's procedures do not cover, each with an example |
| `murmurent space scan-lab [--notify]` | (PI, on the server) Scan every project's data folders and the folders no project claims; write the lab report; with `--notify`, send the PI a Slack summary without file names |
| `murmurent space lab [--host <server>] [--json]` | The lab's last report: emergencies, what to look at first, every project. With `--host`, fetch it from the server over SSH |
| `murmurent space layout [--json]` | Compare the lab's data root with the lab folder protocol and list what does not follow it: folders not in the protocol, folders being phased out, loose files, and subfolders named after no project or person. Reads folder names only and moves nothing; see [The lab folder protocol](lab_folders.md) |
| `murmurent space schedule [--install\|--remove] [--day sun --at 02:00]` | Show, set up or remove the weekly lab scan (a systemd user timer); recorded in the lab records repository |

The full guide is [Tidying a project's space](space_table.md).

### Dashboard

| Command | Effect |
|---|---|
| `murmurent dashboard --hifi` | Start the dashboard on this machine and print the address to open in your browser |
| `murmurent dashboard --stop [--port N]` | Stop the dashboard running on this machine | For one started in the background by the dashboard icon; closing the browser window does not stop it. The top bar's **⏻ stop dashboard** button does the same |
| `murmurent dashboard --pi` | With `--snapshot` or `--outstanding`, the PI view (refused if you are not the PI); adds reminders escalated from members |
| `murmurent dashboard --snapshot` | Print the latest markdown snapshot from the lab-management repo |
| `murmurent dashboard --outstanding` | Print only the Outstanding analysis panel (terminal-friendly summary) |
| `murmurent dashboard --tunnel you@host` | Open an SSH tunnel to `you@host` and forward its dashboard to `http://localhost:8770` on this machine. A literal `you@host` or `~/.ssh/config` alias works directly — no registration needed (a name in `hosts.yaml` is honoured as an optional fallback). See [Remote dashboard access](remote_dashboard.md) |
| `murmurent dashboard --tunnel you@host --tunnel-port 8771` | Same, but forward to local port 8771, so a second tunnelled dashboard can run alongside the first |

### Onboarding

| Command | Effect |
|---|---|
| `murmurent onboard <group> --profile <profile>` | **Not built yet.** One-shot setup for a new member: clone Murmurent, install agents per profile, configure MCP, generate age key, push key + member profile via PR |
| `murmurent doctor` | Check the local install and print the one command that fixes each problem: Python version, whether `pip`/`python` on PATH match the interpreter murmurent runs under, agent/rule/skill links into the commons (including dangling ones), registered hooks and their interpreter, the guards for commands a skill runs as it loads (`skill commands`), the permission rules that protect Murmurent's secrets, whether a clone's `origin` can still `git pull`, whether the Murmurent Dashboard icon exists, and whether this machine has the lab's records repository or, if not, whether your GitHub account can get it (invitation waiting, expired, never sent, or `gh` signed in as another account). Exit 0 = healthy (warnings allowed), 1 = something failed |
| `murmurent offboard --member @<handle>` *PI* | **Not built yet.** Mirror of onboard: revoke roles, release from projects, archive age key, mark profile alumni |

### This machine

| Command | Effect |
|---|---|
| `murmurent setup` | Link the commons (agents, rules, skills) into `~/.claude/`. The same job as `scripts/setup.sh` |
| `murmurent host add <name> --ssh-host <alias> [--remote-user U] [--project-root P] [--scan-dir D]` | Register another machine you reach over SSH, by its alias in `~/.ssh/config` |
| `murmurent host list` / `test <name>` / `remove <name>` | List the registered machines; check SSH, murmurent, the data root and `gh` on one; drop one (`local` cannot be removed) |
| `murmurent data migrate [--root R] [--dry-run]` | Rename an older data root's `raw/` to `immutable/` and `refined/` to `append_only/` |
| `murmurent reconcile [--apply] [--slack-body]` | Report where murmurent's records and the disk disagree; `--apply` repairs what it can. See [Drift detection](reconcile.md) |

### Harnesses, routes and sessions

A **harness** is the program that lets a model read files, run commands and
call tools: Claude Code, Antigravity, and others. Guide:
[Which agent works where](harnesses.md).

| Command | Effect |
|---|---|
| `murmurent harness list [--json]` | One row per harness murmurent knows: where it runs, whether its hooks can refuse a call, its command for running without a person, and whether it is installed here. `murmurent harnesses` is the same command |
| `murmurent harness map [--json] [--no-check]` | For each machine you can reach: the harnesses found on it, the models each can use, where each model runs, and the tiers the lab's routing table allows. Chooses nothing. A machine with no harness is shown as compute only. `--no-check` shows the last answer without reaching out |
| `murmurent harness enable <name>` / `disable <name>` | Record in `~/.murmurent/machine.yaml` that this machine uses, or no longer uses, a harness. Nothing is installed or removed |
| `murmurent harness smoke [name]` | Feed recorded calls from that harness through the data guards in a scratch data root and check each decision; exit 1 when one disagrees |
| `murmurent harness model [WORDS...]` | Choose which lab model OpenCode opens with, from a few words of its name (`murmurent harness model use muse glimmer`). Nothing changes unless exactly one model fits. With no words, list the models. |
| `murmurent harness bridge [status\|start\|stop]` | The connector between OpenCode and a lab server's model: say whether it is running, where it listens and which model answers; start it; or stop it. OpenCode starts it by itself. Set up by `murmurent install --harness opencode --model-socket <path>` |
| `murmurent route [kind] [--project P] [--command PROMPT] [--json]` | Which harness, model and place take a kind of task, from the lab's routing table and the project's sensitivity. Without a kind, every route the lab has declared. `--command` prints the command line that would run, without running it |
| `murmurent routes [--project P] [--json]` | Which of the lab's routes you can use from here now, and why not: the work's sensitivity, what is installed, and whether the model answers |
| `murmurent ask --route KIND [--file PATH ...] [--project P] [--timeout MIN] [--full] "<question>"` | Put one question to another model and save the answer in `~/.murmurent/asks/`. Sends the question and the named files only; the other model may read them and do nothing else. It waits 30 minutes, or 120 for a model on this PC with no graphics card it can use. See [Asking another model one question](harnesses.md#asking-another-model-one-question) |
| `murmurent local-model setup [--file <model.gguf>] [--inkling] [--yes]` / `open [FOLDER]` / `status` / `stop` | A model on this computer. `setup` alone installs what is needed, downloads Inkling 2 Mini, checks it and makes the icon ([guide](which_model.md)); `--file` uses a model file you have. Then: open OpenCode with it; see whether it runs; stop one a crash left behind |
| `murmurent sessions [--since YYYY-MM-DD] [--all] [--json]` | One row per session across every harness on this machine, since yesterday unless you say otherwise |

### Your vault

Guide: [Setting up your vault](vault-setup.md).

| Command | Effect |
|---|---|
| `murmurent vault init [--path DIR] [--adopt] [--dry-run]` | Create your personal vault and its private GitHub repository, or adopt an Obsidian vault you already have. `--dry-run` shows what would be sent to GitHub and changes nothing |
| `murmurent vault sync` | Send this machine's notes to GitHub and bring in those from your other machines. Notes marked protected or restricted stay here. Also happens by itself |
| `murmurent vault info` | Where the vault is on this machine, and how recent its copy is |

### The Oracle

Guide: [The Oracle](oracle-workflow.md).

| Command | Effect |
|---|---|
| `murmurent oracle path` | Print where your personal Oracle is on this machine |
| `murmurent oracle doctor` | Check that murmurent can read your Obsidian vault; names the macOS Full Disk Access problem on an iCloud vault |
| `murmurent oracle review [--tier personal\|lab\|both] [--older-than DAYS] [--out FILE]` | List entries worth a second look: schema problems, likely duplicates, links that point at nothing, old entries nobody has revisited. Reads only; each finding is a proposal |
| `murmurent oracle vault-drafts` | List the drafts in your vault that are waiting to be published |
| `murmurent oracle publish <slug> [--push] [--dry-run]` | Publish a vault draft to the Lab Oracle. Refuses `restricted` and `protected` entries |
| `murmurent oracle drafts` | List Lab Oracle entries awaiting approval |
| `murmurent oracle approve <slug>` / `decline <slug> --reason R` *PI* | Promote a draft to published, or decline it with a reason |
| `murmurent slack mirror --channel <name> [--date D]` | Copy one channel's messages for one day (yesterday by default) into the lab records repository's `slack/` folder |
| `murmurent slack distil --channel <name> [--date D]` | Turn one mirrored day into Oracle drafts |

### Security

Guides: [Security Guard and Millwright](guardians.md) and the
[Security dashboard](security-dashboard.md).

| Command | Effect |
|---|---|
| `murmurent security audit-me [--json]` | Run the personal security audit on this machine |
| `murmurent security scan --host <name> [--json]` | Run the scanner on a registered machine, with your own permissions |
| `murmurent security secrets-scan [paths] [--staged\|--tracked\|--history] [--strict]` | Search file contents for secrets: what is staged by default, or every tracked file, or the history. Exit 2 when it finds one that blocks a push |
| `murmurent security acl-check [data_root]` | Report what the file system itself enforces on `immutable/` and `append_only/` |
| `murmurent security project-access [--json]` *lead or PI* | Check that every project member can read and write the project's data folders and repositories on a shared server |

### Keyring

Shares a centre's secrets across one person's machines. Guide:
[Keyring](keyring.md).

| Command | Effect |
|---|---|
| `murmurent keyring init` | Create this machine's keyring identity and print its public recipient |
| `murmurent keyring authorize <recipient> --label <name> --role mayor\|server [--push]` | Add a machine to the roster and lock the secrets again so it can open the ones its role allows |
| `murmurent keyring revoke <label>` | Remove a machine from the roster and lock the secrets again without it |
| `murmurent keyring set-secret <name> --target <path> --consumers <roles> [--file F] [--push]` | Add or update a secret, saying where it unpacks and which roles may open it |
| `murmurent keyring rotate-secret <name>` | Store a new value for an existing secret, after you have regenerated the real one |
| `murmurent keyring sync [--apply] [--no-pull]` | Pull, then unpack every secret this machine may open. Without `--apply` it only shows what it would write |
| `murmurent keyring status` | This machine's identity, what it may open, and the size of the roster |
| `murmurent keyring check` | Test this machine's setup end to end, including that secrets it may not open are refused |
| `murmurent keyring verify` | Check the stored secrets are well formed. Needs no private key, so it runs anywhere |

### Centres (mayor and registrar)

Guides: [What a centre is](centre_overview.md),
[Centre Slack setup](slack_setup.md) and
[Public directory setup](hub_setup.md).

| Command | Effect |
|---|---|
| `murmurent centre-init --name N --institution I [--unique-name U] [--join-email E]` | Create a new centre. Refuses when one already exists |
| `murmurent centre-set KEY=VALUE ...` | Set fields of the centre's profile afterwards, such as the Slack workspace or its invite link |
| `murmurent centre-status` | Print the centre's profile and the number of labs, cores and join requests |
| `murmurent centre-root-keygen [--rotate]` | Create the centre's root signing key, which signs PI cards. `--rotate` replaces it, and every card must then be issued again. See [The centre root key](centre_root_key.md) |
| `murmurent centre-age-keygen` | Create the key pair that join requests sent by email are encrypted to |
| `murmurent centre-hub-publish [--hub-dir D] [--submit]` | Write this centre's row into the public directory. `--submit` publishes it: a push if you own the directory, otherwise a pull request |
| `murmurent centre-slack-smoke [--channel C] [--public] [--keep]` | Check the Slack bot token can create a private channel, before you approve real join requests |
| `murmurent centre-slack-setup [--mayor-email E]` | Create the centre's Slack channels: the private mayor channel and the wiring for broadcasts |
| `murmurent join-request submit --kind lab\|core\|admin\|pi --name N --email E [--pi H]` | File a request to join the centre |
| `murmurent join-request decrypt <file.age>` | Decrypt a join form sent by email and file it as a pending request |
| `murmurent join-request ingest` | Read new join requests from the public directory's issues and file them. Safe to repeat |
| `murmurent join-request list [--state S]` / `show <id>` | List the requests, or show one |
| `murmurent join-request approve <id> [--no-provision]` / `decline <id> --reason R` | Approve a request and create its Slack channel, GitHub repository and file permissions (`--no-provision` records the approval only), or decline it |
| `murmurent onboard-check [group]` | For each newly approved PI who has now joined Slack: add them to their group's channel and send them the onboarding steps. Reports each person once |
| `murmurent centre-project declare --name N --primary-lab L [--member H] [--machine M]` | Declare a project that spans labs |
| `murmurent centre-project list` / `show <name>` / `log <name>` | List the declared projects, show one, or show its history |
| `murmurent centre-project reconcile <name> [--apply]` | Compare a project's declared members with Slack, GitHub and the file system; `--apply` makes the changes |
| `murmurent broadcast send --to everyone\|pis\|leaders\|admin --message M [--apply]` | Send a centre-wide message. Without `--apply` it only shows what it would send |
| `murmurent broadcast recent [--limit N]` | List the most recent broadcasts |
| `murmurent common-sea submit --slug S --name N --kind service\|skill\|routine\|mcp\|dataset` | Add an entry to the centre's catalogue of shared services |
| `murmurent common-sea list` / `show <slug>` / `archive <slug>` | List the catalogue, show one entry, or retire one |

### Cores and contributions

| Command | Effect |
|---|---|
| `murmurent core-calendar-auth --core <core> [--force]` | Connect a core leader's Google Calendar, once |
| `murmurent core-invoice --core <core> --month YYYY-MM [--apply] [--finalised]` | Work out each lab's invoice from a core for a month. Without `--apply` it prints a summary and writes nothing |
| `murmurent core-remind [--core C] [--apply]` | Find service bookings 24 hours and 1 hour away and send reminders. Without `--apply` it only lists them |
| `murmurent contribution contract new` / `validate` | Write, or check, the file that says what a contribution to a project's question must produce |
| `murmurent contribution spec new` / `validate` | Write, or check, a contribution's steps and transitions |

### Verbs (day-to-day)

Note: `provision` is no longer a CLI command; it is a tool on the `inventory` MCP and is called from inside CC by any agent.

| Command | Effect |
|---|---|
| `murmurent push <project> [--message <m>]` | Push current branch as `member/<handle>/<topic>` (direct, no review) |
| `murmurent push <project> --finalize` | Open a PR from the personal branch to `main`; trigger bot + human reviews per path rules |
| `murmurent push <project> --refined <exp>` | Recompute checksums in `$MURMURENT_DATA_ROOT/append_only/<project>/<exp>/`, update notebook `append_only_data` + `checksums`, push to personal branch |
| `murmurent pull <project>` | Fetch latest |
| `murmurent cite check <file>` | Look up every DOI, PMID and arXiv ID in a `.bib`, `.tex` or `.md` file. Reports any that do not exist, name a different paper from the one the bibliography claims, or have been retracted, and exits 1 if there are any. `--json` for agents |
| `murmurent cite fetch <file> [--out ledger.md] [--email] [--resolver]` | For every DOI, PMID and arXiv ID, whether the paper can be read in full and where: Unpaywall, Europe PMC, PubMed Central, the bioRxiv or medRxiv preprint, the publisher's page (a bot check is `BLOCKED`, a paywall `ABSTRACT ONLY`), the library's link (`--resolver`, else `MURMURENT_LIBRARY_RESOLVER`, else the institution pack's `library.yaml`). Writes the reading ledger the bookworm reports from; always exits 0. `--json` for agents |
| `murmurent integrity check <manuscript> [--journal NAME \| --issn ISSN]` | The detective's deterministic checks on a `.tex`, `.md`, `.txt`, `.bib` or `.pdf`: every citation through the registries, every data accession at its archive, the availability wording, leftover language-model phrases, the journal in DOAJ and `docs/journals.md`. Findings in four tiers, `PROVEN / SUSPECTED / NOTED / CLEAN`; exits 1 on a `PROVEN` one. `--json` for the detective. Guide: `docs/integrity.md` |
| `murmurent integrity report <findings.json> [--out page.html] [--pdf-out copy.pdf]` | The manuscript's own text with every finding highlighted where it sits, as a self-contained HTML page; for a PDF, the same as highlight annotations in a copy of the PDF (needs PyMuPDF) |
| `murmurent integrity kept <before> <after> [--json]` | Set a text beside a rewrite of it and list every number, name that holds a digit, citation, link, code span, label and reference that the rewrite lost or added. Reads the two files only. Exits 1 when anything is listed, 2 when a file could not be read. The scribe runs it on every revision. See [`integrity.md`](integrity.md). |
| `murmurent audit run <target>` | **Not built yet.** Invoke `adversary` on a path or PR |
| `murmurent publish <artefact> --to <oracle>` | **Not built yet.** Promote a finding to the group oracle |
| `murmurent request-sea --to <member> --kind <skill\|experiment\|analysis> --description <...>` | **Not built yet.** File an SEA request on the group request board |
| `murmurent review <PR-url>` | **Not built yet.** Open a review session |
| `murmurent capture` | **Not built yet.** Open `inbox/YYYY-MM-DD_HHMM.md` for a quick note |
| `murmurent triage` | **Not built yet.** Run `/process-inbox`-equivalent flow on `inbox/` |

### `murmurent prompt`

Prompts written in Obsidian, sent to Claude Code, and kept
([`docs/lab_notebook.md`](lab_notebook.md)).

| Command | What it does |
|---|---|
| `murmurent prompt new` | Open today's `prompts/<date>.md` in the vault, created with a heading when missing. |
| `murmurent prompt send [--text T] [--file F] [--to APP] [--tmux PANE] [--no-paste] [--project P]` | Copy a prompt to the clipboard, paste it into Claude Code (an app on macOS, or a tmux pane) and record it under `sessions/<date>/sent.md`. With no `--text` or `--file`, the latest block of today's prompts file. |

## Examples

### First-time setup

```bash
murmurent install
murmurent init
murmurent doctor
```

[Install & setup](setup.md) walks through each step, including your membership card.

### Daily flow on a project

```
$ murmurent pull brca_imaging
# work in Claude Code on member/the_pi/qc-batch-3 ...
$ murmurent push brca_imaging --message "add QC for batch 3"
Pushed to member/the_pi/qc-batch-3 (direct; no review).

# later, when ready to merge:
$ murmurent push brca_imaging --finalize
Opened PR #14: member/the_pi/qc-batch-3 → main
```

### Updating append-only data after a run

```
$ murmurent push brca_imaging --refined 3_titration
Recomputed SHA-256 for 5 files in $MURMURENT_DATA_ROOT/append_only/brca_imaging/3_titration/
Updated exp/3_titration/notebook.md (append_only_data, checksums).
Pushed to member/the_pi/3_titration-refined (direct).
```

### Scaffolding a new experiment

```
$ murmurent experiment new --project brca_imaging --name titration
Created exp/3_titration/
  README.md, run_all.py, notebook.md
  pages/, sketches/, data/
  notebook.md frontmatter pre-filled: experiment=3_titration, date=2026-05-06, performer=@the_pi
Created $MURMURENT_DATA_ROOT/immutable/brca_imaging/3_titration/
Created $MURMURENT_DATA_ROOT/append_only/brca_imaging/3_titration/
Opening notebook.md in Obsidian.
```

### Ingesting raw instrument data

```
$ murmurent experiment ingest brca_imaging 3_titration ~/Downloads/scope_export
Copied 12 files to $MURMURENT_DATA_ROOT/immutable/brca_imaging/3_titration/
Computed SHA-256 checksums.
Set $MURMURENT_DATA_ROOT/immutable/brca_imaging/3_titration/ to chmod a-w (read-only).
Updated immutable_data and checksums in exp/3_titration/notebook.md.
```

Running it again on the same folder copies nothing and says so: a file that is
already filed is never replaced. If a file of the same name has changed, it is
refused with a line such as the one below, the other files are still filed,
and the command exits 1:

```
NOT COPIED: 1 files. Nothing already filed was replaced.
  plate.csv: a different file of this name is already filed at
  $MURMURENT_DATA_ROOT/immutable/brca_imaging/3_titration/plate.csv. It was not
  replaced. If this is a new version, give it a new name ending in the next
  number (plate_2.csv) and ingest again.
```

If an ingest is stopped part-way (Ctrl-C, a closed terminal, a full disk), run
it again: files that were finished are left alone and the rest are filed. A
file being copied has a working name that starts with a dot and ends in
`.partial-` and some letters, and gets its real name only once the whole copy
has been checked. If the program was killed, the terminal was closed or the
computer went down mid-copy, such a working file may be left behind. It is not
a filed copy, a later ingest ignores it, and it may be removed.

### Reagent check before tomorrow's experiment

`provision` is no longer a CLI command. From inside CC:

```
> what's missing for tomorrow's titration?

[CC calls inventory_provision via the inventory MCP]
Missing:    anti-CD31      (no stock)
Expired:    4-OHT          (expiry 2026-05-04)
OK:         3 items in stock and within shelf life
```

### Publishing a finding to the lab oracle

Ask the Oracle agent to stage a draft, then:

```bash
murmurent oracle publish abcb1-finding --push
```

### Birth of a project

Create a project on the dashboard: see [Projects within a lab](project_intra.md).
`murmurent project new` is the older command; it makes a project with a
`CHARTER.md` and issues no project cards.

## Open

- Authentication / who-am-I (GitHub auth + lab VM SSH; SSO?).
- Offline mode (lab VM unreachable): which commands degrade gracefully, which fail closed?
- How `murmurent` interacts with Claude Code's own `/install`-style flows.
