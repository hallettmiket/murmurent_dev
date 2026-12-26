"""
Purpose: Shared builders for the lab-in-the-loop tests: a result table in the
         plate_viability format, and (further down) a temporary project with
         its record, a data root and a loop. Everything is made under a
         temporary folder; nothing here reads or writes a real data root.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A temporary folder from pytest.
Output: Files under that folder.
"""

from __future__ import annotations

import csv
from pathlib import Path

from murmurent.core import assay_format as af

HEADER = ["memo", "sample_id", "role", "dose_uM", "measure", "raw_value", "raw_unit", "value",
          "unit", "censor", "plate", "well", "run_id", "instrument", "bio_rep", "tech_rep",
          "qc", "performed_by", "performed_on", "note"]

#: Hand-worked control readings. Negative (vehicle): mean 100, sample sd 10.
#: Positive (kill): mean 10, sample sd 2. Z prime = 1 - 3 (10 + 2) / 90 = 0.6.
#: Coefficient of variation of the negative control = 10 / 100 = 0.1.
NEG = (100.0, 110.0, 90.0)
POS = (10.0, 12.0, 8.0)


def shipped(name: str = "plate_viability") -> af.AssayFormat:
    from murmurent.core.commons import commons_root
    found = af.load_format_file(commons_root() / af.SHIPPED_FORMAT_DIR / f"{name}.yaml")
    assert found.ok, found.problems
    return found.format


def row(memo: str = "C01-T1", sample_id: str = "SYNTHETIC_cmpd_01", role: str = "sample",
        dose: float = 10, raw: float | str = 50.0, value: float | str | None = None,
        plate: str = "P1", bio_rep: int = 1, tech_rep: int = 1, qc: str = "pass",
        note: str = "", censor: str = "none", **more: str) -> dict[str, str]:
    if value is None:
        value = round(float(raw) / 100.0, 4) if raw != "" else ""
    out = {
        "memo": memo, "sample_id": sample_id, "role": role, "dose_uM": str(dose),
        "measure": "viability", "raw_value": str(raw), "raw_unit": "RFU", "value": str(value),
        "unit": "fraction_viable" if value != "" else "", "censor": censor, "plate": plate,
        "well": "", "run_id": "SYNTHETIC_run", "instrument": "SYNTHETIC_reader",
        "bio_rep": str(bio_rep), "tech_rep": str(tech_rep), "qc": qc,
        "performed_by": "@bench", "performed_on": "2026-12-01", "note": note,
    }
    out.update(more)
    return out


def plate(memo: str = "C01-T1", plate_id: str = "P1", samples: tuple[str, ...] = ("SYNTHETIC_cmpd_01",),
          neg: tuple[float, ...] = NEG, pos: tuple[float, ...] = POS,
          doses: tuple[float, ...] = (1, 10)) -> list[dict[str, str]]:
    """A whole plate: every sample at every dose, and the two controls."""
    rows = [row(memo, s, dose=d, plate=plate_id, raw=60.0 - 5 * i)
            for s in samples for i, d in enumerate(doses)]
    rows += [row(memo, "SYNTHETIC_vehicle", "negative_control", dose=0, raw=v, plate=plate_id,
                 tech_rep=i) for i, v in enumerate(neg, start=1)]
    rows += [row(memo, "SYNTHETIC_kill", "positive_control", dose=10, raw=v, plate=plate_id,
                 tech_rep=i) for i, v in enumerate(pos, start=1)]
    return rows


def write_table(path: Path, rows: list[dict[str, str]], header: list[str] | None = None) -> Path:
    header = header or HEADER
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return Path(path)


# --------------------------------------------------------------------------
# A temporary project: lab records, a data root, a repository, people
# --------------------------------------------------------------------------

import re  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402

import pytest  # noqa: E402
from click.testing import CliRunner  # noqa: E402

LOOP = "compound_viability"


