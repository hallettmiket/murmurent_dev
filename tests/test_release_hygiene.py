"""Nothing tied to one deployment reaches the public release (#133).

The public repo is seeded from the paths `release/allowlist.yaml` marks `ship`.
This asserts that none of those paths names another centre's business: a
private repo, a grant document, or a Slack channel, workspace or bot ID.

Why a test and not a review. Two of these were live defects rather than
untidiness. `dashboard/slack_notify.py` hardcoded one lab's dev channel as the
LAST-RESORT default for every notification, so any installation anywhere would
have defaulted to posting into that lab's Slack; `commands/reconcile_cmd.py`
did the same. Neither was wrong on the machine it was written on, which is
exactly why nobody noticed. Only a comparison against the shipping set catches
it.

`rules/local/` is the sanctioned home for these facts and is withheld, so it is
excluded here by construction rather than by a special case.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "release"))

# Substrings that must not appear in a shipped file. Each is a fact about one
# deployment, not about murmurent.
FORBIDDEN = {
    "murmurent_manuscript": "a private repo the public cannot clone",
    "chair_renewal": "a grant document that is not published",
    "C0B3D9DS6SE": "a Slack channel ID (#claude-test)",
    "C0ANNQ1U5EZ": "a Slack channel ID (#claude-code)",
    "CDWPTRQ86": "a Slack channel ID (lab infra)",
    "comp-bio-westernu": "a Slack workspace slug",
    "U0BHESELBAL": "a Slack bot user ID",
}

TEXT_SUFFIXES = {
    ".py", ".sh", ".md", ".yml", ".yaml", ".toml", ".json", ".txt", ".command",
}


def _spec() -> dict:
    return yaml.safe_load((REPO / "release" / "allowlist.yaml").read_text())


def _shipping_paths() -> list[str]:
    """Everything that reaches the public repo.

    `release_readme` is included even though it classifies as *withheld*. It
    lives under `release/`, which does not ship at its own path, but
    make_release.sh copies it into the release tree AS README.md — so its
    content is the most public text in the project while its path says
    otherwise. Left out, the one file every visitor reads would be the only
    shipping text nothing scanned.
    """
    from check_allowlist import classify  # noqa: PLC0415

    spec = _spec()
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    ship = classify(sorted(tracked), spec)["ship"]
    readme = spec.get("release_readme")
    if readme and readme not in ship:
        ship.append(readme)
    return ship


@pytest.mark.parametrize("needle,why", sorted(FORBIDDEN.items()))
def test_no_shipped_file_names_a_deployment_fact(needle: str, why: str):
    offenders = []
    for rel in _shipping_paths():
        if Path(rel).suffix not in TEXT_SUFFIXES:
            continue
        try:
            text = (REPO / rel).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if needle in line:
                offenders.append(f"{rel}:{i}")
    assert not offenders, (
        f"{needle!r} is {why} and must not ship. Found in: {offenders[:10]}. "
        "Move it to rules/local/, or resolve it from env/config at runtime."
    )


def test_the_allowlist_leaves_nothing_unclassified():
    """A path matching no rule must stop the release, not pick a default."""
    from check_allowlist import classify  # noqa: PLC0415

    spec = yaml.safe_load((REPO / "release" / "allowlist.yaml").read_text())
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    buckets = classify(sorted(tracked), spec)
    assert not buckets["unclassified"], (
        "classify these in release/allowlist.yaml: "
        f"{buckets['unclassified'][:10]}"
    )


def test_slack_channel_defaults_are_not_literals():
    """The regression that motivated this file: no ID baked into source."""
    for rel in ("src/murmurent/dashboard/slack_notify.py",
                "src/murmurent/commands/reconcile_cmd.py"):
        text = (REPO / rel).read_text(encoding="utf-8")
        bad = re.findall(r'=\s*"C[A-Z0-9]{8,}"', text)
        assert not bad, f"{rel} assigns a literal Slack ID: {bad}"


def test_the_release_readme_exists_and_the_dev_readme_does_not_ship():
    """The two repos have two READMEs, and the export depends on both facts.

    `release_readme` is the user-facing one, copied to README.md in the release
    tree and used verbatim as the PyPI project page. This repo's own README.md
    is the development landing page — a repo map, the PR flow, the release
    steps — and shipping it would replace the install instructions with
    instructions for software you do not install from there.
    """
    from check_allowlist import classify  # noqa: PLC0415

    spec = _spec()
    readme = spec.get("release_readme")
    assert readme, "release/allowlist.yaml must name release_readme"
    src = REPO / readme
    assert src.is_file(), f"{readme} is missing; a release would ship no README"
    assert src.read_text(encoding="utf-8").strip(), f"{readme} is empty"

    buckets = classify(["README.md", readme], spec)
    assert "README.md" not in buckets["ship"], (
        "the development README must not ship; the release gets "
        f"{readme} renamed to README.md by release/make_release.sh"
    )


# Names of people who work on murmurent. An authorship or contact line is
# fine and is excluded below; naming one of them as the ACTOR in an
# instruction is not, because it dates the document and tells a reader at
# another centre nothing they can act on.
_PERSON_AS_ACTOR = re.compile(
    r"\b(Mike|Hallett|Mike Hallett)(?:'s|’s)\b"
    r"|\b(?:ask|tell|email|contact) Mike\b"
    r"|\bMike (?:will|does|runs|owns|decides)\b"
)

_DOCS_THAT_INSTRUCT = (
    "README.md",
    "release/README_public.md",
    "DEVELOPING.md",
    "TUTORIAL.md",
    "TROUBLESHOOTING.md",
    "CLAUDE.md",
)


def test_no_document_names_a_person_as_the_actor():
    """Instructions name a ROLE, not a person.

    ``DEVELOPING.md`` already states the rule — "anything naming a private
    repo, a person, a channel ID or an institution belongs in rules/local/" —
    but nothing enforced it, and the README told the reader that publishing a
    release "is Mike's job rather than a contributor's". Every deployment of
    murmurent has a maintainer; only one of them is Mike, and a reader at
    another centre cannot act on the sentence at all.

    Authorship and contact lines are deliberately not caught: attributing the
    work is not the same as writing a person into a procedure.
    """
    offenders = []
    for rel in _DOCS_THAT_INSTRUCT:
        f = REPO / rel
        if not f.is_file():
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "mailto:" in line or "@uwo.ca" in line:
                continue          # a contact line, not an instruction
            m = _PERSON_AS_ACTOR.search(line)
            if m:
                offenders.append(f"{rel}:{i}: {m.group(0)!r}")
    assert not offenders, (
        "name the role instead (the maintainer, the PI, the mayor): "
        + "; ".join(offenders)
    )


def test_the_docs_menu_names_only_pages_that_ship():
    """The public site is built with `mkdocs build --strict`, which stops on a
    menu entry whose page is missing. A page the allowlist withholds must
    therefore not be in the menu (this stopped the 2026.12.0 site build)."""
    sys.path.insert(0, str(REPO / "release"))
    from check_allowlist import classify  # noqa: PLC0415

    spec = yaml.safe_load((REPO / "release" / "allowlist.yaml").read_text())
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.split()
    shipped = set(classify(sorted(tracked), spec)["ship"])
    menu = re.findall(r":\s*([\w/.-]+\.md)\s*$", (REPO / "mkdocs.yml").read_text(), flags=re.M)
    assert menu, "no pages found in mkdocs.yml nav"
    withheld = [page for page in menu if f"docs/{page}" not in shipped]
    assert not withheld, f"mkdocs.yml lists pages the release does not ship: {withheld}"
