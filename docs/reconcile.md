# Reconciliation routine

`murmurent reconcile` compares Murmurent's recorded state to on-disk
reality on **this machine** and reports drift. Repositories on your other
machines are left to a reconcile run there. Default is
dry-run; `--apply` repairs the actionable subset.

Before the detectors run, reconcile fast-forwards the local **lab_mgmt
clone** (`git pull --ff-only`) so the roster and cert-project registry
reflect what the PI last pushed: this is what keeps a member's Lab
Members panel current without clicking its update button. Offline,
diverged, or not-a-git-clone lab_mgmt is a note in the report, never
a failure.

## What counts as drift

| Kind | Severity | Auto-repair? | Repair action |
|---|---|---|---|
| `orphan_installation` | actionable | ✓ | Move `~/.murmurent/installations/<name>.yaml` into `installations/.archive/<name>_<date>.yaml` |
| `orphan_registry` | actionable when every copy of the project's repositories on this machine is gone; a warning when only some are | ✓ (actionable only) | Set `status: archived` + `archived_at: <date>` on the project's record in `cert_projects/` (file preserved, lab history is shared) |
| `missing_marker` | warn | ✗ | The clone has lost its `.murmurent.yaml`. User decides: re-adopt the clone, or remove from Murmurent |
| `unadopted_clone` | info | ✗ | Click Make ready in the Projects and repos panel |
| `lab_mgmt_uncommitted` | warn | ✗ | Review + commit + push lab_mgmt: local-only edits are invisible to the lab (roster writers auto-commit, so this usually means a hand-edit) |
| `lab_mgmt_unpushed` | warn | ✗ | `git -C <lab-mgmt> push`: commits exist locally that members can't pull yet |

On a machine that takes part in the [keyring](keyring.md), reconcile also
compares its shared secrets with the centre's; `--apply` writes the new ones.

## Manual run

```bash
murmurent reconcile                  # dry-run; exit 1 if actionable drift
murmurent reconcile --apply          # repair actionable findings
murmurent reconcile --slack-body     # also print a Slack-formatted summary
```

Exit codes:
- `0`: clean OR everything actionable was applied.
- `1`: actionable drift exists and `--apply` wasn't passed (so
  cron / CI can branch on it).

## Members' profile updates (PI only)

On the PI's machine, reconcile also lists members' profile changes waiting as
issues on the lab management repo, and `murmurent reconcile --apply` applies
them to the roster. See
[How a member's profile edit reaches the roster](lab_mgmt.md#how-a-members-profile-edit-reaches-the-roster-34-187).

## Daily schedule as a scheduled task

The check reads this machine's `~/.murmurent/` and the lab records, and it
runs the `murmurent` command, so it has to run **on the machine that holds
them**, not as a cloud scheduled task (a cloud task runs in a fresh clone on
Anthropic's machines, with none of this). In the Claude desktop app, on that
machine, `/schedule` creates a scheduled task that runs there; choose the
daily cadence, 09:07 America/Toronto, and give it this prompt:

```
Run `murmurent reconcile --slack-body` in the shell and capture the
output. If the exit code is 1 (actionable drift was found in dry-run
mode), post the slack-body block with
`murmurent project note "<the block>"` run from the murmurent
repository, and STOP: do not run --apply. If the exit code is 0 and the
report shows info-only findings (unadopted clones), post a short summary
the same way and stop. Never run --apply without my confirmation.
```

`/schedule list` shows the task. Claude Code 2.1.329 (19 November 2026)
changed how saved scheduled tasks are stored and most saved by earlier
versions need scheduling again, so when the daily note stops arriving,
check the list and create the task again. (Until November 2026 this page
showed a `/routine create` block with a prompt and a schedule field; that
form was never a Claude Code command.)

Why dry-run on the cron and `--apply` is manual: a false positive
that auto-archives an active installation manifest is disruptive and
easily missed. The routine surfaces drift in Slack; you decide whether to run
`murmurent reconcile --apply` from a terminal.

## Recovery from auto-archive

Archived manifests live in `~/.murmurent/installations/.archive/`
with a date suffix. To restore: copy the file back to
`~/.murmurent/installations/<name>.yaml`.

Archived registry entries keep `status: archived` in the
frontmatter. To restore: remove the `status:` and `archived_at:`
lines from the lab_mgmt registry .md file. Commit + push the
lab_mgmt repo so other group members see the restoration.

## See also

- [`src/murmurent/core/reconcile.py`](https://github.com/hallettmiket/murmurent/blob/main/src/murmurent/core/reconcile.py): detection + repair logic.
- [`src/murmurent/commands/reconcile_cmd.py`](https://github.com/hallettmiket/murmurent/blob/main/src/murmurent/commands/reconcile_cmd.py): CLI wrapper + Slack body formatter.
- `tests/test_reconcile.py` (in the development repository): drift-detection contract pins.
