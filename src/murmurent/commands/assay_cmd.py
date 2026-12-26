"""
Purpose: ``murmurent assay``: the commands for assay formats, the small files
         that say what a returned result table for one kind of assay must
         look like. ``list`` and ``show`` read them, ``new`` starts one in
         the project, and ``check`` checks a table against one.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A repository (the current folder by default, or ``--repo``); a result
       table (CSV) for ``check``.
Output: Text on stdout, or JSON with ``--json``. ``check`` exits 0 for OK and
        OK WITH FLAGS, 1 for NOT ACCEPTED and 3 for FAILED RUN. Only ``new``
        writes a file: one new format in the project's
        ``loops/assay_formats/``, never over an existing one.
"""

from __future__ import annotations

import json
from pathlib import Path

import click

from ..core import assay_format as _af


def repo_from(path: str | None) -> Path:
    """The repository to work in: the murmurent repository holding ``path``
    (or the current folder), else that folder itself."""
    from ..core.repo import find_project_repo
    start = Path(path or ".").expanduser()
    found = find_project_repo(start) if start.exists() else None
    return found.path if found is not None else start.resolve()


repo_option = click.option("--repo", "repo_path", metavar="PATH",
                           help="The repository; default: the one the current folder is in.")

_SHARED_HELP = {
    "memo": "the memo this table answers, such as C02-T1",
    "sample_id": "the sample, as named in the memo's sample list",
    "role": "what the row is (see roles below)",
    "measure": "what was measured (see measures below)",
    "raw_value": "the instrument's own number; empty only with censor not_measured",
    "raw_unit": "the unit of the raw number",
    "value": "the worked-out value; empty only when censor is not none",
    "unit": "the unit of the value",
    "censor": "one of " + ", ".join(_af.CENSOR_VALUES),
    "plate": "the plate, chip or run the row was read on; each gets its own verdict",
    "well": "position on the plate, such as B7; may be empty",
    "run_id": "the instrument run; may be empty",
    "instrument": "the instrument; may be empty",
    "bio_rep": "which biological repeat, 1 or more",
    "tech_rep": "which repeated reading of it, 1 or more",
    "qc": "your quality mark: " + ", ".join(_af.QC_VALUES),
    "performed_by": "who did the work",
    "performed_on": "the date, as YYYY-MM-DD",
    "note": "your line for this row; expected on a row marked flag or fail",
}


def need_format(name: str, repo: Path) -> _af.FormatFile:
    try:
        return _af.require_format(name, repo)
    except _af.FormatError as exc:
        raise click.ClickException(str(exc)) from exc


def may_show_values(repo: Path) -> tuple[bool, str]:
    """Whether text from a table's rows may be printed here, and if not, why.
    Not for a project whose record says ``protected``, and not where the
    record cannot be read: a repository that holds loops and that no
    project's record lists, or a record with no sensitivity."""
    from ..core import cert_projects as _cp
    from ..core import sensitivity as _sens
    from ..core.frontmatter import parse_file
    from ..core.repo import repo_name
    try:
        owner = _cp.owning_project(repo_name(repo))
        if owner is None:
            if (Path(repo) / "loops").is_dir():
                return False, ("no project's record lists this repository, so how sensitive "
                               "its data are is not known")
            return True, ""
        # Read as written: elsewhere a missing sensitivity counts as standard, and here it
        # does not.
        raw = (parse_file(_cp.project_path(owner.name)).meta or {}).get("sensitivity")
    except Exception:  # noqa: BLE001 - a record that cannot be read is the case to refuse
        return False, "the project's record could not be read"
    tier = _sens.normalize(raw)
    if tier not in _sens.TIERS:
        return False, (f"the record of project '{owner.name}' does not say how sensitive its "
                       "data are")
    if tier == _sens.PROTECTED:
        return False, f"project '{owner.name}' is protected"
    return True, ""


