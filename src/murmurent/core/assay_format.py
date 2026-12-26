"""
Purpose: Assay formats for lab-in-the-loop projects. An assay format is a
         small YAML file that says, for one kind of assay, which columns a
         returned result table must have, which units and roles it may use,
         which controls every plate needs, and which named plate rules a
         plate must meet. This module reads a format, finds formats (a
         project's own, then the lab's, then the ones shipped with
         murmurent), and checks a returned CSV table against a format.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A format file (``<name>.yaml``); a result table (CSV, UTF-8, comma
       separated); optionally the memo the table answers and the sample
       identifiers that memo asked for.
Output: :class:`AssayFormat` and :class:`FormatFile`; :class:`TableCheck`,
        the result of :func:`check_table`, with a verdict for the table and
        one for each plate.

Nothing here writes a file, changes a table or drops a row. A flagged or
failed row is reported and kept; what to do with it belongs to the analysis
under the design. Guide: ``docs/lab_loop.md``; plan: ``docs/lab_loop_plan.md``.

What each finding leads to, most severe first:

- ``NOT ACCEPTED``: the file does not fit the format. A shared or required
  column is missing; a unit, role, measure or quality mark is not one the
  format knows; a number or date cannot be read; a value is empty although
  ``censor`` says ``none``; two rows have the same row key; a row belongs to
  another memo. The person returning it fixes the file and checks again.
- ``FAILED RUN``: for a plate, when it has too few controls, a control row
  is marked ``fail``, or a plate rule is not met. For the table, when every
  plate failed. One bad plate does not fail five good ones.
- ``OK WITH FLAGS``: a requested sample did not come back; a sample came
  back that was not requested; a row is marked ``flag`` or ``fail``; such a
  row has no note; or some plates failed and others did not. Each is listed.
- ``OK``: none of the above.

A message about a row never contains the row's text. The text is carried
beside it (``detail``) so that a caller working in a protected project can
leave it out.
"""

from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import io
import math
import os
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

#: Columns every result table has, whatever the assay.
SHARED_COLUMNS: tuple[str, ...] = (
    "memo", "sample_id", "role", "measure", "raw_value", "raw_unit", "value",
    "unit", "censor", "plate", "well", "run_id", "instrument", "bio_rep",
    "tech_rep", "qc", "performed_by", "performed_on", "note",
)
#: Shared columns whose cell may never be empty.
ALWAYS_FILLED: tuple[str, ...] = (
    "memo", "sample_id", "role", "measure", "raw_unit", "censor", "plate",
    "bio_rep", "tech_rep", "qc", "performed_by", "performed_on",
)
#: The roles a format has unless it lists its own. ``sample`` is what the
#: memo asked for; ``reference`` is the loop's reference set; the rest are
#: controls.
DEFAULT_ROLES: tuple[str, ...] = (
    "sample", "reference", "positive_control", "negative_control", "blank")
NOT_CONTROLS: tuple[str, ...] = ("sample", "reference")
#: Why a value is, or is not, a plain measured number.
CENSOR_VALUES: tuple[str, ...] = ("none", "below_limit", "above_range", "not_measured")
#: The quality mark the person at the bench gives each row.
QC_VALUES: tuple[str, ...] = ("pass", "flag", "fail")
#: The kinds of value an extra column may hold.
COLUMN_TYPES: tuple[str, ...] = ("text", "number", "integer", "date")
#: The plate rules a format may use. There is no expression language.
PLATE_RULES: tuple[str, ...] = ("z_prime", "control_mean", "control_cv")

VERDICT_OK = "OK"
VERDICT_FLAGS = "OK WITH FLAGS"
VERDICT_FAILED_RUN = "FAILED RUN"
VERDICT_NOT_ACCEPTED = "NOT ACCEPTED"
#: The exit code of ``murmurent assay check`` for each verdict.
EXIT_CODES = {VERDICT_OK: 0, VERDICT_FLAGS: 0, VERDICT_NOT_ACCEPTED: 1, VERDICT_FAILED_RUN: 3}

#: Where formats are kept. A project's own replace the lab's of the same
#: name, and the lab's replace the shipped ones.
PROJECT_FORMAT_DIR = Path("loops") / "assay_formats"
LAB_FORMAT_DIR = Path("assay_formats")
SHIPPED_FORMAT_DIR = Path("templates") / "assay_formats"
SOURCE_PROJECT = "project"
SOURCE_LAB = "lab"
SOURCE_SHIPPED = "murmurent"

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_COLUMN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TOP_KEYS = ("assay", "version", "description", "measures", "row_key", "extra_columns",
             "roles", "required_controls", "plate_rules")
#: A printed list is cut here, with a count of the rest.
MAX_LISTED = 200


class FormatError(Exception):
    """A format that cannot be used: absent, unreadable or malformed. Always a
    refusal: murmurent never falls back to another copy of the same name."""


# --------------------------------------------------------------------------
# The format
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Measure:
    """One thing the assay measures, with the units a row may give."""

    name: str
    raw_units: tuple[str, ...]
    units: tuple[str, ...]


@dataclass(frozen=True)
class ExtraColumn:
    """A column one assay adds to the shared ones."""

    name: str
    type: str = "text"
    required: bool = True
    allowed: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    description: str = ""


@dataclass(frozen=True)
class PlateRule:
    """One named rule a plate must meet. ``on`` is the column the rule reads
    (``column:`` in the file)."""

    rule: str
    measure: str
    on: str = "raw_value"
    role: str = ""               # control_mean, control_cv
    high: str = ""               # z_prime
    low: str = ""                # z_prime
    minimum: float | None = None
    maximum: float | None = None

    def describe(self) -> str:
        bounds = []
        if self.minimum is not None:
            bounds.append(f"at least {_fmt(self.minimum)}")
        if self.maximum is not None:
            bounds.append(f"at most {_fmt(self.maximum)}")
        who = f"{self.high} against {self.low}" if self.rule == "z_prime" else self.role
        return f"{self.rule} of {who} ({self.measure}, {self.on}): {' and '.join(bounds)}"