@dataclass
class World:
    """Everything a loop test needs, all under one temporary folder."""

    tmp: Path
    repo: Path
    lab: Path
    data: Path
    monkeypatch: pytest.MonkeyPatch
    posted: list = field(default_factory=list)

    def user(self, handle: str) -> None:
        self.monkeypatch.setenv("MURMURENT_USER", handle.lstrip("@"))

    def terminal(self, there: bool) -> None:
        from murmurent.core import loop_ops
        self.monkeypatch.setattr(loop_ops, "at_terminal", lambda: there)

    def run(self, *args: str, user: str | None = None, answer: str = "y\n"):
        from murmurent.cli import cli
        if user:
            self.user(user)
        return CliRunner().invoke(cli, ["loop", *args, "--repo", str(self.repo)], input=answer)

    def ok(self, *args: str, user: str | None = None, answer: str = "y\n"):
        out = self.run(*args, user=user, answer=answer)
        assert out.exit_code == 0, out.output
        return out

    def project(self, **changes) -> Path:
        """Write the project's record. ``sensitivity=None`` leaves the line out."""
        fields = {"project": "project_a", "lab": "synthetic", "status": "active",
                  "lead": "'@lead'", "sensitivity": "standard",
                  "members": "['@lead', '@member', '@bench']"}
        fields.update(changes)
        lines = [f"{k}: {v}" for k, v in fields.items() if v is not None]
        lines.append(f"repos:\n  - {{name: {self.repo.name}, role: code}}")
        path = self.lab / "cert_projects" / "project_a.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\n" + "\n".join(lines) + "\n---\n", encoding="utf-8")
        return path

    @property
    def loop_dir(self) -> Path:
        return self.repo / "loops" / LOOP

    def loop(self):
        from murmurent.core import loop_records
        return loop_records.open_loop(self.repo, LOOP)

    def edit(self, path: Path, old: str, new: str) -> None:
        text = path.read_text(encoding="utf-8")
        assert old in text, f"{old!r} not in {path}"
        path.write_text(text.replace(old, new, 1), encoding="utf-8")


@pytest.fixture()
def world(tmp_path, monkeypatch) -> World:
    lab, data, repo = tmp_path / "lab_records", tmp_path / "data_root", tmp_path / "project_a"
    for folder in (lab, data / "immutable", data / "append_only", repo):
        folder.mkdir(parents=True)
    (repo / ".murmurent.yaml").write_text("lab: synthetic\n", encoding="utf-8")
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(lab))
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(data))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    monkeypatch.setenv("MURMURENT_MACHINE_ROLE", "host")
    w = World(tmp_path, repo, lab, data, monkeypatch)
    # Nothing is ever posted for real: every line a loop would send to Slack
    # lands in ``w.posted`` instead.
    from murmurent.core import loop_memo

    def fake_poster(channel_id, text, token=None):
        w.posted.append((channel_id, text))
        return True

    monkeypatch.setattr(loop_memo, "SLACK_POSTER", fake_poster)
    monkeypatch.setattr(loop_memo, "SLACK_TOKEN", "SYNTHETIC-token")
    monkeypatch.delenv("MURMURENT_LOOP_SLACK", raising=False)
    w.project()
    w.user("lead")
    w.terminal(True)
    return w


def new_loop(w: World, *args: str) -> None:
    """``loop new``, then the lines a person fills in."""
    w.ok("new", LOOP, "--designated", "@lead", "--designated", "@member",
         "--question", "Does SYNTHETIC compound class X reduce viability at 10 uM?", *args)
    record = w.loop_dir / "loop.md"
    w.edit(record, "budget: ''", "budget: 4000 CAD")
    w.edit(record, "stopping_rule: ''", "stopping_rule: Stop after 3 cycles.")
    (w.loop_dir / "reference_set.csv").write_text(
        "sample_id,what_it_is\nSYNTHETIC_ref_01,a compound of known effect\n", encoding="utf-8")


