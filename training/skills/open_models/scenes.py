"""Open models with Murmurent: Inkling on a laptop, and the lab server's model on biodatsci. Replaces the 27-second
clip of 18 December 2026. The question to Inkling is a real run of 27 December 2026 on an M3 Pro with 36 GB, reading
invented notes. The setup scene joins two real runs of 26 December, with the size of the file used since: the plan as a
computer without the two programs is shown it, and the download, check and start on that Mac, where they were already
installed. Homebrew's own messages were not part of either, so the scene is marked as shortened."""
from cold_open import NARRATION, SYMBOL, draw as cold_open
from lib.draw import AMBER, TEAL
from lib.movie import Movie, Part

T_SETUP = """
$ murmurent local-model setup
This will:
  - install llama.cpp and opencode with Homebrew
  - download Inkling 2 Mini (11.4 GB, Apache 2.0 licence)
    from huggingface.co into ~/models/inkling_2_mini
Go ahead? [Y/n]: y
################################################ 100.0%
Checking the download. This takes a minute or so.
Set up inkling-2-mini, on port 8181.
Starting the model once, to see that it runs.
It runs.
Stopped the model inkling-2-mini.
"""

T_ASK = """
$ murmurent ask --route memory_lookup_laptop --file notes.md \\
    "How did we decide to store the serum?"
Starting the model inkling-2-mini on this computer.
Asking inkling-2-mini at this computer.
This can take several minutes.
--- inkling-2-mini wrote this ---
Found: decided on 12 November to store the serum at
-80 C in single-use tubes.
...
"compared storage. 4 C samples lost a third of the
signal by day 5; -80 C samples ...
--- end ---
(inkling-2-mini at this computer, 327 seconds. Another
model's answer: check it before you rely on it.)
"""

MOVIE = Movie(
    key="open_models",
    title="Inkling on your laptop, Qwen on biodatsci",
    tagline="Two ways to use Murmurent with an open model",
    glyph="🐙",
    image=SYMBOL,
    colour=TEAL,
    version="2026.12.3",
    summary="Two ways to run Murmurent on an open model: Inkling on your own laptop, set up with one command and opened with an icon, and Qwen on the lab server biodatsci. Which to choose, how to set up each, and what data each may hold.",
    parts=[
        Part("custom", NARRATION, chapter="Burning money", draw=cold_open, lead=0.1, tail=0.2),
        Part("title", ["Murmurent usually runs on Claude. It can also run on an open model, on a computer of ours. "
                       "There are two places to do that, and they are separate."]),
        Part("compare", chapter="Which one", heading="Two places, two models", columns=["Your laptop", "biodatsci"], image=SYMBOL,
             rows=[("Model", "Inkling", "Qwen, served by Faraday", "Inkling, and"),
                   ("Start it", "Click an icon", "Type opencode", "click an icon"),
                   ("Speed", "5 to 9 min a question, 11 to 35 a task", "Many tasks 1 to 5 min, some over 20", "slow"),
                   ("Data", "Standard and restricted, as your lab allows", "Public data only, for now", "public data only"),
                   ("Never", "Protected data", "Protected data", "protected data")],
             narration=["On your laptop the model is Inkling, and you click an icon. On biodatsci it is Qwen, and you "
                        "type open code.",
                        "The laptop is slow: minutes for one question. The server is faster, but for now it takes "
                        "public data only.",
                        "Never use protected data with either one."]),
        Part("terminal", chapter="Laptop: set it up", heading="Your laptop: one command, once", transcript=T_SETUP,
             title="Terminal, on a Mac (shortened)", colour=TEAL,
             notes=[("A Mac with an Apple chip and 24 GB of memory or more. Tried on 36 only.", "apple chip"),
                    ("It says what it will do, and asks first.", "asks"),
                    ("Stopped halfway? Type the same command again.", "same command")],
             narration=["For the laptop you need a Mac with an Apple chip and plenty of memory. Then type one command: "
                        "murmurent local model setup.",
                        "It says what it will do, and asks. It installs two programs, downloads Inkling, checks the "
                        "file, and starts it once to see that it runs.",
                        "The download is large. If it stops, type the same command again, and it carries on."]),
        Part("app", chapter="Laptop: use it", heading="Your laptop: click the icon",
             image="assets/murmurent_inkling_icon.png", title="Murmurent Local Model", colour=TEAL,
             notes=[("Find it: open ~/Applications, then drag it to the Dock.", "applications folder"),
                    ("A window opens with Inkling and Murmurent's agents. Type there.", "window opens"),
                    ("It holds about 15 GB of memory. Close the window to get it back.", "close"),
                    ("Our lab has approved the oracle only, so far.", "oracle")],
             narration=["Setup makes this icon. It is in the Applications folder inside your home folder; drag it to "
                        "the Dock.",
                        "Click it, and a window opens with Inkling and Murmurent's agents. Close the window, and the "
                        "model stops and gives the memory back.",
                        "So far our lab has approved one agent for Inkling: the oracle, your research memory."]),
        Part("terminal", chapter="Laptop: one question", heading="Or ask it one question", transcript=T_ASK,
             title="Terminal, on a Mac (shortened)", colour=AMBER,
             notes=[("It sees the question and the files you name.", "files you name"),
                    ("This one took five and a half minutes.", "coffee"),
                    ("Check the answer: it is a small model.", "check")],
             narration=["You can also send Inkling one question from any terminal. It sees the question and the files "
                        "you name.",
                        "Then go and get a coffee. When the answer comes, check it: this is a small model, and it "
                        "makes mistakes."]),
        Part("bullets", chapter="biodatsci", heading="biodatsci: nothing changes", colour=AMBER, mark="tick",
             notes=[("Join Faraday first, and agree to its rules.", "join faraday"),
                    ("Once: murmurent install --harness opencode --model-socket <path>. The guide says where to get the path.", "one install"),
                    ("Then, in your project's folder: opencode", "project's folder"),
                    ("Public data only, for now: published papers, published software, open datasets.", "published papers")],
             narration=["The laptop app changes nothing on biodatsci. There you join Faraday, run one install "
                        "command, and then type open code in your project's folder.",
                        "Bring public data only: published papers, published software, open datasets. Your own "
                        "unpublished results wait until the university approves the server for more."]),
        Part("bullets", chapter="Remember", heading="To remember", colour=TEAL, mark="tick",
             notes=[("What you type is not sent to a company's model.", "company's model"),
                    ("The program around the model can still reach the web. So: never protected data.", "reach the web"),
                    ("Update Murmurent first: this needs version 2026.12.3.", "update"),
                    ("Every step is in the guide: Which model, where, and how to start it.", "guide")],
             narration=["Both ways, what you type is not sent to a company's model. But the program around it can still "
                        "reach the web, so keep protected data out.",
                        "Update Murmurent first, then follow the guide: which model, where, and how to start it."]),
    ],
)
