# What Murmurent creates

Murmurent creates a small set of git repositories and local files that work
together: some are shared across everyone using Murmurent, some belong to
one lab, and some live only on your own machine. Where the setting
`CLAUDE_CONFIG_DIR` names another folder, the `~/.claude/` items below are in that
folder instead.

| Item | Where it lives | What it holds | Owned by |
|---|---|---|---|
| [`hallettmiket/murmurent`](https://github.com/hallettmiket/murmurent) | GitHub (public) | the commons: agents, rules, hooks, MCP servers, CLI, dashboard, shared across the centre | the centre; everyone clones it |
| [`hallettmiket/murmurent_public`](https://github.com/hallettmiket/murmurent_public) | GitHub (public) | the global directory of institutions running Murmurent, plus registrar contacts for join requests | the centre; public |
| `<your-org>/murmurent_lab_mgmt_<lab>` | GitHub (private) | your lab or core's governance repo: roster, project registry (`cert_projects/`), inventory, the lab oracle (curated shared findings), audit records | the PI; members get read access |
| `<you>/murmurent_vault` | GitHub (private) | your personal vault: `oracle/` (your findings), `lab-notebook/` (daily notes), `murmurent_data/` (reference files: PDFs, spreadsheets), `maps-legends/` (your vault index) | you, alone |
| `~/repos/murmurent` (`~/repos` is your repositories folder unless you chose another; `murmurent config repos-root` shows it) | your machine | the working clone of the commons; `~/.claude/agents` and `~/.claude/rules` symlink into it | you, per machine |
| `~/repos/murmurent_lab_mgmt_<lab>` | your machine | the working clone of your lab's governance repo | you, per machine |
| `~/.claude/agents/`, `~/.claude/rules/`, `~/.claude/skills/` | your machine | symlinks into the commons clone, put there by `scripts/setup.sh` | you, per machine |
| `~/.claude/settings.json` | your machine | registered hooks (raw_guard, protected_paths, data_root_guard, …), permission rules that keep Claude Code's file tools away from Murmurent's secrets | you, per machine |
| `~/.claude.json` | your machine | Claude Code's own file, in which Murmurent registers its four MCP servers (`murmurent-oracle`, `murmurent-data`, `murmurent-core-data`, `murmurent-inventory`) | you, per machine |
| `~/.claude/agent-memory/` | your machine | per-agent working memory | you, per machine |
| `~/.murmurent/machine.yaml` | your machine | this machine's Murmurent configuration | you, per machine |
| `~/.murmurent/model_bridge.json` | your machine | where the connector to a lab server's model listens, and its pass; readable by you alone. Only after `murmurent install --harness opencode --model-socket` | you, per machine |
| `~/.murmurent/asks/` | your machine | the questions you put to other models with `murmurent ask`, with the answers; readable by you alone, safe to delete | you, per machine |
| `~/.murmurent/local_model/` | your machine | the log and state of the model `murmurent local-model` runs on this computer | you, per machine |
| `~/models/` and `~/.murmurent/programs/` | your machine | a model you installed to run on this computer, and the programs that run it (several GB) | you, per machine |
| `~/.murmurent/watch_reports/` | your machine | reports from the Bookworm's and Lookout's watches | you, per machine |
| `~/murmurent_scratch/` | your machine | where the Murmurent Local Model icon starts OpenCode; yours to use | you, per machine |
| `~/.murmurent/eval_box/` | your machine | the image of the sealed box that graded cases run in on Linux; fetched by `murmurent agent eval-box`, safe to delete | you, per machine |
| `~/.murmurent/permission_rules_state.json` | your machine | a note of which permission rules Murmurent added to Claude Code's settings, so that it only ever removes its own | you, per machine |
| `~/.murmurent/keys/` | your machine | your cryptographic identity key material | you, per machine |
| `~/.murmurent/` identity/membership cards | your machine | your signed identity certificate and any lab/core membership cards you've imported | you, per machine |
| `~/.murmurent/lab_info/` | your machine (a registrar's machine, if you run one) | the centre-wide registry: every lab, core, and common SEA in the centre | the registrar |
| `~/.murmurent/agents.log` | your machine | the activity log the dashboard tails | you, per machine |
| your Obsidian personal-vault clone | your machine (or a synced folder, e.g. iCloud) | the working copy of `murmurent_vault`, what you actually read and edit in Obsidian | you |
| `$MURMURENT_DATA_ROOT/immutable/`, `$MURMURENT_DATA_ROOT/append_only/` | the lab server | bulk project data: `immutable/` (read-only source data by convention) and `append_only/` (append-only derived outputs); the legacy names `raw/` and `refined/` and the `MURMURENT_LAB_VM_ROOT` variable remain recognized, and `murmurent data migrate` renames an existing root | the lab; shared by every member |

## Public vs. private, per-machine vs. shared

Two repos are public: `hallettmiket/murmurent` (the commons code, meant to
be read and cloned by anyone) and `hallettmiket/murmurent_public` (the
directory of institutions running Murmurent). Every other GitHub repo above
is private: a lab's governance repo grants read access only to that lab's
members, and a personal vault grants access to no one but its owner.

Everything in your repositories folder, `~/.claude/`, and `~/.murmurent/` lives on a
single machine and gets set up fresh on each machine you use Murmurent from
(see [`setup.md`](setup.md) for per-machine wiring). The GitHub repos are
what carry your Oracle, notebook, and lab knowledge between machines: clone
the same private repos on a second laptop and Murmurent has the same state
available there. The lab server's `$MURMURENT_DATA_ROOT/{immutable,append_only}/`
is shared infrastructure the whole lab points at, rather than something each
machine keeps its own copy of.

This page consolidates what was previously split across
[`setup.md`](setup.md)'s "What Murmurent installs on your machine" section
and [`index.md`](index.md)'s Repositories table.
