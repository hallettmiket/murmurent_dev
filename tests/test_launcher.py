"""
Purpose: Guard issue #156: every install route gets a working dashboard icon.
Author: Mike Hallett (with Claude Code)
Date: 2026-10-14
Input: core/launcher.py, the CLI, run against a temporary home folder
Output: pytest assertions

The old icon came from two shell scripts that ``cd`` into a repository folder
and ran ``uv run murmurent``. A PyPI install has neither the scripts nor a
folder to ``cd`` into, so it got no icon. The launcher now runs the installed
``murmurent`` by its full path.
"""

from __future__ import annotations

import plistlib
import subprocess
import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.commands import doctor_cmd
from murmurent.core import launcher as L

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: h)
    return h


def test_linux_icon_runs_the_installed_program(home: Path) -> None:
    res = L.create(platform=L.LINUX)
    desktop = home / ".local/share/applications/murmurent-dashboard.desktop"
    script = home / ".local/share/murmurent/murmurent-dashboard-launcher.sh"
    assert res.present and res.location == desktop
    entry = desktop.read_text(encoding="utf-8")
    assert f"Exec={script}" in entry and "Name=Murmurent Dashboard" in entry
    body = script.read_text(encoding="utf-8")
    assert f'PROGRAM="{L.murmurent_program()}"' in body
    assert "uv run" not in body and "cd " not in body   # no repository folder needed
    assert script.stat().st_mode & 0o111


def test_mac_app_is_a_proper_bundle(home: Path) -> None:
    res = L.create(platform=L.MAC)
    app = home / "Applications" / "Murmurent Dashboard.app"
    assert res.location == app
    exe = app / "Contents/MacOS/murmurent-launcher"
    assert exe.stat().st_mode & 0o111
    plist = (app / "Contents/Info.plist").read_text()
    assert "<string>murmurent-launcher</string>" in plist
    # No Dock icon while the launcher waits for the server (#235).
    assert "<key>LSBackgroundOnly</key><true/>" in plist
    assert str(L.murmurent_program()) in exe.read_text(encoding="utf-8")


def _mac_script(res) -> str:
    return (res.location / "Contents/MacOS/murmurent-launcher").read_text(encoding="utf-8")


def test_mac_server_is_started_by_launchd_and_the_icon_exits(home: Path) -> None:
    """The server must be no child of the app (#235: a Mac ends an app's
    processes with it), and the app must not wait for the server either: while
    it waits, macOS refuses every later click on the icon (error -1712)."""
    res = L.create(platform=L.MAC)
    body = _mac_script(res)
    assert "nohup" not in body and "wait " not in body
    assert "launchctl kickstart" in body and "launchctl bootstrap" in body
    support = home / L.MAC_SUPPORT
    job = plistlib.loads((support / f"{L.MAC_JOB}.plist").read_bytes())
    server = support / "dashboard_server.sh"
    assert job["ProgramArguments"] == ["/bin/zsh", "-l", str(server)]
    assert str(L.murmurent_program()) in server.read_text(encoding="utf-8")
    assert "KeepAlive" not in job          # a stopped dashboard stays stopped
    assert not (home / "Library/LaunchAgents").exists()   # nothing starts at login
    # Nothing depends on where the app is: an icon that is moved still works.
    assert str(res.location) not in body + server.read_text() + str(job)


def test_mac_user_and_remove_cover_the_server_script(home: Path) -> None:
    L.create(platform=L.MAC, user="bob")
    support = home / L.MAC_SUPPORT
    assert 'MURMURENT_USER="bob"' in (support / "dashboard_server.sh").read_text()
    L.remove(platform=L.MAC)
    assert not support.exists() and not (home / "Applications/Murmurent Dashboard.app").exists()
    L.create(platform=L.MAC)
    (support / "someone_elses").touch()
    L.remove(platform=L.MAC)
    assert [f.name for f in support.iterdir()] == ["someone_elses"]


def test_linux_launcher_still_waits_for_its_server(home: Path) -> None:
    L.create(platform=L.LINUX)
    body = (home / ".local/share/murmurent/murmurent-dashboard-launcher.sh").read_text()
    assert "SERVER=$!" in body and 'wait "$SERVER"' in body
    assert "launchctl" not in body and "--serve" not in body


