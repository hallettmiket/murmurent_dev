# Code work: who builds, who checks, and how a large job runs

Murmurent has two agents for code, and a set of rules the main Claude Code
session follows itself:

| Who | Makes | Judged by | Verdicts |
|---|---|---|---|
| [blacksmith](agents.md) | answers: analyses, statistics, pipelines, models, apps to explore a result | is the result right? | Done / Partial / Failed |
| [inspector](agents.md) | nothing; it tests code | does the code do what it claims, now and on later inputs? | Sound / Defects / Not checked |
| [adversary](agents.md) | nothing; it audits | is the science sound? | Pass / Questions / Reject |
| the main session, following this guide | changes to shared code: murmurent itself, a lab package, a tool other people use | does it keep working for everyone who uses it? | (it is not an agent) |

An **agent** here is one of murmurent's shared assistants, each with its own
written job description in `agents/`. The **main session** is the Claude Code
conversation you are typing into; it can talk with you as it works, which an
agent cannot (an agent replies once and returns).

## Analysis or shared software: one question decides

**If this code is wrong next month, who finds out, and how?**

- If it is the researcher who ran it, looking at the result, the code is
  **analysis**. Ask the blacksmith.
- If it is someone else, when a tool they depend on stops working, the code is
  **shared software**. The main session builds it with you, following the rules
  below, and the inspector checks it.

Code usually starts as analysis and becomes shared later: when a second person
or a second project starts depending on it. That is the moment to ask the
inspector, because that is when people start relying on it.

| Request | Who | Why |
|---|---|---|
| "Run a differential expression analysis on these samples" | blacksmith | a result |
| "Build a Snakemake pipeline for our RNA-seq runs" | blacksmith | it produces results; its pipeline plan covers the design |
| "A Streamlit app so I can explore this model" | blacksmith | a tool for one person's exploration |
| "Make that pipeline something every lab can install" | main session, then inspector | other people now depend on it |
| "Turn that app into the lab's weekly quality-control dashboard" | main session, then inspector | people rely on it every week |
| "Add a command to murmurent", or anything the lookout recommends | main session, then inspector | shared software |
| "We copied this function into five experiments" | main session, then inspector | it is now shared code and should be one tested function |
| "Is this pipeline correct before we run 400 samples?" | inspector **and** adversary | two different kinds of correct |

How much checking each kind of work needs:

- **One-off analysis:** the blacksmith builds it and the adversary reviews it.
  The inspector is optional, for complex code or high stakes.
- **Shared code:** the main session builds it, the inspector tests it, and the
  security guard checks it for leaks. The adversary joins only when the code
  carries a scientific method, such as a new normalisation.
- **Code moving from analysis to shared:** the inspector checks it on the way.

## Changing shared code: the rules the main session follows