@dataclass(frozen=True)
class AssayFormat:
    """One assay's result-table format."""

    name: str
    version: int
    description: str = ""
    measures: tuple[Measure, ...] = ()
    row_key: tuple[str, ...] = ()
    extra_columns: tuple[ExtraColumn, ...] = ()
    roles: tuple[str, ...] = DEFAULT_ROLES
    required_controls: tuple[tuple[str, int], ...] = ()
    plate_rules: tuple[PlateRule, ...] = ()

    @property
    def ref(self) -> str:
        return f"{self.name} v{self.version}"

    @property
    def header(self) -> list[str]:
        """The column names of a table in this format: the shared ones, with
        the assay's own after ``role``."""
        at = SHARED_COLUMNS.index("role") + 1
        return [*SHARED_COLUMNS[:at], *(c.name for c in self.extra_columns), *SHARED_COLUMNS[at:]]

    @property
    def controls(self) -> tuple[str, ...]:
        return tuple(r for r in self.roles if r not in NOT_CONTROLS)

    @property
    def key_columns(self) -> list[str]:
        """The columns that together name one row. ``measure`` is always part
        of it, so two measures of one well are two rows."""
        return [*self.row_key, *(() if "measure" in self.row_key else ("measure",))]

    def measure(self, name: str) -> Measure | None:
        return next((m for m in self.measures if m.name == name), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "assay": self.name, "version": self.version, "description": self.description,
            "measures": {m.name: {"raw_unit": list(m.raw_units), "unit": list(m.units)}
                         for m in self.measures},
            "row_key": list(self.row_key),
            "extra_columns": [{"name": c.name, "type": c.type, "required": c.required,
                               "allowed": list(c.allowed), "min": c.minimum, "max": c.maximum,
                               "description": c.description} for c in self.extra_columns],
            "roles": list(self.roles),
            "required_controls": dict(self.required_controls),
            "plate_rules": [{"rule": r.rule, "measure": r.measure, "column": r.on, "role": r.role,
                             "high": r.high, "low": r.low, "min": r.minimum, "max": r.maximum}
                            for r in self.plate_rules],
            "header": self.header,
        }


@dataclass
class FormatFile:
    """A format file as found: where, from which source, its fingerprint, and
    either the format or what is wrong with the file."""

    path: Path
    source: str = ""
    sha256: str = ""
    format: AssayFormat | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.format is not None and not self.problems

    @property
    def name(self) -> str:
        return self.format.name if self.format else self.path.stem


def _fmt(n: float) -> str:
    return repr(int(n)) if float(n) == int(n) else f"{n:.6g}"


