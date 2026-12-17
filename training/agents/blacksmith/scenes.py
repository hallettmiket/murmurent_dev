"""The blacksmith movie: narration, quotes from agents/blacksmith.md, and the real exchange in transcript.md."""
from lib.agent_movie import AgentSpec, Exchange, Quote
from lib.draw import AMBER
from lib.together import working_together

SPEC = AgentSpec(
    agent="blacksmith",
    title="The blacksmith",
    tagline="Answers questions with data: statistics, models and pipelines, with the code beside each result",
    colour=AMBER,
    icon="code",
    intro=["I am the blacksmith. I answer questions with data: I load it, run the statistics or the model "
           "you ask for, build the pipeline that gets you there, and measure the result honestly."],
    does=[
        Quote("Statistics: group tests, mixed models, survival, corrections for many tests", "statistics"),
        Quote("Models, and sequencing and single-cell pipelines, in Python or R", "pipelines"),
        Quote("A one-page plan before a big pipeline, approved before anything runs", "plan"),
        Quote("Runs the computation itself and leaves the commented code beside the result", "computation myself"),
    ],
    does_narration=[
        "I run statistics: group comparisons, mixed models when samples come in groups, survival analysis, "
        "and a correction whenever many things are tested at once. I train models and build sequencing and "
        "single-cell pipelines, in Python or in R.",
        "Before a pipeline of several stages, I write a one-page plan and wait for you to approve it. Then I "
        "run the computation myself and leave the commented code beside the result."],
    refuses=[
        Quote("Big runs go to the millwright, for the cluster", "millwright"),
        Quote("Code others will rely on goes to the inspector first", "inspector"),
        Quote("The science goes to the adversary", "adversary"),
        Quote("Leaves original data untouched; new results go in new files", "original"),
    ],
    refuses_narration=[
        "A big run goes to the millwright, for the cluster. Code that other people will rely on goes to the "
        "inspector, who tests it, and the adversary checks the science.",
        "I read your original data and leave it untouched. Each new result goes in a new, numbered file."],
    examples=[
        Exchange("1", ["A real run, on simulated data. Growth medium turned out to be mixed up with country, "
                       "so the member asks me for the serum effect within each country, with a matching test.",
                       "My answer is Done. The effect holds, but the countries disagree, and I "
                       "say so. I save the results and the code that made them."],
                 [("read the data", True), ("shuffle test within each country", True), ("write the results", True)]),
    ],
    prompt="ask the blacksmith to train a classifier on my experiment's data, with five-fold cross-validation",
    give="The data, where it lives, and what you want computed or predicted.",
    verdicts="Done, Failed or Partial, then the numbers, the files it wrote and the code that made them.",
    howto_narration=[
        "To use me, type to Claude Code and name me: ask the blacksmith to compute, train or build something. "
        "Tell me which data, and what you want out.",
        "My reply starts with Done, Failed or Partial. Then come the numbers, the files and the code, so the "
        "adversary can run it again."],
    extras=[working_together([
        "Before code is shared or run at scale, I hand it to the inspector, with what it should do.",
        "A defect comes back with the input that breaks it and a test. I fix it, and the inspector runs the test again.",
        "When the answer is Sound, the code can be shared. The science is the adversary's question."],
        handoff="hand it to the", defect="A defect comes back", fixed="I fix it",
        sound="answer is Sound", adversary="adversary's question")],
    directions=[
        ("ask the blacksmith to build an app over my quality-control results, so I can filter cells by mitochondrial fraction and watch the counts change",
         "A small app you open in your browser, reading your data and leaving it as it was."),
        ("ask the blacksmith which of my 18,000 genes differ between responders and non-responders, with a correction for testing them all",
         "Adjusted values beside the raw ones, an effect size for each gene, and how many were tested."),
        ("ask the blacksmith to build a Snakemake pipeline for our 300 RNA-seq samples",
         "A one-page plan first: stages, outputs, compute, checkpoints. Nothing runs until you approve it."),
    ],
    directions_narration=[
        "Say what you want: an app to explore your quality control, which genes differ, corrected for "
        "testing them all, or a pipeline for hundreds of samples.",
        "For a big pipeline, I write the plan first and wait. I work in Python by default, and in R when "
        "you or the method call for it."],
    docs=["rules/data-storage.md", "docs/code_work.md"],
)