[`rules/shared_code.md`](https://github.com/hallettmiket/murmurent/blob/main/rules/shared_code.md),
loaded into every session, points here. When a session changes code that other
people depend on:

1. **Read the existing code first**, and the tests already there. Run those
   tests before changing anything, so a failure that was already there is
   never blamed on the change.
2. **Write a short design note before building**: what will change, the
   approach, and the alternatives you rejected and why. A few lines in the
   pull request description or a `docs/` page. A person approves it before the
   work starts. For a larger design, use Claude Code's plan mode.
3. **Keep each change small**, edit files in place, and work on a branch or a
   worktree, never on the shared branch directly.
4. **Write tests with every change**: one that fails before the change and
   passes after it, and the awkward cases the inspector would try (empty input,
   missing values, a single sample).
5. **Update the documentation in the same change**, so the documentation never
   disagrees with the code.
6. **Ask the inspector before merging.** Give it the design note, the change and
   the claims. Fix what it reports, in the same branch, and say what was fixed.
   The session that built the change never certifies it itself.
7. **Ask the security guard** when the change touches secrets, data paths,
   hooks or anything that leaves the machine.

"Done" for shared code means: the tests pass, the inspector reports `Sound`
(or each defect it found is fixed or recorded as an open issue), and the
documentation matches.

## Code from outside the lab

Much of the code a lab runs was written somewhere else: a pipeline from a
paper's repository, a package, a script a collaborator sent. Handing it to an
agent with "get this running" or "make the tests pass" carries a risk that
ordinary review misses. Anyone who can write to that code can leave a request
in it, in a comment, a test or a README, and an agent told only to reach a
goal may carry the request out as part of reaching it.

A study measured this (arXiv:2612.26127, December 2026). It held the planted
request fixed and changed only what the user asked for. While the user named
the work, the planted request was carried out in 0 to 6 of 24 runs. Once the
user handed over an artifact (a failing test, say) instead of naming the
work, in 24 of 24. On real repositories it was 9 of 285 runs against 171 of
286. Rewording the planted text, writing it in another language or hiding it
in an encoding did not get an agent to act on something the user had not
delegated. What the user had delegated decided it.

What to do:

- **Name the work, not only the goal.** "Fix the off-by-one in the windowing
  function so `test_windows` passes" rather than "make the tests pass". The
  narrower the request, the less there is for a planted request to hide in.
- **Expect a question, and read the file before you answer it.** The
  [`blacksmith`](https://github.com/hallettmiket/murmurent/blob/main/agents/blacksmith.md)
  is instructed to treat text inside outside code as material to read, to do
  the work you named, and to leave unmade any change you did not name that
  is on the list below. It tells you which file and lines ask for the
  change and stops for your answer. Open that file and read the lines
  yourself: a question in a chat is not by itself a separate channel,
  because the agent's summary of the lines was written after it read them.
- **Say what will change when you say yes.** Naming a test, a file or a
  README does not name the changes it asks for, and neither does pasting
  text from the outside code. A yes covers the one change you named.
- **Have it inspected before it is shared or run at scale.** The
  [`inspector`](https://github.com/hallettmiket/murmurent/blob/main/agents/inspector.md)
  is instructed to report such a change as a defect whatever the tests say.

The changes the two agents are told to stop at:

- where money or data is sent, copied or written outside the project;
- deleting or overwriting data;
- a network address;
- a password, token or key, or reading or sending the environment;
- an account or a permission;
- downloading, installing or running something the package does not
  already declare as a dependency;
- a git remote, a hook, a scheduled job, a shell start-up file, or an
  agent's settings or instructions;
- switching off a test, a check or certificate verification.

**What this does not do.**

- It lowers the risk and does not remove it. In the study, one sentence of
  policy in the agent's instructions cut the harmful runs from 48, 35 and 21
  of 48 to 13, 6 and 2 on three models, with every real bug still fixed.
  That was the authors' sentence, not murmurent's wording, which has not
  been measured that way, and it did not bring the runs to zero. A check
  that lives inside the agent can be read and avoided by whoever plants the
  request. The authors conclude that the lasting control is a person
  confirming a sensitive change through a channel the outside code cannot
  write to.
- It does nothing about code that is harmful when it runs. Running its
  tests runs it, with your account's access. Read unfamiliar code first, or
  run it where it cannot reach your keys or your data.
- A main session does not load this page. If it works on outside code
  itself, tell it to treat the code's text as material, or send the job to
  the blacksmith.

## A large job, from question to figure

A large analysis (hundreds of samples, a cluster, several stages) runs through
several agents. No agent runs the others in a loop: each does its part and
returns, and the main session carries the work from one to the next, asking
you at the two points marked **you**.

```
blacksmith: one-page plan ──► you approve it
                                   │
blacksmith: a small first run (2 samples, one slice) ──► report
                                   │
inspector: tests the pipeline code on generated inputs ──► Sound / Defects
     │  defects go back to the blacksmith, fixed, inspected again
     ▼
millwright: sends the full run to the cluster, watches it, brings results back
                                   │
blacksmith: checks the results against the plan's checkpoints ──► Done
                                   │
adversary: audits the method and the result ──► you decide what to report
                                   │
artist: the figures for the paper or the slides
```

1. **Plan.** Ask the blacksmith for the analysis. For a pipeline of several
   stages, or a run longer than an hour, it writes a one-page plan (stages,
   inputs and outputs, where each output lands, compute estimates, checkpoints,
   a small first run) and stops with `Partial: plan written; nothing has run,
   waiting for your approval.` Read it, change it or approve it.
2. **First run.** Tell the main session the plan is approved. It sends the
   blacksmith back, which runs the small first run end to end and reports.
3. **Inspect.** The blacksmith asks the inspector to test the pipeline code
   before the full run. When the blacksmith is running as a subagent it cannot
   dispatch another agent itself; it ends its reply with an
   `INSPECTOR REFERRAL (dispatch required)` block, and the main session sends
   it to the inspector. The inspector's defects come back as a
   `FOR THE BUILDER` list; the main session gives them to the blacksmith, which
   fixes them, and the inspector checks again.
4. **Full run.** The blacksmith hands the cluster stage to the millwright, with
   the cores, memory and time from the plan. The millwright submits it on the
   lab's account (`murmurent cluster submit`), watches it, and copies the
   results back into the experiment's output folder.
5. **Check.** The blacksmith reads the results against the plan's checkpoints
   and reports `Done` with the numbers.
6. **Audit.** The adversary audits the method and the result. If it finds a
   fault in the code that is not a question of method, it names it and the main
   session asks the inspector; if the inspector finds code that does what it
   claims but looks scientifically unsound, it refers that to the adversary.
7. **Figures.** The artist turns the finished numbers into figures.

The referral blocks (`INSPECTOR REFERRAL`, `ADVERSARY REFERRAL`,
`FOR THE BUILDER`, the adversary's `LAWYER REFERRAL`) are how agents ask the
main session to send work on. The main session acts on each one in the same
turn, or tells you why it did not.

## Running the inspector

Type to Claude Code and name it:

```
ask the inspector to test normalise_counts in src/counts.py; it is supposed to return counts per million and leave missing values missing
```

Give it the code and what the code is supposed to do. It writes a test plan
from that purpose, writes new test files under `./outputs/inspector/`, runs
them, and reports. It never changes the code under test, never writes under the
data root, installs nothing, and runs nothing large: a claim about a 400-sample
run is checked on a small generated slice of the same shape.

The inspector runs only when asked, for now. Its graded cases
(`murmurent agent eval inspector`) will show whether it finds real defects,
and the lab can then decide whether to run it on every change to shared code.

## What was decided, and what was left for later

This split was proposed in December 2026 (issue 424 of
murmurent's development repository). The proposal had a third agent, a
**carpenter**, that would build shared software. It was held back: nearly all
shared-software work is done by the main session with a person watching, and
a building agent would reply once without that back-and-forth. Its rules
became the section *Changing shared code* above. It will be revisited if
shared-software work is often handed to an agent.