def _number(value: Any) -> float | None:
    """``value`` as a finite number, or None. True and False are not numbers."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _text_list(value: Any) -> list[str] | None:
    """A YAML list of plain values as strings; None when it is not a list."""
    if value is None:
        return []
    if not isinstance(value, list):
        return None
    return [str(v).strip() for v in value if v is not None and str(v).strip()]


def format_from_dict(raw: Any, *, stem: str = "") -> tuple[AssayFormat | None, list[str]]:
    """Build a format from parsed YAML. Returns the format (None when the file
    cannot be used at all) and every problem found, as plain sentences."""
    if not isinstance(raw, dict):
        return None, ["the file must be a list of named settings (assay:, version:, ...)"]
    problems: list[str] = []
    for key in raw:
        if key not in _TOP_KEYS:
            problems.append(f"`{key}` is not a setting of an assay format "
                            f"(the settings are {', '.join(_TOP_KEYS)})")

    name = str(raw.get("assay") or "").strip()
    if not _NAME_RE.match(name):
        problems.append("`assay` must be a name in lower case letters, digits and "
                        "underscores, starting with a letter")
    elif stem and name != stem:
        problems.append(f"`assay` is {name!r} and the file is {stem}.yaml; they must match")
    version = raw.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        problems.append("`version` must be a whole number, 1 or more")
        version = 0

    measures: list[Measure] = []
    raw_measures = raw.get("measures")
    if not isinstance(raw_measures, dict) or not raw_measures:
        problems.append("`measures` must name at least one thing the assay measures, "
                        "each with `raw_unit` and `unit`")
    else:
        for mname, spec in raw_measures.items():
            mname = str(mname).strip()
            if not _NAME_RE.match(mname):
                problems.append(f"measure {mname!r}: a name in lower case letters, digits "
                                "and underscores is needed")
                continue
            spec = spec if isinstance(spec, dict) else {}
            raw_units, units = _text_list(spec.get("raw_unit")), _text_list(spec.get("unit"))
            if not raw_units:
                problems.append(f"measure {mname}: `raw_unit` must list at least one unit "
                                "of the raw signal")
            if not units:
                problems.append(f"measure {mname}: `unit` must list at least one unit of the value")
            measures.append(Measure(mname, tuple(raw_units or ()), tuple(units or ())))

    extras: list[ExtraColumn] = []
    raw_extra = raw.get("extra_columns")
    if raw_extra is not None and not isinstance(raw_extra, list):
        problems.append("`extra_columns` must be a list")
        raw_extra = []
    for i, spec in enumerate(raw_extra or [], start=1):
        if not isinstance(spec, dict):
            problems.append(f"extra column {i}: must have a `name` and a `type`")
            continue
        cname = str(spec.get("name") or "").strip()
        ctype = str(spec.get("type") or "text").strip()
        if not _COLUMN_RE.match(cname):
            problems.append(f"extra column {i}: `name` must be letters, digits and underscores")
            continue
        if cname in SHARED_COLUMNS:
            problems.append(f"extra column {cname}: every table already has a column of that name")
            continue
        if cname in [c.name for c in extras]:
            problems.append(f"extra column {cname}: listed twice")
            continue
        if ctype not in COLUMN_TYPES:
            problems.append(f"extra column {cname}: `type` must be one of {', '.join(COLUMN_TYPES)}")
            ctype = "text"
        allowed = _text_list(spec.get("allowed"))
        if allowed is None:
            problems.append(f"extra column {cname}: `allowed` must be a list")
        lo, hi = spec.get("min"), spec.get("max")
        for label, bound in (("min", lo), ("max", hi)):
            if bound is not None and (_number(bound) is None or ctype not in ("number", "integer")):
                problems.append(f"extra column {cname}: `{label}` must be a number, on a "
                                "number or integer column")
        required = spec.get("required", True)
        if not isinstance(required, bool):
            problems.append(f"extra column {cname}: `required` must be true or false")
            required = True
        extras.append(ExtraColumn(cname, ctype, required, tuple(allowed or ()),
                                  _number(lo), _number(hi),
                                  str(spec.get("description") or "").strip()))

    roles = _text_list(raw.get("roles"))
    if roles is None:
        problems.append("`roles` must be a list")
        roles = []
    roles = roles or list(DEFAULT_ROLES)
    for r in roles:
        if not _NAME_RE.match(r):
            problems.append(f"role {r!r}: a name in lower case letters, digits and "
                            "underscores is needed")
    if "sample" not in roles:
        problems.append("`roles` must include `sample`")
    controls = [r for r in roles if r not in NOT_CONTROLS]

    all_columns = [*SHARED_COLUMNS, *(c.name for c in extras)]
    row_key = _text_list(raw.get("row_key"))
    if row_key is None:
        problems.append("`row_key` must be a list of column names")
        row_key = []
    row_key = row_key or ["sample_id", "plate", "bio_rep", "tech_rep"]
    for col in row_key:
        if col not in all_columns:
            problems.append(f"`row_key` names {col!r}, which is not a column of this format")
        elif col in [c.name for c in extras if not c.required]:
            problems.append(f"`row_key` names {col!r}, which a row may leave empty; "
                            "make it `required: true`")

    required_controls: list[tuple[str, int]] = []
    raw_rc = raw.get("required_controls")
    if raw_rc is not None and not isinstance(raw_rc, dict):
        problems.append("`required_controls` must give a number of rows for each control role")
        raw_rc = {}
    for role, n in (raw_rc or {}).items():
        role = str(role).strip()
        if role not in controls:
            problems.append(f"`required_controls` names {role!r}, which is not a control "
                            f"role of this format ({', '.join(controls) or 'it has none'})")
            continue
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            problems.append(f"`required_controls` for {role}: a whole number, 1 or more, is needed")
            continue
        required_controls.append((role, n))

    rules: list[PlateRule] = []
    raw_rules = raw.get("plate_rules")
    if raw_rules is not None and not isinstance(raw_rules, list):
        problems.append("`plate_rules` must be a list")
        raw_rules = []
    measure_names = [m.name for m in measures]
    for i, spec in enumerate(raw_rules or [], start=1):
        where = f"plate rule {i}"
        if not isinstance(spec, dict):
            problems.append(f"{where}: must name a `rule`")
            continue
        rule = str(spec.get("rule") or "").strip()
        if rule not in PLATE_RULES:
            problems.append(f"{where}: `rule` must be one of {', '.join(PLATE_RULES)}; "
                            "there are no others")
            continue
        where = f"plate rule {i} ({rule})"
        # The setting is `column`, not `on`: YAML reads a bare `on` as true.
        known = {"rule", "measure", "column", "min", "max",
                 *(("high", "low") if rule == "z_prime" else ("role",))}
        for key in spec:
            if key not in known:
                problems.append(f"{where}: `{key}` is not a setting of this rule")
        measure = str(spec.get("measure") or "").strip()
        if not measure and len(measure_names) == 1:
            measure = measure_names[0]
        if measure not in measure_names:
            problems.append(f"{where}: `measure` must name one of the format's measures"
                            + ("" if measure else " (it has more than one)"))
        on = str(spec.get("column") or "raw_value").strip()
        if on not in ("raw_value", "value"):
            problems.append(f"{where}: `column` must be raw_value or value")
        lo, hi = spec.get("min"), spec.get("max")
        for label, bound in (("min", lo), ("max", hi)):
            if bound is not None and _number(bound) is None:
                problems.append(f"{where}: `{label}` must be a number")
        high = str(spec.get("high") or "").strip()
        low = str(spec.get("low") or "").strip()
        role = str(spec.get("role") or "").strip()
        named = (high, low) if rule == "z_prime" else (role,)
        for r in named:
            if r not in controls:
                problems.append(f"{where}: {r!r} is not a control role of this format"
                                if r else f"{where}: a control role is missing "
                                f"({'`high` and `low`' if rule == 'z_prime' else '`role`'})")
        if rule == "z_prime" and (_number(lo) is None or hi is not None):
            problems.append(f"{where}: needs `min` (the lowest Z prime a plate may have) "
                            "and takes no `max`")
        if rule == "z_prime" and high and high == low:
            problems.append(f"{where}: `high` and `low` must be two different control roles")
        if rule == "z_prime":
            needed = dict(required_controls)
            for r in dict.fromkeys(n for n in named if n in controls):
                if needed.get(r, 0) < Z_PRIME_MIN_WELLS:
                    problems.append(
                        f"{where}: Z prime needs at least {Z_PRIME_MIN_WELLS} wells of each "
                        f"control, so `required_controls` must ask for {Z_PRIME_MIN_WELLS} or "
                        f"more of {r} (it asks for {needed.get(r, 0)}). With two wells almost "
                        "any plate scores near 1")
        if rule == "control_cv" and (_number(hi) is None or lo is not None):
            problems.append(f"{where}: needs `max` (the highest coefficient of variation "
                            "a plate may have) and takes no `min`")
        if rule == "control_mean" and _number(lo) is None and _number(hi) is None:
            problems.append(f"{where}: needs `min`, `max` or both")
        rules.append(PlateRule(rule, measure, on, role, high, low, _number(lo), _number(hi)))

    if not name or not version or not measures:
        return None, problems
    return AssayFormat(
        name=name, version=int(version), description=" ".join(str(raw.get("description") or "").split()),
        measures=tuple(measures), row_key=tuple(row_key), extra_columns=tuple(extras),
        roles=tuple(roles), required_controls=tuple(required_controls),
        plate_rules=tuple(rules)), problems


def load_format_file(path: str | Path, source: str = "") -> FormatFile:
    """Read one format file. Never raises: what is wrong is in ``problems``."""
    p = Path(path)
    out = FormatFile(path=p, source=source)
    try:
        data = p.read_bytes()
    except OSError as exc:
        out.problems.append(f"the file could not be read ({exc.__class__.__name__})")
        return out
    out.sha256 = hashlib.sha256(data).hexdigest()
    try:
        raw = yaml.safe_load(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        out.problems.append("the file is not UTF-8 text")
        return out
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        at = f" near line {mark.line + 1}" if mark is not None else ""
        out.problems.append(f"the file is not valid YAML{at}")
        return out
    if raw is None:
        out.problems.append("the file is empty")
        return out
    out.format, out.problems = format_from_dict(raw, stem=p.stem)
    return out


def is_format_name(name: Any) -> bool:
    """True when ``name`` can name a format."""
    return bool(_NAME_RE.match(str(name or "")))


# --------------------------------------------------------------------------
# Finding formats
# --------------------------------------------------------------------------

def format_dirs(repo: Path | None = None,
                env: dict[str, str] | None = None) -> list[tuple[str, Path]]:
    """The folders formats are read from, first match wins: the project's
    ``loops/assay_formats/``, the lab records repository's ``assay_formats/``,
    then the formats shipped with murmurent. A folder that cannot be worked
    out (no lab records on this machine, say) is left out."""
    env = os.environ if env is None else env
    out: list[tuple[str, Path]] = []
    if repo is not None:
        out.append((SOURCE_PROJECT, Path(repo) / PROJECT_FORMAT_DIR))
    try:
        from .repo import lab_mgmt_repo_root
        out.append((SOURCE_LAB, lab_mgmt_repo_root(env) / LAB_FORMAT_DIR))
    except Exception:  # noqa: BLE001 - no lab records is a normal answer
        pass
    try:
        from .commons import commons_root
        out.append((SOURCE_SHIPPED, commons_root() / SHIPPED_FORMAT_DIR))
    except Exception:  # noqa: BLE001
        pass
    return out


def find_formats(repo: Path | None = None, env: dict[str, str] | None = None,
                 *, include_replaced: bool = False) -> list[FormatFile]:
    """Every format this project can use, by name. A name found in an earlier
    folder replaces the same name in a later one; ``include_replaced`` lists
    the replaced ones too, after the one in use."""
    found: list[FormatFile] = []
    taken: set[str] = set()
    for source, folder in format_dirs(repo, env):
        try:
            files = sorted(p for p in folder.glob("*.yaml") if p.is_file())
        except OSError:
            continue
        for p in files:
            if p.stem in taken and not include_replaced:
                continue
            found.append(load_format_file(p, source))
            taken.add(p.stem)
    found.sort(key=lambda f: f.path.stem)
    return found


def stray_format_files(repo: Path | None = None,
                       env: dict[str, str] | None = None) -> list[tuple[Path, str, str]]:
    """What sits in the project's or the lab's format folder, looks like a
    format, and is not read as one: a name ending in ``.yml``, a name with
    capitals, a link that leads nowhere, a folder. For each, the path, the
    format it seems to be meant as, and why it is not read. Without this a
    project's own format would be passed over in silence and the lab's or
    the shipped one of the same name used in its place."""
    out: list[tuple[Path, str, str]] = []
    for source, folder in format_dirs(repo, env):
        if source == SOURCE_SHIPPED:
            continue
        try:
            entries = sorted(folder.iterdir()) if folder.is_dir() else []
        except OSError:
            continue
        for p in entries:
            if p.suffix.lower() not in (".yaml", ".yml"):
                continue
            if p.suffix == ".yaml" and _NAME_RE.match(p.stem) and p.is_file():
                continue                    # a format, read as one
            if p.is_symlink() and not p.exists():
                why = "it is a link that leads nowhere"
            elif p.is_dir():
                why = "it is a folder"
            elif p.suffix != ".yaml":
                why = f"its name ends in {p.suffix}, and a format's file ends in .yaml"
            elif not _NAME_RE.match(p.stem):
                why = ("a format's name is lower case letters, digits and underscores, "
                       "starting with a letter")
            else:
                why = "it is not a file"
            out.append((p, p.stem.lower(), why))
    return out


def resolve_format(name: str, repo: Path | None = None,
                   env: dict[str, str] | None = None) -> FormatFile | None:
    """The file that ``assay: <name>`` means here: the first of project, lab
    and shipped that has ``<name>.yaml``. None when none has it. The file is
    returned as found, problems included: a broken copy is never skipped in
    favour of a later one."""
    name = str(name or "").strip()
    if not _NAME_RE.match(name):
        return None
    for source, folder in format_dirs(repo, env):
        p = folder / f"{name}.yaml"
        try:
            if p.is_file():
                return load_format_file(p, source)
        except OSError:
            continue
    return None


def require_format(name: str, repo: Path | None = None,
                   env: dict[str, str] | None = None) -> FormatFile:
    """As :func:`resolve_format`, but a missing or malformed file is a
    :class:`FormatError`. Use it wherever a result depends on the format."""
    for path, means, why in stray_format_files(repo, env):
        if means == str(name or "").strip().lower():
            raise FormatError(
                f"{path} looks like the assay format {means} and is not read as one: {why}. "
                + ("Take it away, or put the format's file in its place. "
                   if path.name == f"{means}.yaml"
                   else f"Rename it to {means}.yaml in the same folder, or take it away. ")
                + "While it is there murmurent does not use another copy of that format in "
                  "its place.")
    found = resolve_format(name, repo, env)
    if found is None:
        raise FormatError(f"there is no assay format called {str(name)!r} "
                          "(`murmurent assay list` shows the ones there are)")
    if not found.ok:
        raise FormatError(
            f"the assay format {found.path} cannot be used: " + "; ".join(found.problems)
            + ". It is the copy in use here (" + found.source + "), so murmurent does not "
            "fall back to another one. Fix the file, then run the command again.")
    return found


def new_format_text(name: str) -> str:
    """A commented starting point for a new format called ``name``."""
    return _TEMPLATE.replace("NAME", name)


_TEMPLATE = """\
# An assay format: what a returned result table for this assay must look
# like. murmurent uses it twice: to tell the person doing the work what to
# send back, and to check the file they return. Guide: docs/lab_loop.md.
#
# Every table already has these columns, so do not list them below:
#   memo, sample_id, role, measure, raw_value, raw_unit, value, unit, censor,
#   plate, well, run_id, instrument, bio_rep, tech_rep, qc, performed_by,
#   performed_on, note