@pytest.mark.skipif(not Path("/bin/zsh").exists(), reason="needs zsh")
@pytest.mark.parametrize("case, expected", [
    ("up", ["open"]),
    ("loaded", ["kickstart", "open"]),
    ("new", ["kickstart", "bootstrap", "open"]),
    ("closing", ["kickstart", "kickstart", "open"]),    # the first start does nothing
    ("broken", ["kickstart", "kickstart", "notify"]),   # and gives up, not for ever
    ("files gone", ["notify"]),
])
def test_mac_script_run_with_stand_ins(home: Path, tmp_path: Path, case, expected) -> None:
    """Run the real script with stand-in system commands: it opens the browser
    and exits every time, and asks launchd only when nothing answers."""
    res = L.create(platform=L.MAC)
    script = res.location / "Contents/MacOS/murmurent-launcher"
    calls, flag = tmp_path / "calls", tmp_path / "up"
    if case == "up":
        flag.touch()
    if case == "files gone":
        (home / L.MAC_SUPPORT / "dashboard_server.sh").unlink()
    body = _mac_script(res).replace(str(L.murmurent_program()), "/bin/echo")
    stubs = f"""
curl() {{ [ -e "{flag}" ]; }}
open() {{ echo open >> "{calls}"; }}
osascript() {{ echo notify >> "{calls}"; }}
launchctl() {{
  if [ "$1" = print ]; then printf '\\tstate = not running\\n'; return; fi
  echo "$1" >> "{calls}"
  case "{case}:$1:$(grep -c kickstart "{calls}")" in
    new:kickstart:*) return 113 ;;
    new:bootstrap:*) [ -f "$3" ] || return 5 ;;
    closing:kickstart:1|broken:*) return 0 ;;
  esac
  touch "{flag}"
}}
"""
    script.write_text(body.replace("PORT=", stubs + "PORT=", 1), encoding="utf-8")
    r = subprocess.run(["/bin/zsh", "-f", str(script)], timeout=30,
                       env={"HOME": str(home), "PATH": "/usr/bin:/bin"})
    assert r.returncode == (1 if case in ("broken", "files gone") else 0)
    assert calls.read_text().splitlines() == expected


def test_user_option_fixes_the_handle(home: Path) -> None:
    L.create(platform=L.LINUX, user="bob")
    body = (home / ".local/share/murmurent/murmurent-dashboard-launcher.sh").read_text()
    assert 'MURMURENT_USER="bob"' in body


def test_remove_deletes_only_what_it_wrote(home: Path) -> None:
    apps = home / ".local/share/applications"
    apps.mkdir(parents=True)
    other = apps / "someone-elses.desktop"
    other.write_text("[Desktop Entry]\n", encoding="utf-8")
    L.create(platform=L.LINUX)
    res = L.remove(platform=L.LINUX)
    assert res.files and not (apps / "murmurent-dashboard.desktop").exists()
    assert other.exists()
    assert L.remove(platform=L.LINUX).files == []   # nothing left, no error


def test_other_platforms_say_so(home: Path) -> None:
    res = L.create(platform="win32")
    assert not res.supported and not any(home.iterdir())
    assert "no dashboard icon" in L.where_to_find(res).lower()


def test_doctor_reports_missing_then_present(home: Path, monkeypatch) -> None:
    monkeypatch.setattr(L, "current_platform", lambda: L.LINUX)
    check = doctor_cmd.check_launcher()
    assert check.status == doctor_cmd.WARN and check.fix == "murmurent launcher"
    L.create()
    assert doctor_cmd.check_launcher().status == doctor_cmd.OK


def test_cli_creates_and_removes(home: Path, monkeypatch) -> None:
    monkeypatch.setattr(L, "current_platform", lambda: L.LINUX)
    out = CliRunner().invoke(cli, ["launcher"]).output
    assert "applications menu" in out
    out = CliRunner().invoke(cli, ["launcher", "--remove"]).output
    assert "Removed" in out


def test_install_no_launcher_writes_nothing(home: Path, monkeypatch) -> None:
    monkeypatch.setattr(L, "current_platform", lambda: L.LINUX)
    from murmurent.commands import repo_cmd, setup_cmd

    monkeypatch.setattr(setup_cmd, "cmd_setup", lambda **_: 0)
    monkeypatch.setattr(repo_cmd, "cmd_upgrade", lambda **_: 0)
    settings = home / "settings.json"
    r = CliRunner().invoke(cli, ["install", "--settings", str(settings), "--no-launcher"])
    assert r.exit_code == 0, r.output
    assert not (home / ".local/share/applications").exists()
    r = CliRunner().invoke(cli, ["install", "--settings", str(settings)])
    assert (home / ".local/share/applications/murmurent-dashboard.desktop").is_file()


def test_the_wheel_ships_the_icon() -> None:
    forced = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["hatch"]["build"][
        "targets"]["wheel"]["force-include"]
    assert forced.get(f"assets/{L.ICON_NAME}") == f"murmurent/commons/assets/{L.ICON_NAME}"
