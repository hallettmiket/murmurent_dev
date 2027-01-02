# Inter-group (cross-lab) projects

!!! note "State of play"
    The certificate and enrollment flow below is implemented. The project
    channel lives in the **lead's** Slack workspace, and outside-group members
    are brought in as single-channel guests where the workspace plan and token
    support it. On a free Slack plan (no guest API), murmurent surfaces the
    workspace invite link and records the member as *invite pending — ad hoc*
    rather than failing. Multi-org repository handling (managed mirrors) is
    covered separately.

A project's basics (the definition, the certificate model, and the full
command reference) live on [`project_intra.md`](project_intra.md). This page
covers what's different when project members span labs.

The simplest way to create a project, whether intra- or inter-group, is the
dashboard's **New Project** flow: it walks through the steps below in a form,
and it enforces the shared-workspace requirement for cross-lab projects for
you. The command-line walkthrough here shows what the dashboard does
underneath. See [Firing up the dashboard](dashboard.md).

## An inter-group project (members span labs)

Allie now wants `spatial_atlas` with Carlos, who is in the **Xia lab**, a
different group, a different Slack workspace.

**1. The prerequisite.** She adds `@carlos` to the member list. His key lives
on the Xia lab's roster instead of hers, so the form requires one additional
field, and if she omits it, creation halts:

> project members span multiple groups: the groups must decide on a shared
> Slack workspace before an inter-group project can be created.

This is deliberate: the shared workspace is where the project channel lives
and where certificates are DM'd, so it must exist before the project does.

**2. The groups decide.** By default the project channel lives in the **lead's**
workspace: `slack_workspace` defaults to the group the project lead belongs to,
resolved centre-wide through the registrar. The two PIs may still name a
different registered workspace explicitly; what matters is that the chosen
workspace's bot token is on file. (A dedicated stand-alone workspace works too,
once it's registered as a group with the registrar: `group-slack-setup` refuses
unregistered names.)

```bash
# one-time, on the machine that will provision the project:
murmurent group-slack-setup <workspace>
# token lands at ~/.config/murmurent/groups/<workspace>/slack-token
```

Allie enters the workspace id in the form and the proposal goes through.
(The check re-runs at approval, so it fails closed even if rosters changed
in between.)

**3. Certifying an outside member.** Allie types `@carlos` into the
project's member box and he is on the list at once, marked *no cert*. (She
may type his email address instead. If murmurent knows it, from her roster or
from the Xia lab's records on her machine, it becomes `@carlos`; if not, the
project records an invitation under the address and murmurent drafts the
email for her to send, with the command below, where to send the file, and the
trust root he will need. His handle takes the invitation's place when his
enrollment arrives.)
Carlos's key lives only on the Xia lab's roster, so Allie has none for him
on record. He runs, on his own machine:

```bash
murmurent enroll --project spatial_atlas
```

and DMs Allie the JSON it prints. She pastes it into the window that
opened, or later into the **issue** dialog next to his name
(or runs `murmurent project-add-member @carlos --project spatial_atlas
--enrollment carlos.json`). His card is signed by Allie, chained to *her*
lab's root (anyone in the centre can verify it) and DM'd back through the
shared workspace. Subsequent additions take a single action: his key is now on
record.

When Allie adds him and the shared workspace is connected, Carlos also gets a
direct message with these steps, so she does not have to send them herself.

**3a. Importing the card from another lab.** Carlos's machine has pinned the
Xia lab's root key, not Allie's. The first card he imports from her lab must
therefore name her root, and the message that brings his bundle gives the
exact command:

```bash
murmurent import-card bundle.json --trust-root ed25519:<Allie's key>
```

Without `--trust-root`, `import-card` stops with "no trust root pinned yet
for lab 'allie_lab'" and prints that same command. The key is in the bundle
too, under `pi_card.payload.subject.pubkey`, but a key taken from the file
cannot vouch for the file: Carlos should confirm it with Allie by another
route (a call, a message she sends, her lab's records) before pinning it. He
does this once; every later card from her lab imports with no flag. Members of
Allie's own lab never see this step, because they pinned her key when they
joined the lab.

**3b. What Carlos sees.** On his own dashboard the project is marked
"hosted by" Allie's lab. If his machine holds her lab's records (a read clone
named in the registry) the row is read from them; otherwise it shows the team,
repositories and channel his card carried on the day it was issued, with that
date. He sees nothing else of Allie's lab.

**4. Repos in two places.** This is supported. Each repo in the project
carries its own remote, so the code repo can push to `hallettmiket/...` while
the analysis repo pushes to the Xia lab's org. (Collaborator sync covers every
GitHub repository the project lists, and reports any change GitHub refuses.)