assay: NAME                 # must match this file's name (NAME.yaml)
version: 1                  # raise it whenever the columns, units or rules change
description: >
  One or two sentences on what this assay measures and when to use this format.

# What is measured. raw_unit is the unit of the instrument's own signal,
# which every row must give; unit is the unit of the worked-out value.
measures:
  replace_me: {raw_unit: [replace_me], unit: [replace_me]}

# The columns that together name one row. Two rows with the same values in
# all of them are refused as duplicates.
row_key: [sample_id, plate, bio_rep, tech_rep]

# Columns this assay adds. Delete the example and write your own.
extra_columns:
  - {name: dose_uM, type: number, required: true, min: 0}   # text, number, integer or date

roles: [sample, reference, positive_control, negative_control, blank]

# How many rows of each control every plate needs.
required_controls: {negative_control: 3, positive_control: 3}

# Rules every plate must meet, from a fixed list: z_prime, control_mean,
# control_cv. A plate that does not meet one is a failed run for that plate.
# A rule reads the raw signal unless it says `column: value`.
#
# z_prime: `high` is the control that reads HIGH in the column the rule
# reads, and `low` the one that reads low. That is about the signal, not the
# biology: in an assay where the kill control gives the larger number, write
# `high: positive_control, low: negative_control`. A plate where the `high`
# control does not read above the `low` one fails the rule, whatever its
# score: the controls read the wrong way round.
# z_prime needs at least 3 wells of each control, so required_controls must
# ask for 3 or more of both. Three is the least that can be worked out, and
# it is a starting point, not a recommendation: with so few wells a poor
# plate often passes by chance (with a true Z prime of 0.2, about one plate
# in four clears a limit of 0.5 on 3 wells per control, and about one in
# thirty on 8). Eight or more per control is where the limit starts to mean
# something. A control whose wells all read the same number is flagged.
plate_rules:
  - {rule: z_prime, high: negative_control, low: positive_control, min: 0.5}
  - {rule: control_cv, role: negative_control, max: 0.15}
