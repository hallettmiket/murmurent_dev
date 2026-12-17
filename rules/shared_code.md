# Shared code: build it in the open, test it, have it inspected

Code that other people depend on (murmurent itself, a lab package, a shared
tool, an app the lab uses every week) is **shared code**. When this session
changes shared code, follow the rules in
[`docs/code_work.md`](../docs/code_work.md), "Changing shared code":

1. Read the existing code and run its tests before changing anything.
2. Write a short design note (the approach and the alternatives rejected) and
   have a person approve it before building.
3. Small changes, on a branch or a worktree; tests with every change; the
   documentation updated in the same change.
4. Ask the [inspector](../agents/inspector.md) before merging. The session
   that built a change never certifies it itself.

Analysis code (one researcher's result) is the
[blacksmith](../agents/blacksmith.md)'s and follows the data-storage rules
instead. The test: if this code is wrong next month, who finds out? The
researcher who ran it: analysis. Someone else: shared code.

When an agent's reply ends in a referral block (`INSPECTOR REFERRAL`,
`ADVERSARY REFERRAL`, `FOR THE BUILDER`, `LAWYER REFERRAL`), send it on in
the same turn, or tell the person why not.
