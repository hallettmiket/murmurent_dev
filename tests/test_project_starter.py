"""Every new project gets a decision log and a record of how it breaks (#393)."""

from __future__ import annotations

from murmurent.core import project_starter as ps


def test_starter_files_are_written(tmp_path) -> None:
    written = ps.write_starter_files(tmp_path)
    assert (tmp_path / "decisions" / "README.md").is_file()
    assert (tmp_path / "how_this_project_breaks.md").is_file()
    assert (tmp_path / "src" / "ready_to_delete.md").is_file()
    assert len(written) == 3


def test_existing_files_are_never_replaced(tmp_path) -> None:
    (tmp_path / "how_this_project_breaks.md").write_text("mine\n", encoding="utf-8")
    written = ps.write_starter_files(tmp_path)
    assert (tmp_path / "how_this_project_breaks.md").read_text(encoding="utf-8") == "mine\n"
    assert tmp_path / "how_this_project_breaks.md" not in written