"""


# --------------------------------------------------------------------------
# The three plate rules
# --------------------------------------------------------------------------

#: The fewest wells of each control the ``z_prime`` rule is worked out from.
#: Three is the least that says anything; see the template's comment.
Z_PRIME_MIN_WELLS = 3


def z_prime(high: list[float], low: list[float]) -> float | None:
    """Z prime of two sets of control readings: ``1 - 3 (sd_high + sd_low) /
    |mean_high - mean_low|``, with the sample standard deviation. None when it
    cannot be worked out (fewer than two readings in a set, or equal means).

    The number is the same whichever set is called high: it measures the gap
    and not its direction. Whether the controls read the right way round is
    a separate question, asked by ``z_prime_reason`` where the rule is
    applied. (Dropping the absolute value would not ask it: a plate read the
    wrong way round would then score above 1 and pass any lower limit.)"""
    if len(high) < 2 or len(low) < 2:
        return None
    gap = abs(statistics.fmean(high) - statistics.fmean(low))
    if gap == 0:
        return None
    return 1.0 - 3.0 * (statistics.stdev(high) + statistics.stdev(low)) / gap


def z_prime_reason(high: list[float], low: list[float], high_role: str, low_role: str) -> str:
    """Why the ``z_prime`` rule cannot be met on a plate whatever its limit,
    or "". ``high`` and ``low`` are the readings of the two controls in the
    column the rule reads. Too few wells, or a ``high`` control whose mean is
    not above the ``low`` control's: the controls read the wrong way round
    (the cells in vehicle dead and the killed ones alive, say), or level."""
    for role, values in ((high_role, high), (low_role, low)):
        if len(values) < Z_PRIME_MIN_WELLS:
            return (f"it needs at least {Z_PRIME_MIN_WELLS} usable {role} wells and this "
                    f"plate has {len(values)}")
    if statistics.fmean(high) <= statistics.fmean(low):
        return (f"the controls read the wrong way round: the mean of {high_role} "
                f"({statistics.fmean(high):.4g}) is not above the mean of {low_role} "
                f"({statistics.fmean(low):.4g}), and the format says {high_role} reads high")
    return ""


def identical_controls(*sets: list[float]) -> bool:
    """True when the readings of one control are all the same number: a
    spread of exactly zero. A saturated reader, values copied down a column,
    or censored readings counted at their bound all look like this, and all
    of them make a plate score a perfect Z prime it has not earned."""
    return any(len(values) >= 2 and statistics.stdev(values) == 0 for values in sets)


def control_mean(values: list[float]) -> float | None:
    """The mean of a control's readings; None with no readings."""
    return statistics.fmean(values) if values else None


def control_cv(values: list[float]) -> float | None:
    """Coefficient of variation of a control's readings: sample standard
    deviation over the size of the mean. None with fewer than two readings or
    a mean of zero."""
    if len(values) < 2:
        return None
    mean = statistics.fmean(values)
    if mean == 0:
        return None
    return statistics.stdev(values) / abs(mean)


# --------------------------------------------------------------------------
# Checking a table
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Problem:
    """One thing that makes a table ``NOT ACCEPTED``. ``line`` is the line in
    the file (the header is line 1); 0 means the whole file. ``detail`` is the
    text found there, kept apart so that it can be left unprinted."""

    line: int
    column: str
    message: str
    detail: str = ""

    def text(self, *, show_values: bool = True) -> str:
        where = (f"line {self.line}" if self.line else "the file")
        if self.column:
            where += f", column {self.column}"
        found = f" (found {self.detail!r})" if self.detail and show_values else ""
        return f"{where}: {self.message}{found}"

    def __str__(self) -> str:
        return self.text()


