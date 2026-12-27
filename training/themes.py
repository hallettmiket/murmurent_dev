"""
Purpose: The themes the videos are grouped under, on the videos page, in both
         READMEs' "Videos and news" section and in the movie table of
         training/README.md. One list, so the three agree.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-17
Input:   nothing; read by training/front_page.py and training/agents/table.py.
Output:  THEMES, AGENT_ORDER.

Each theme is (title, one sentence for the reader, items). An item is an agent's
name (its movie) or "video:<key>" (an entry under videos: in training/index.yaml).
Every video and every agent movie belongs to exactly one theme; tests/test_front_page.py
checks that. Agents that work together sit side by side, with a line that says how.
"""

THEMES: list[tuple[str, str, list[str]]] = [
    ("Start here",
     "What Murmurent is, and how you work with it through Claude Code.",
     ["video:getting_started", "video:claude_code"]),
    ("Everyday work",
     "Saving your work, telling your project where things stand, your notebook, where big files live, and "
     "working with an open model on your laptop or the lab server.",
     ["video:push", "video:update_me", "video:notebook", "video:data_root", "video:open_models"]),
    ("Memory and the literature",
     "What you and your lab have learned, what has been published, and what is new.",
     ["oracle", "lab_oracle", "bookworm", "lookout"]),
    ("Analysis and code",
     "The blacksmith builds the analysis; the inspector tests that code before anyone relies on it "
     "and sends each defect back to the blacksmith to fix; the millwright runs the big jobs on the cluster.",
     ["blacksmith", "inspector", "millwright"]),
    ("Checking the work",
     "The science, the record a paper rests on, equity and bias, leaks of secrets or patient data, and patents.",
     ["adversary", "detective", "conscience", "security_guard", "lawyer"]),
    ("Writing, teaching and theses",
     "Manuscripts, figures, explanations and courses, and a thesis an examiner can question.",
     ["scribe", "artist", "teacher", "video:course", "docent", "video:thesis_package"]),
    ("Your institution and funding",
     "Answers from your institution's own pages, and the funding you may apply for.",
     ["clerk", "prospector"]),
    ("Running the lab and the centre",
     "For the PI and the centre's mayor: members, projects, the registry and shared questions.",
     ["video:mayor_tools", "centre_millwright", "registrar", "judge"]),
]

AGENT_ORDER: list[str] = [i for _, _, items in THEMES for i in items if not i.startswith("video:")]