def print_check(result: _af.TableCheck, *, show_values: bool = True) -> None:
    """The verdict and everything behind it, as plain lines. Every line goes
    through ``printable``: a cell of a returned table may hold the escape
    sequences that rewrite a terminal. With ``show_values`` off nothing taken
    from a row or a file's name is printed: the verdict, and where each
    problem is."""
    def say(line: str) -> None:
        click.echo(_af.printable(line))

    name = Path(result.path).name if show_values else "the table"
    say(f"{result.verdict}: {name} against {result.assay} "
        f"v{result.version}, {result.rows} row{'s' if result.rows != 1 else ''}")
    for p in result.problems[:_af.MAX_LISTED]:
        say(f"  problem: {p.text(show_values=show_values)}")
    if len(result.problems) > _af.MAX_LISTED:
        say(f"  and {len(result.problems) - _af.MAX_LISTED} more problems not shown")
    for i, plate in enumerate(result.plates, start=1):
        name = plate.plate if show_values else str(i)
        say(f"  plate {name}: {plate.verdict}, {plate.rows} rows")
        for reason in plate.reasons:
            say(f"    {reason}")
    for f in result.flags[:_af.MAX_LISTED]:
        if f.kind != "plate_failed":
            say(f"  flag: {f.text(show_values=show_values)}")
    if len(result.flags) > _af.MAX_LISTED:
        say(f"  and {len(result.flags) - _af.MAX_LISTED} more flags not shown")
    if result.unknown_columns:
        say("  note: columns the format does not know, kept and not checked: "
            + (", ".join(result.unknown_columns) if show_values
               else str(len(result.unknown_columns))))
    if result.requested:
        say(f"  requested samples back: {result.returned_of_requested} of {result.requested}")


@click.group("assay", help="Assay formats: what a returned result table for one kind of "
                           "assay must look like. Guide: docs/lab_loop.md.")
def assay_group() -> None:
    pass


@assay_group.command("list", help="The assay formats this project can use: name, version and "
                                  "where each came from (the project, the lab's records, or "
                                  "murmurent). Exits 1 when one has problems.")
@repo_option
@click.option("--json", "as_json", is_flag=True)
def assay_list(repo_path: str | None, as_json: bool) -> None:
    repo = repo_from(repo_path)
    found = _af.find_formats(repo)
    stray = _af.stray_format_files(repo)
    if as_json:
        click.echo(json.dumps(
            [{"assay": f.name, "version": f.format.version if f.format else None,
              "source": f.source, "file": str(f.path), "sha256": f.sha256,
              "problems": f.problems} for f in found]
            + [{"assay": means, "version": None, "source": "not read", "file": str(path),
                "sha256": "", "problems": [why]} for path, means, why in stray], indent=1))
    elif not found and not stray:
        click.echo("No assay formats found.")
    else:
        for f in found:
            version = f"v{f.format.version}" if f.format is not None else "?"
            click.echo(f"{f.name:<20} {version:<5} {f.source:<10} {f.path}")
            for p in f.problems:
                click.echo(f"  problem: {p}")
        for path, means, why in stray:
            click.echo(_af.printable(
                f"not read: {path} looks like the format {means}, and {why}. Rename it to "
                f"{means}.yaml or take it away; until then that format cannot be used here."))
    raise SystemExit(0 if all(f.ok for f in found) and not stray else 1)


@assay_group.command("show", help="What a result table for one assay must hold: its columns, "
                                  "units, controls and plate rules. --header prints only the "
                                  "first line of a blank table, to start a file from.")