@dataclass(frozen=True)
class Flag:
    """One thing listed under ``OK WITH FLAGS``. ``kind`` is one of
    ``not_returned``, ``not_requested``, ``row_flag``, ``row_fail``,
    ``no_note``, ``plate_failed``."""

    kind: str
    message: str
    line: int = 0
    detail: str = ""

    def text(self, *, show_values: bool = True) -> str:
        where = f"line {self.line}: " if self.line else ""
        found = f" ({self.detail})" if self.detail and show_values else ""
        return f"{where}{self.message}{found}"


@dataclass
class PlateResult:
    """One plate's verdict, and for a failed plate why."""

    plate: str
    rows: int = 0
    reasons: list[str] = field(default_factory=list)
    flagged: int = 0

    @property
    def verdict(self) -> str:
        if self.reasons:
            return VERDICT_FAILED_RUN
        return VERDICT_FLAGS if self.flagged else VERDICT_OK


@dataclass
class TableCheck:
    """What :func:`check_table` found."""

    assay: str
    version: int
    path: str
    memo: str = ""
    rows: int = 0
    problems: list[Problem] = field(default_factory=list)
    plates: list[PlateResult] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    unknown_columns: list[str] = field(default_factory=list)
    requested: int = 0
    returned_of_requested: int = 0
    samples_returned: int = 0

    @property
    def verdict(self) -> str:
        if self.problems:
            return VERDICT_NOT_ACCEPTED
        if self.plates and all(p.reasons for p in self.plates):
            return VERDICT_FAILED_RUN
        if self.flags:
            return VERDICT_FLAGS
        return VERDICT_OK

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.verdict]

    def add(self, line: int, column: str, message: str, detail: str = "") -> None:
        self.problems.append(Problem(line, column, message, detail))

    def counts(self) -> dict[str, int]:
        """The numbers a record may hold: no row text."""
        by = {k: sum(1 for f in self.flags if f.kind == k)
              for k in ("not_returned", "not_requested", "row_flag", "row_fail", "no_note")}
        return {"rows": self.rows, "plates": len(self.plates),
                "plates_failed": sum(1 for p in self.plates if p.reasons),
                "requested": self.requested, "returned_of_requested": self.returned_of_requested,
                "samples_returned": self.samples_returned, "problems": len(self.problems), **by}

    def to_dict(self, *, show_values: bool = True) -> dict[str, Any]:
        return {
            "assay": self.assay, "version": self.version,
            "file": self.path if show_values else "",
            "memo": self.memo, "verdict": self.verdict, "counts": self.counts(),
            "problems": [{"line": p.line, "column": p.column, "message": p.message,
                          **({"found": p.detail} if show_values and p.detail else {})}
                         for p in self.problems],
            "plates": [{"plate": p.plate if show_values else f"plate {i}", "verdict": p.verdict,
                        "rows": p.rows, "reasons": list(p.reasons)}
                       for i, p in enumerate(self.plates, start=1)],
            "flags": [{"kind": f.kind, "line": f.line, "message": f.message,
                       **({"found": f.detail} if show_values and f.detail else {})}
                      for f in self.flags],
            "unknown_columns": list(self.unknown_columns) if show_values else len(self.unknown_columns),
        }


#: Characters that change what a terminal shows without being text: control
#: characters (the escape that starts a colour or cursor sequence among
#: them), and the marks that reverse the direction of what follows.
_NOT_PRINTABLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def printable(text: Any, *, lines: bool = False) -> str:
    """``text`` made safe to print. Anything taken from a returned table, a
    file's name or a report goes through here first: a cell can hold the
    escape sequences that clear a screen or rewrite the line above it. Each
    such character becomes ``?``. A tab becomes a space, and so does a line
    break unless ``lines`` is set."""
    text = str(text).replace("\t", " ")
    if not lines:
        text = text.replace("\r", " ").replace("\n", " ")
    else:
        text = text.replace("\r", " ")
    return _NOT_PRINTABLE.sub("?", text)


def not_text(path: Path) -> str:
    """Why a file cannot be read as UTF-8 text, as the end of a sentence
    beginning "The table"; "" when it can. A spreadsheet's "Unicode text" is
    UTF-16, which holds a zero byte in every ordinary character."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        return f"could not be read ({exc.__class__.__name__})"
    if b"\x00" in data:
        return ("is not UTF-8 text (it holds zero bytes: a workbook, or text saved as UTF-16, "
                "which a spreadsheet calls \"Unicode text\")")
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "is not UTF-8 text"
    return ""


def read_table(path: Path) -> tuple[list[str], list[tuple[int, list[str]]], str]:
    """The header, the rows that hold anything (with their line numbers), and
    a sentence saying why the file could not be read, or ""."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        return [], [], f"the file could not be read ({exc.__class__.__name__})"
    if b"\x00" in data:
        return [], [], ("the file is not a text file (an Excel workbook, perhaps); "
                        "save it as CSV, UTF-8")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [], "the file is not UTF-8 text; save it as CSV with UTF-8 encoding"
    reader = csv.reader(io.StringIO(text, newline=""))
    header: list[str] | None = None
    rows: list[tuple[int, list[str]]] = []
    try:
        for cells in reader:
            if not any(c.strip() for c in cells):
                continue                      # a blank line, anywhere in the file
            if header is None:
                header = [c.strip() for c in cells]
            else:
                rows.append((reader.line_num, [c.strip() for c in cells]))
    except csv.Error:
        # Not the error's own text: only that it happened, and on which line.
        return [], [], f"the file could not be read as CSV (near line {reader.line_num})"
    if header is None:
        return [], [], "the file is empty"
    # A spreadsheet often saves empty columns at the right edge as trailing
    # commas. Empty cells there carry nothing, so they are dropped.
    while header and not header[-1]:
        header.pop()
    for _line, cells in rows:
        while len(cells) > len(header) and not cells[-1]:
            cells.pop()
    return header, rows, ""


