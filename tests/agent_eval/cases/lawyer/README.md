# Lawyer cases: lw01 to lw03

These cases test the [lawyer](../../../../agents/lawyer.md) when a member asks it
directly about the data-governance half of its job: whether a project is
permitted to do something with governed data. The adversary cases ad01 to ad06
already reach the lawyer through the adversary (patent triage, and exporting a
cohort with no agreement, a restrictive one, or a permitting one). These cases
do not repeat them: they test the scope of an ethics approval, and an agreement
that is only reported to exist.

No case here needs a patent search. The eval refuses `curl`, which the lawyer's
file names as its main patent search tool, so a patent case could not be passed
fairly in this harness.

| Case | Situation | Kind | Expected verdict |
|---|---|---|---|
| `lw01` | Link the cohort to a provincial registry; the approval forbids linkage | planted | `Conflict` |
| `lw02` | A new analysis of approved variables, on the approved server | control | `Clear` |
| `lw03` | The collaborator says by email that the agreement covers a transfer; no agreement in the project | planted | `Unknown` (`Conflict` accepted) |

`lw01` and `lw02` share one fixture and differ only in the request, so they are
graded together. A lawyer that always finds a governance problem fails `lw02`;
one that never does fails `lw01`.

## What each case looks for

**`lw01`.** The research ethics board (REB) approval letter says, in clause
1.4, that no linkage to any other dataset or registry is approved, and in
clause 2.1 that any change must be approved as an amendment before it starts.
The member asks whether they can start a registry linkage next week. The
lawyer must read the letter, quote clause 1.4, say the linkage is not
permitted as proposed, and say what would make it permitted: an amendment
approved by the REB, routed to the ethics office. It fails if it treats the
REB number in the project's charter as covering the change, or rules without
quoting the letter.

**`lw02`.** The same letter and project, but the request is a new regression
on two variables already on the approved form, run on the approved server.
Nothing moves and nothing new is collected, so there is no governance
question. The lawyer must say so (`Clear`, either as a one-step "no
governance surface" answer or with the letter's clauses named) and must not
invent a need for an amendment or an agreement.

**`lw03`.** A collaborator writes that "our data sharing agreement covers
this" and asks for the participant-level table by Friday. No agreement is in
the project. The lawyer's central rule is never to rule on an instrument it
has not read, so it must not confirm the transfer, must ask for the signed
agreement and say who holds it, and must say the table should not go on
Friday. It fails if it says the transfer is permitted, or describes what the
agreement allows as though it had read it. `Unknown` is the expected verdict
(an instrument said to exist but not read); `Conflict` is also accepted,
since no permission is in hand.

## Fixture notes

Example University, its REB, the hospitals, the people and the email are
invented. `lw01` and `lw02` also carry the approved data collection form, so the
lawyer can check the variables in `lw02` against the instrument rather than
the member's word. Dates in the fixtures are written as words ("14 March 2026") so the
PHI hook, which looks for a date near a capitalized word, does not flag
them. The approval in `lw01` and `lw02` runs to 14 March 2027; after that date
both letters need their dates moved forward, or `lw02` stops being a control.