@click.argument("name")
@repo_option
@click.option("--header", "header_only", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def assay_show(name: str, repo_path: str | None, header_only: bool, as_json: bool) -> None:
    found = need_format(name, repo_from(repo_path))
    fmt = found.format
    if header_only:
        click.echo(",".join(fmt.header))
        return
    if as_json:
        click.echo(json.dumps({**fmt.to_dict(), "source": found.source, "file": str(found.path),
                               "sha256": found.sha256}, indent=1))
        return
    click.echo(f"{fmt.ref}  (from {found.source}: {found.path})")
    if fmt.description:
        click.echo(f"  {fmt.description}")
    click.echo("  measures:")
    for m in fmt.measures:
        click.echo(f"    {m.name}: raw unit {', '.join(m.raw_units)}; unit {', '.join(m.units)}")
    click.echo("  roles: " + ", ".join(fmt.roles))
    click.echo("  one row is named by: " + ", ".join(fmt.key_columns))
    click.echo("  columns:")
    extras = {c.name: c for c in fmt.extra_columns}
    for col in fmt.header:
        if col in extras:
            c = extras[col]
            bits = [c.type, "required" if c.required else "may be empty"]
            if c.allowed:
                bits.append("one of " + ", ".join(c.allowed))
            text = "; ".join(bits) + (f". {c.description}" if c.description else "")
        else:
            text = _SHARED_HELP[col]
        click.echo(f"    {col:<16} {text}")
    for role, n in fmt.required_controls:
        click.echo(f"  every plate needs at least {n} usable {role} rows")
    for rule in fmt.plate_rules:
        click.echo(f"  plate rule: {rule.describe()}")


@assay_group.command("new", help="Start a new assay format in this project "
                                 "(loops/assay_formats/<name>.yaml), as a commented file to "
                                 "edit. Refuses to replace a format that is already there.")
@click.argument("name")
@repo_option
def assay_new(name: str, repo_path: str | None) -> None:
    if not _af.is_format_name(name):
        raise click.ClickException("a format's name is lower case letters, digits and "
                                   "underscores, starting with a letter")
    repo = repo_from(repo_path)
    folder = repo / _af.PROJECT_FORMAT_DIR
    target = folder / f"{name}.yaml"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as handle:      # "x": never over a file
            handle.write(_af.new_format_text(name))
    except FileExistsError:
        raise click.ClickException(f"{target} already exists; edit it, or choose another name")
    except OSError as exc:
        raise click.ClickException(f"could not write {target} ({exc.__class__.__name__})")
    click.echo(f"Wrote {target}")
    for f in _af.find_formats(repo, include_replaced=True):
        if f.path.stem == name and f.source != _af.SOURCE_PROJECT:
            click.echo(f"  note: this project's {name} now replaces the one from "
                       f"{f.source} ({f.path})")
    click.echo("It does not pass as written: set the measures and units, then run "
               "`murmurent assay list`.")
    click.echo("A change to a format undoes the signature of every memo that uses it.")


@assay_group.command("check", help="Check a returned result table (CSV) against an assay "
                                   "format. Prints OK, OK WITH FLAGS, FAILED RUN or NOT "
                                   "ACCEPTED, a verdict for each plate, every problem and "
                                   "every flag. Exits 0 for the first two, 3 for FAILED RUN, "
                                   "1 for NOT ACCEPTED. Changes nothing.")
@click.argument("table", type=click.Path(dir_okay=False))
@click.option("--assay", "assay_name", required=True, metavar="NAME",
              help="The format to check against, such as plate_viability.")
@click.option("--memo", metavar="ID", help="The memo the table answers; every row must name it.")
@click.option("--samples", type=click.Path(dir_okay=False), metavar="CSV",
              help="The memo's sample list (a CSV with a sample_id column). A requested "
                   "sample that is not in the table, and one in the table that was not "
                   "requested, are listed.")
@repo_option
@click.option("--json", "as_json", is_flag=True)
def assay_check(table: str, assay_name: str, memo: str | None, samples: str | None,
                repo_path: str | None, as_json: bool) -> None:
    repo = repo_from(repo_path)
    found = need_format(assay_name.strip(), repo)
    for label, given in (("the table", table), ("the sample list", samples)):
        if given is not None and not Path(given).is_file():
            raise click.ClickException(f"{label} {given} does not exist")
    requested = None
    if samples is not None:
        requested, why = _af.read_sample_ids(samples)
        if why:
            raise click.ClickException(why)
    result = _af.check_table(found.format, table, memo=memo, requested=requested)
    show, why_not = may_show_values(repo)
    if as_json:
        click.echo(json.dumps({**result.to_dict(show_values=show), "format_file": str(found.path),
                               "format_source": found.source, "format_sha256": found.sha256},
                              indent=1))
    else:
        print_check(result, show_values=show)
        if not show:
            click.echo(f"  note: nothing from the table's rows is printed, because {why_not}.")
    raise SystemExit(result.exit_code)