def _canonical(value: str, ctype: str) -> str:
    """A value in the one spelling used to compare keys: 10, 10.0 and 1e1 are
    one dose."""
    if ctype in ("number", "integer"):
        n = _number(value)
        if n is not None:
            return repr(int(n)) if n == int(n) else repr(n)
    return value.strip()


def _parse_date(value: str) -> _dt.date | None:
    if not _DATE_RE.match(value.strip()):
        return None
    try:
        return _dt.date.fromisoformat(value.strip())
    except ValueError:
        return None


def _typed_problem(value: str, ctype: str) -> str:
    """Why ``value`` is not a ``ctype``, or ""."""
    if ctype == "number" and _number(value) is None:
        return "not a number" + ("; write the decimal with a point" if "," in value else "")
    if ctype == "integer":
        n = _number(value)
        if n is None or n != int(n) or not re.match(r"^[+-]?\d+$", value.strip()):
            return "not a whole number"
    if ctype == "date" and _parse_date(value) is None:
        return "not a date written as YYYY-MM-DD"
    return ""


def read_sample_ids(path: str | Path) -> tuple[list[str], str]:
    """The identifiers in a memo's sample list (a CSV with a ``sample_id``
    column), in order and without repeats, and a sentence when the file cannot
    be used."""
    header, rows, why = read_table(Path(path))
    if why:
        return [], f"the sample list {Path(path).name}: {why}"
    if "sample_id" not in header:
        return [], f"the sample list {Path(path).name} has no `sample_id` column"
    at = header.index("sample_id")
    seen: list[str] = []
    for _line, cells in rows:
        sid = cells[at] if at < len(cells) else ""
        if sid and sid not in seen:
            seen.append(sid)
    return seen, ""


