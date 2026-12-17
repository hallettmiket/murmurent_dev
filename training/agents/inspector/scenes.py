"""The inspector movie: narration in the inspector's own voice, plain statements checked against agents/inspector.md, and the real exchange in transcript.md."""
from lib.agent_movie import AgentSpec, Exchange, Quote
from lib.draw import TEAL
from cold_open import COLD_OPEN
from lib.together import working_together

SPEC = AgentSpec(
    agent="inspector",
    title="The inspector",
    tagline="Tests whether code does what it claims, before anyone relies on it",
    colour=TEAL,
    icon="check",
    intro=["I am the inspector. Code that reads well can still be wrong on the input nobody tried. "
           "I try that input, before your lab relies on the code."],
    does=[
        Quote("Starts from what the code is supposed to do, not from how it was written", "supposed to do"),
        Quote("Tries the awkward cases: empty input, missing values, a single sample, a rerun", "awkward cases"),
        Quote("Runs the tests already there, and re-runs every claim the builder made", "claim"),
        Quote("Each defect: the input that breaks it, and a test that shows it", "test that shows it"),
    ],
    does_narration=[
        "I start from what the code is supposed to do, not from how it was written. Then I try the awkward "
        "cases: an empty table, a missing value, a single sample, running it twice.",
        "I run the tests already there, and re-run every claim the builder made. Each defect I report comes "
        "with the input that breaks it, and a test that shows it."],
    refuses=[
        Quote("Reports, never fixes: the builder fixes", "never fix"),
        Quote("Writes only new test files, never the code it tests", "new test files"),
        Quote("Leaves the science to the adversary", "adversary"),
        Quote("Installs nothing, runs nothing large, never touches your data", "nothing large"),
    ],
    refuses_narration=[
        "I report and never fix. I write only new test files, never the code I test, and the builder fixes "
        "what I find.",
        "The adversary asks whether the science is sound; I ask whether the code works. I install nothing, "
        "run nothing large, and never touch your data."],
    examples=[
        Exchange("1", ["A real run, on a small invented project. The builder says the function handles missing "
                       "values. I write a test with one missing count, and run it.",
                       "My answer is Defects. The missing count comes back as zero, silently. The test that "
                       "shows it is saved for the builder, and the original code is untouched."],
                 [("ran the existing tests", True), ("wrote a test for missing values", True), ("changed the code", False)]),
    ],
    prompt="ask the inspector to test normalise_counts in src/counts.py; it should leave missing values missing",
    give="The code, and what it is supposed to do: the request, the documentation, or the builder's claims.",
    verdicts="Sound, Defects or Not checked, then each defect with its test, what held, and what was not checked.",
    howto_narration=[
        "To use me, type to Claude Code and name me. Give me the code, and what it is supposed to do.",
        "My reply starts with Sound, Defects or Not checked. Then each defect with its test, what held, and "
        "what I could not check."],
    extras=[working_together([
        "The blacksmith builds the analysis, then hands me the code and what it should do.",
        "Each defect goes back to it, with the input that breaks it and a test. It fixes the code, and I run the test again.",
        "When I say Sound, the code can be shared or run at scale. The science is the adversary's question."],
        handoff="hands me the code", defect="Each defect goes back", fixed="It fixes the code",
        sound="When I say Sound", adversary="adversary's question")],
    directions=[
        ("ask the inspector whether this pipeline is correct before we run 400 samples",
         "Tested on a small generated slice of the same shape; the adversary checks the science."),
        ("ask the inspector to test the function we copied into five experiments",
         "Its claims, the awkward cases, and a test for each defect, before it becomes shared code."),
        ("ask the inspector to check this change to our lab package before we merge it",
         "The package's own tests first, then the change, then the builder's claims."),
    ],
    directions_narration=[
        "Ask me before a big run, before a function is shared, or before a change to shared code is merged.",
        "The blacksmith asks me too, before its code is shared. I check the code; the adversary checks the "
        "science. Two different kinds of correct."],
    docs=["docs/code_work.md"],
    openers=[COLD_OPEN],
)