def fill_design(w: World, cycle: int = 1, assays: str = "[plate_viability]") -> Path:
    """Give every section of the cycle's design a line of content."""
    path = w.loop_dir / f"cycle_{cycle:02d}" / "design.md"
    text = path.read_text(encoding="utf-8")
    text = text.replace("assays: []", f"assays: {assays}")
    text = text.replace("primary_measurement: ''", "primary_measurement: viability at 10 uM")
    text = text.replace("comparisons: {primary_tests: 0, family: '', correction: ''}",
                        "comparisons: {primary_tests: 1, family: one test, "
                        "correction: 'none, because one test'}")
    text = re.sub(r"(## \d+\. [^\n]+\n\n<!--.*?-->\n)", r"\1\nSYNTHETIC content for this section.\n",
                  text, flags=re.S)
    path.write_text(text, encoding="utf-8")
    return path


def audit(w: World, verdict: str = "Pass: SYNTHETIC audit, nothing to fix") -> None:
    report = w.tmp / "audit_report.md"
    report.write_text(f"{verdict}\n\nSYNTHETIC audit report.\n", encoding="utf-8")
    w.ok("audited", LOOP, "--verdict", verdict, "--report", str(report))


def signed_design(w: World) -> None:
    """A loop whose record and first design are signed."""
    new_loop(w)
    w.ok("approve", LOOP, user="lead")
    w.ok("design", LOOP)
    fill_design(w)
    audit(w)
    w.ok("approve", LOOP, "--design", user="member")


PROTOCOL = "protocols/SYNTHETIC_viability.md"


def new_memo(w: World, *args: str, assign: str = "@bench", stage: str = "test",
             assay: str | None = "plate_viability", samples: tuple[str, ...] = ("SYNTHETIC_cmpd_01",),
             fill: bool = True) -> str:
    """``loop memo new`` under a signed design, then the lines a person fills
    in. Returns the memo's identifier."""
    protocol = w.repo / PROTOCOL
    if not protocol.exists():
        protocol.parent.mkdir(parents=True, exist_ok=True)
        protocol.write_text("SYNTHETIC protocol: seed, dose, read at 72 h.\n", encoding="utf-8")
    command = ["memo", "new", LOOP, "--stage", stage, "--assign", assign,
               "--due", "2027-01-15", "--protocol", PROTOCOL]
    if assay:
        command += ["--assay", assay]
    out = w.ok(*command, *args)
    memo_id = re.search(r"memos/(C\d+-[MT]\d+)\.md", out.output).group(1)
    if fill:
        fill_memo(w, memo_id, samples)
    return memo_id


def memo_file(w: World, memo_id: str) -> Path:
    return w.loop_dir / f"cycle_{int(memo_id[1:3]):02d}" / "memos" / f"{memo_id}.md"


def samples_file(w: World, memo_id: str) -> Path:
    """The memo's sample list, wherever its record says it is."""
    from murmurent.core import loop_memo
    return loop_memo.get_memo(w.loop(), memo_id).file("samples")


def fill_memo(w: World, memo_id: str, samples: tuple[str, ...] = ("SYNTHETIC_cmpd_01",)) -> None:
    path = memo_file(w, memo_id)
    text = path.read_text(encoding="utf-8")
    for label in ("Why", "Samples", "Controls", "Return", "Ask first"):
        text = text.replace(f"\n{label}:\n", f"\n{label}: SYNTHETIC line for {label.lower()}.\n")
    path.write_text(text, encoding="utf-8")
    with samples_file(w, memo_id).open("a", encoding="utf-8") as handle:
        for s in samples:
            handle.write(f"{s},SYNTHETIC compound\n")


def memo_to(w: World, state: str, *args: str, **kwargs) -> str:
    """A memo taken as far as ``state``: approved, sent, agreed or in progress."""
    memo_id = new_memo(w, *args, **kwargs)
    steps = [("approve", "member"), ("send", "member"), ("agree", "bench"), ("start", "bench")]
    upto = {"approved": 1, "sent": 2, "agreed": 3, "in progress": 4}[state]
    for act, who in steps[:upto]:
        if act == "approve":
            w.ok("approve", LOOP, "--memo", memo_id, user=who)
        else:
            w.ok("memo", act, memo_id, user=who)
    return memo_id


