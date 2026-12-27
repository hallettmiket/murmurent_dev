# Murmurent

**▶ [Watch the 7-minute getting-started video](https://mikehallett.science/assets/videos/murmurent_getting_started.html)**
**▶ [All the training videos](https://mikehallett.science/assets/videos/)**: one short video per agent, and the thesis-package walkthrough.
(install, the agents, and joining a lab or a centre).

Murmurent is an agentic AI operating system that provides:

- **Reference agents**: a set of specialist agents (literature search,
  computation, adversarial review, security audit, and others), designed
  and initialized for biomedical and basic life-science research, that you
  delegate to by name.
- **An Obsidian-based vault**: your private, git-backed knowledge base that
  survives across sessions and projects. It holds your **Oracle** (personal
  and lab-shared structured memory), your daily lab notebook, and your own
  notes and maps.
- **Hard rules and hooks**: data-governance guardrails enforced in
  software. Directories can be marked immutable (to protect sensitive raw
  data) or append-only (to accumulate analyses without overwriting them),
  and there are guardrails against committing sensitive data such as
  passwords and clinical records.
- **Cryptographic membership**: labs, cores, and projects are held together
  by signed identity certificates (centre root → PI → lead → member).
- **The commons**: independent groups sharing a common set of agents,
  rules, and infrastructure, so institutional knowledge accumulates across
  projects and personnel instead of being trapped on one machine.

Murmurent is built on [Claude Code](https://claude.com/claude-code) today,
although nothing in its design is tied to it: the same tiers, agents, and
governance rules could run on another agentic AI system.

You can use Murmurent on your own. You do not need a lab or a centre to
participate: the reference agents, the vault, and the governance rules all
work for a single researcher on one machine. A lab or centre adds shared
memory and infrastructure on top, when you want it.

## Where to start

| You are… | Start here |
|---|---|
| New: what does this add over plain Claude Code? | [Getting started](getting_started.md) |
| Installing on your machine | [Install & setup](setup.md) |
| Using Inkling on your laptop, or the lab server's model, instead of Claude | [Which model, where, and how to start it](which_model.md) |
| Using Murmurent in a directory you already have | [Making a repo Murmurent-ready](ready_vs_projects.md) |
| Starting a project (in your lab, or across labs) | [Creating a project](project_intra.md) |
| A PI setting up your lab | [Group Slack setup](group_slack_setup.md) · [The lab-mgmt repo](lab_mgmt.md) |
| A PI moving the server's space scan and etiquette check to a service account | [Running the server timers under a lab service account](service_account.md) |
| Anyone sending a job to a compute cluster (the Alliance's, say) and getting the results back; a PI watching the lab's partition | [Running work on a compute cluster](cluster.md) |
| Deciding how repositories, projects and membership should work | [Repositories and projects: review and plan](repos_and_projects_plan.md) (issues 252 to 260) |
| A mayor bootstrapping a centre | [Centre Slack setup](slack_setup.md) · [Public directory setup](hub_setup.md) |
| Wondering how the trust model works | [Membership IDs & the trust chain](identity.md) |
| Packaging a paper or a thesis so an examiner can question it | [Paper packages and the thesis built from them](paper_package.md) |
| Keeping a lab notebook, capturing photos and recordings into it, and reporting from it to a supervisor or the lab | [The lab notebook](lab_notebook.md) |
| Running a project in cycles of bench work, with written job memos, checked result tables and a signature at each stage | [Lab in the loop](lab_loop.md) |
| Looking for a command | [CLI manual](cli_manual.md) |
| Posing a question that several members answer, with the judge combining their answers | [Project questions](project_questions.md) |

## How a centre is organized

Murmurent is structured around four types of entities:

- **Individual members**: each person has their own membership identity,
  their own agents, and their own personal vault.
- **Groups**: a group is either a **lab** (a research group) or a **core**
  (a shared facility such as a proteomics or imaging centre). Every group is
  led by a **PI** and owns its own members, data, and workflows.
- **Projects**: a project is a unit of work that brings individual members
  together around shared repositories and data. Its members can come from a
  single group or from several groups at once.
- **The administration**: the centre-level layer that maintains the
  registry of groups and projects and issues the identity certificates that
  bind members, groups, and projects together.

Each group documents and runs its own workflows on top of the shared agents
and rules, keeping authority over its own people and data, while the
administration maintains the shared registry and trust chain.

For the full list of the repositories and local files Murmurent uses, see
[What Murmurent creates](what_mm_creates.md).