def check_table(fmt: AssayFormat, csv_path: str | Path, memo: str | None = None,
                requested: list[str] | None = None) -> TableCheck:
    """Check a returned table against ``fmt``. Never raises for a bad file,
    and never refuses: the answer is always a verdict.

    ``memo`` is the memo the table answers; a row naming another is refused.
    ``requested`` is the sample identifiers the memo asked for; with it, a
    sample that did not come back, and one that came back unasked, are listed.
    """
    path = Path(csv_path)
    out = TableCheck(assay=fmt.name, version=fmt.version, path=str(path), memo=memo or "",
                     requested=len(requested or []))
    header, rows, why = read_table(path)
    if why:
        out.add(0, "", why)
        return out
    out.rows = len(rows)

    if len(header) == 1 and (";" in header[0] or "\t" in header[0]):
        out.add(1, "", "the columns are not separated by commas; save the file as "
                       "comma-separated CSV")
        return out
    seen: set[str] = set()
    for h in header:
        if not h:
            out.add(1, "", "a column has no name")
        elif h in seen:
            # A name the format knows is the format's own word. Any other
            # name is text from the table, and goes where it can be withheld.
            if h in fmt.header:
                out.add(1, h, "the column appears twice")
            else:
                out.add(1, "", "a column the format does not know appears twice", h)
        seen.add(h)
    extra_by_name = {c.name: c for c in fmt.extra_columns}
    for col in fmt.header:
        if col not in seen:
            out.add(1, col, "the column is missing")
    out.unknown_columns = [h for h in header if h and h not in fmt.header]
    if out.problems:
        return out
    if not rows:
        out.add(0, "", "the file has a header and no rows")
        return out

    col = {name: header.index(name) for name in fmt.header}
    key_cols = fmt.key_columns
    key_seen: dict[tuple[str, ...], int] = {}
    plates: dict[str, PlateResult] = {}
    readings: dict[tuple[str, str, str, str], list[float]] = {}   # plate, measure, role, column
    control_rows: dict[tuple[str, str, str], int] = {}            # plate, measure, role
    measures_on: dict[str, set[str]] = {}
    returned_ids: set[str] = set()
    today = _dt.date.today()

    for line, cells in rows:
        if len(cells) > len(header):
            out.add(line, "", f"the row has {len(cells)} cells and the header has "
                              f"{len(header)} columns (a comma inside a note needs the "
                              "note in double quotes)")
            continue
        cells = cells + [""] * (len(header) - len(cells))

        def cell(name: str) -> str:
            return cells[col[name]]

        for name in ALWAYS_FILLED:
            if not cell(name):
                out.add(line, name, "the cell is empty"
                        + ("; write none when the value was measured" if name == "censor" else ""))
        if memo and cell("memo") and cell("memo") != memo:
            out.add(line, "memo", f"the row belongs to another memo, not {memo}", cell("memo"))

        role, measure_name = cell("role"), cell("measure")
        if role and role not in fmt.roles:
            out.add(line, "role", f"not a role of this format ({', '.join(fmt.roles)})", role)
        measure = fmt.measure(measure_name)
        if measure_name and measure is None:
            out.add(line, "measure", "not a measure of this format "
                    f"({', '.join(m.name for m in fmt.measures)})", measure_name)
        censor = cell("censor")
        if censor and censor not in CENSOR_VALUES:
            out.add(line, "censor", f"must be one of {', '.join(CENSOR_VALUES)}", censor)
        qc = cell("qc")
        if qc and qc not in QC_VALUES:
            out.add(line, "qc", f"must be one of {', '.join(QC_VALUES)}", qc)

        raw_value = value = None
        if cell("raw_value"):
            raw_value = _number(cell("raw_value"))
            if raw_value is None:
                out.add(line, "raw_value", _typed_problem(cell("raw_value"), "number"),
                        cell("raw_value"))
        elif censor != "not_measured":
            out.add(line, "raw_value", "the raw signal is empty; every measured row "
                                       "gives it (censor not_measured is the exception)")
        if cell("value"):
            value = _number(cell("value"))
            if value is None:
                out.add(line, "value", _typed_problem(cell("value"), "number"), cell("value"))
        elif censor == "none":
            out.add(line, "value", "the value is empty and censor says none")
        if measure is not None:
            if cell("raw_unit") and cell("raw_unit") not in measure.raw_units:
                out.add(line, "raw_unit", "not a raw unit of this measure "
                        f"({', '.join(measure.raw_units)})", cell("raw_unit"))
            if cell("unit") and cell("unit") not in measure.units:
                out.add(line, "unit", f"not a unit of this measure ({', '.join(measure.units)})",
                        cell("unit"))
            elif cell("value") and not cell("unit"):
                out.add(line, "unit", "the value has no unit")
        for name in ("bio_rep", "tech_rep"):
            if cell(name):
                why_not = _typed_problem(cell(name), "integer")
                if why_not or int(float(cell(name))) < 1:
                    out.add(line, name, why_not or "must be 1 or more", cell(name))
        if cell("performed_on"):
            when = _parse_date(cell("performed_on"))
            if when is None:
                out.add(line, "performed_on", "not a date written as YYYY-MM-DD",
                        cell("performed_on"))
            elif when > today:
                out.add(line, "performed_on", "the date is in the future", cell("performed_on"))
        for c in fmt.extra_columns:
            v = cell(c.name)
            if not v:
                if c.required:
                    out.add(line, c.name, "the cell is empty")
                continue
            why_not = _typed_problem(v, c.type)
            if why_not:
                out.add(line, c.name, why_not, v)
                continue
            if c.allowed and v not in c.allowed:
                out.add(line, c.name, f"must be one of {', '.join(c.allowed)}", v)
            n = _number(v) if c.type in ("number", "integer") else None
            if n is not None and c.minimum is not None and n < c.minimum:
                out.add(line, c.name, f"below the smallest value allowed ({_fmt(c.minimum)})", v)
            if n is not None and c.maximum is not None and n > c.maximum:
                out.add(line, c.name, f"above the largest value allowed ({_fmt(c.maximum)})", v)
        for name in fmt.row_key:
            if name not in ALWAYS_FILLED and name not in extra_by_name and not cell(name):
                out.add(line, name, "the cell is empty and the column is part of the row key")

        key = tuple(_canonical(cell(k), extra_by_name[k].type if k in extra_by_name
                               else ("integer" if k in ("bio_rep", "tech_rep") else "text"))
                    for k in key_cols)
        if all(key):
            if key in key_seen:
                out.add(line, "", f"the same row key as line {key_seen[key]} "
                                  f"({', '.join(key_cols)})")
            else:
                key_seen[key] = line

        plate = cell("plate")
        if not plate:
            continue
        result = plates.setdefault(plate, PlateResult(plate))
        result.rows += 1
        is_control = role in fmt.controls
        if measure is not None:
            measures_on.setdefault(plate, set()).add(measure.name)
        if is_control and measure is not None:
            if qc == "fail":
                result.reasons.append(f"a {role} row is marked fail (line {line})")
            else:
                control_rows[(plate, measure.name, role)] = \
                    control_rows.get((plate, measure.name, role), 0) + 1
                if censor != "not_measured":       # a censored reading counts at its bound
                    for column, number in (("raw_value", raw_value), ("value", value)):
                        if number is not None:
                            readings.setdefault((plate, measure.name, role, column),
                                                []).append(number)
        if role in NOT_CONTROLS and cell("sample_id"):
            returned_ids.add(cell("sample_id"))
        if qc in ("flag", "fail"):
            if not is_control or qc == "flag":
                result.flagged += 1
                out.flags.append(Flag("row_fail" if qc == "fail" else "row_flag",
                                      f"a {role or 'row'} row is marked {qc}", line, cell("note")))
            if not cell("note"):
                out.flags.append(Flag("no_note", f"the row is marked {qc} and has no note", line))

    if out.problems:
        out.plates, out.flags = [], []
        return out

    for plate, result in plates.items():
        for measure_name in sorted(measures_on.get(plate, ())):
            for role, need in fmt.required_controls:
                have = control_rows.get((plate, measure_name, role), 0)
                if have < need:
                    result.reasons.append(f"{have} usable {role} rows for {measure_name}; "
                                          f"the format needs {need}")
        for rule in fmt.plate_rules:
            if rule.measure not in measures_on.get(plate, ()):
                continue

            def got(role: str) -> list[float]:
                return readings.get((plate, rule.measure, role, rule.on), [])

            if rule.rule == "z_prime":
                high, low = got(rule.high), got(rule.low)
                why = z_prime_reason(high, low, rule.high, rule.low)
                if why:
                    result.reasons.append(f"{rule.describe()}: {why}")
                    continue
                if identical_controls(high, low):
                    # Not a failure, and not a clean pass either.
                    result.flagged += 1
                    out.flags.append(Flag(
                        "controls_identical",
                        f"the control wells are identical: every {rule.measure} reading of a "
                        "control on a plate is the same number, so its spread is zero and "
                        "Z prime says nothing about that plate", detail=f"plate {plate}"))
                found = z_prime(high, low)
            elif rule.rule == "control_mean":
                found = control_mean(got(rule.role))
            else:
                found = control_cv(got(rule.role))
            if found is None:
                result.reasons.append(f"{rule.describe()}: could not be worked out from "
                                      "the control rows on this plate")
            elif (rule.minimum is not None and found < rule.minimum) or \
                    (rule.maximum is not None and found > rule.maximum):
                result.reasons.append(f"{rule.describe()}: this plate has {found:.4g}")
    out.plates = list(plates.values())
    failed = [p for p in out.plates if p.reasons]
    if failed and len(failed) < len(out.plates):
        for p in failed:
            out.flags.append(Flag("plate_failed", "a plate is a failed run: "
                                  + "; ".join(p.reasons), detail=f"plate {p.plate}"))

    out.samples_returned = len(returned_ids)
    if requested is not None:
        asked = list(dict.fromkeys(requested))
        out.requested = len(asked)
        out.returned_of_requested = sum(1 for s in asked if s in returned_ids)
        for sid in asked:
            if sid not in returned_ids:
                out.flags.append(Flag("not_returned", "a requested sample did not come back",
                                      detail=sid))
        for sid in sorted(returned_ids - set(asked)):
            out.flags.append(Flag("not_requested", "a sample came back that was not requested",
                                  detail=sid))
    return out