SAMPLES = ("SYNTHETIC_ref_01", "SYNTHETIC_cmpd_01")
REPORT = """# SYNTHETIC report

## Deviations and observations

SYNTHETIC: plate read 20 minutes late.

## Reading

SYNTHETIC: the compound looks active; moderate trust.
"""


def table_for(w: World, memo_id: str, kind: str = "ok", name: str = "SYNTHETIC_result.csv") -> Path:
    """A returned table for the memo: ``ok``, ``flags`` (a row flagged at the
    bench), ``failed`` (controls that do not separate) or ``bad`` (rows that
    name another memo)."""
    rows = plate(memo_id, samples=SAMPLES, pos=(95.0, 105.0, 100.0) if kind == "failed" else POS)
    if kind == "flags":
        rows[0]["qc"], rows[0]["note"] = "flag", "SYNTHETIC bubble in the well"
    if kind == "bad":
        rows[0]["memo"] = "C09-T9"
    folder = w.tmp / "bench"
    folder.mkdir(exist_ok=True)
    return write_table(folder / name, rows)


def report_file(w: World, text: str = REPORT) -> Path:
    path = w.tmp / "bench" / "SYNTHETIC_report.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def original_file(w: World, name: str = "SYNTHETIC_reader_export.txt",
                  text: str = "SYNTHETIC raw export\n") -> Path:
    path = w.tmp / "bench" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def returned(w: World, kind: str = "ok", *, memo_id: str | None = None, user: str = "bench",
             report: bool = True) -> str:
    """A memo with a result filed. Returns the memo's identifier."""
    memo_id = memo_id or memo_to(w, "in progress")
    args = ["return", memo_id, str(table_for(w, memo_id, kind)),
            "--original", str(original_file(w))]
    if report:
        args += ["--report", str(report_file(w))]
    out = w.run(*args, user=user)
    assert out.exit_code in (0, 1, 3), out.output
    return memo_id


ANALYSIS_BODY = """
## Counts

| Requested | Returned | Excluded | Reason |
|---|---|---|---|
| 2 | 2 | 0 | SYNTHETIC: none excluded |

## Deviations from the design

SYNTHETIC: the plate was read 20 minutes late; no effect expected. {deviations}

## Primary analysis

### With flagged rows kept

SYNTHETIC: viability 0.55 at 10 uM.

### Under the exclusion rules

SYNTHETIC: the same; nothing was excluded.
"""

COMPARISON_BODY = """
## Comparison with the researcher's reading

SYNTHETIC: the researcher read the compound as active, as the analysis does.
"""


def analysis_file(w: World, cycle: int = 1) -> Path:
    return w.loop_dir / f"cycle_{cycle:02d}" / "analysis.md"


def write_analysis(w: World, cycle: int = 1, deviations: str = "", comparison: bool = False) -> None:
    """Fill in the cycle's analysis, keeping its front matter as it stands."""
    path = analysis_file(w, cycle)
    text = path.read_text(encoding="utf-8")
    head = text.split("\n---\n", 1)[0] + "\n---\n"
    head = re.sub(r"exclusions: ''[^\n]*", "exclusions: none", head)
    body = f"\n# Analysis of cycle {cycle}\n" + ANALYSIS_BODY.format(deviations=deviations)
    path.write_text(head + body + (COMPARISON_BODY if comparison else ""), encoding="utf-8")


def closed_memo(w: World, kind: str = "ok", outcome: tuple[str, ...] = ()) -> str:
    """A memo returned and signed off: accepted, or with the flags in ``outcome``."""
    memo_id = returned(w, kind)
    w.ok("memo", "accept", memo_id, *outcome, user="member")
    return memo_id


def analysed(w: World, kind: str = "ok", outcome: tuple[str, ...] = ()) -> str:
    """A cycle with one closed memo, both packs built and its analysis written."""
    memo_id = closed_memo(w, kind, outcome)
    w.ok("analyze", LOOP, user="member")
    write_analysis(w)
    w.ok("analyze", LOOP, "--with-reading", user="member")
    write_analysis(w, comparison=True)
    return memo_id
