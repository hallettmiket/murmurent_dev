"""
Purpose: create, remove and check the "Murmurent Dashboard" icon: an app in
         ~/Applications on a Mac, an applications-menu entry on Linux.
Author: Mike Hallett (with Claude Code)
Date: 2026-10-14
Input: the running murmurent install; the platform; an optional handle
Output: the launcher files on disk; a LauncherResult describing them

Replaces ``scripts/create_mac_app.sh`` and ``scripts/create_linux_launcher.sh``
(issue #156). Those scripts ``cd`` into a repository folder and run
``uv run murmurent``, so they needed a clone, and a PyPI install, which ships no
``scripts/``, could not make an icon at all. This module writes a launcher that
runs the installed ``murmurent`` program by its full path instead, so it works
however murmurent was installed.

Windows is not supported yet: :func:`create` reports it plainly rather than
pretending.
"""

from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "Murmurent Dashboard"
PORT = 8770
ICON_NAME = "murmurent_app_icon.png"
LOCAL_ICON_NAME = "murmurent_local_model_icon.png"
#: Models with a picture of their own, by how their name starts.
MODEL_ICONS = {"inkling": "murmurent_inkling_icon.png"}
MAC_JOB = "org.murmurent.dashboard.server"   # the server's name in launchd
MAC_SUPPORT = "Library/Application Support/murmurent"   # under the home folder

MAC = "darwin"
LINUX = "linux"
WSL = "wsl"         # Ubuntu inside Windows; the local model's icon is on the Windows side


@dataclass
class LauncherResult:
    """What :func:`create`, :func:`remove` or :func:`status` found or did."""

    platform: str
    supported: bool
    present: bool = False
    location: Path | None = None
    files: list[Path] = field(default_factory=list)
    note: str = ""


def current_platform() -> str:
    """``"darwin"``, ``"linux"``, or whatever else ``sys.platform`` says."""
    p = sys.platform
    return LINUX if p.startswith("linux") else p


def murmurent_program() -> Path:
    """The installed ``murmurent`` command, by full path.

    Looked for beside the running Python first: a ``uv tool`` install and an
    editable development install both put the command in the same ``bin/``
    folder as their Python, and that is the copy that is running now. Falls
    back to whatever ``murmurent`` is on the PATH.
    """
    beside = Path(sys.executable).parent / "murmurent"
    if beside.is_file():
        return beside
    found = shutil.which("murmurent")
    return Path(found) if found else beside


def icon_source(name: str = ICON_NAME) -> Path | None:
    """An icon's image: from a clone's ``assets/``, or the packaged copy."""
    from .commons import commons_root, packaged_commons_root

    for root in (commons_root(), packaged_commons_root()):
        p = root / "assets" / name
        if p.is_file():
            return p
    return None


def _data_home() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    return Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"


def _mac_app() -> Path:
    return Path.home() / "Applications" / f"{APP_NAME}.app"


def _linux_paths() -> dict[str, Path]:
    d = _data_home()
    return {
        "desktop": d / "applications" / "murmurent-dashboard.desktop",
        "script": d / "murmurent" / "murmurent-dashboard-launcher.sh",
        "icon": d / "icons" / "murmurent-dashboard.png",
    }


def _who(user: str) -> str:
    """The shell line that says whose dashboard it is."""
    return (f'MURMURENT_USER="{user}"' if user else
            'MURMURENT_USER="$(head -1 "$HOME/.murmurent/user" 2>/dev/null | tr -d \'[:space:]\')"')


# How the script starts the server on Linux: as its own child, which it then
# waits for.
_START_CHILD = """nohup "$PROGRAM" dashboard --hifi --port "$PORT" > "$LOG" 2>&1 &
SERVER=$!
"""
_CHILD_GONE = """  kill -0 "$SERVER" 2>/dev/null || break
"""
_WAIT_CHILD = """    # Stay alive until the server stops (Ctrl+C has no terminal here; the
    # dashboard's stop button or `murmurent dashboard --stop` ends it).
    wait "$SERVER"
"""

# How it starts the server on a Mac: launchd, the system's own service
# manager, runs the server script. `kickstart` starts the job if launchd
# already knows it, and leaves a running one alone; `bootstrap` tells launchd
# about it the first time after a login, which also starts it.
_START_LAUNCHD = f"""if [ ! -f "$HOME/{MAC_SUPPORT}/dashboard_server.sh" ]; then
  notify "Some of the icon's files are missing. To make it again, run: murmurent launcher"
  exit 1
fi
JOB="gui/$(id -u)/{MAC_JOB}"
start_server() {{
  launchctl kickstart "$JOB" >/dev/null 2>&1 && return
  WHY="$(launchctl bootstrap "${{JOB%/*}}" "$HOME/{MAC_SUPPORT}/{MAC_JOB}.plist" 2>&1)" \\
    || echo "launchd could not start the dashboard: $WHY. Run: murmurent launcher" >> "$LOG"
}}
start_server
STARTS=1
"""
# A start does nothing while an earlier dashboard is still shutting down, so
# ask once more when launchd says nothing is running. Twice stopped is a failure.
_JOB_STOPPED = """  if launchctl print "$JOB" 2>/dev/null | grep -q "^.state = not running"; then
    [ "$STARTS" -ge 2 ] && break
    start_server
    STARTS=2
  fi
"""


def _launcher_script(shebang: str, open_cmd: str, notify: str, user: str,
                     *, launchd: bool = False) -> str:
    """The shell script the icon runs: open the dashboard if it is already up,
    otherwise start it in the background and open it when it answers.

    On a Mac (``launchd=True``) the server must not be a child of this script.
    The system ends an app's leftover processes as soon as the app exits, so a
    script that started the server and exited took the server down with it
    (#235); and a script that waited for the server kept the app "running", so
    macOS answered every later click on the icon with error -1712 and never
    ran the script again. Started by launchd, the server belongs to no app:
    the script opens the browser and exits, and each click runs it afresh.
    """
    start = _START_LAUNCHD if launchd else _START_CHILD
    gone = _JOB_STOPPED if launchd else _CHILD_GONE
    wait = "" if launchd else _WAIT_CHILD
    tries = 100 if launchd else 30   # each is 0.3 s
    program = murmurent_program()
    return f"""{shebang}
# Murmurent Dashboard launcher, written by `murmurent launcher`.
# Re-run `murmurent launcher` after moving or reinstalling murmurent.
PORT={PORT}
URL="http://127.0.0.1:$PORT/"
LOG="$HOME/.murmurent/dashboard.log"
PROGRAM="{program}"

notify() {{ {notify} }}
healthy() {{
  if command -v curl >/dev/null 2>&1; then curl -sf "${{URL}}healthz" >/dev/null 2>&1
  elif command -v wget >/dev/null 2>&1; then wget -q -O /dev/null "${{URL}}healthz" >/dev/null 2>&1
  else return 2; fi
}}

if healthy; then {open_cmd} "$URL" >/dev/null 2>&1; exit 0; fi

if [ ! -x "$PROGRAM" ]; then
  notify "Cannot find murmurent at $PROGRAM. Reinstall it, then run: murmurent launcher"
  exit 1
fi

{_who(user)}
export MURMURENT_USER
mkdir -p "$HOME/.murmurent"
{start}
for i in $(seq 1 {tries}); do
  sleep 0.3
  if healthy; then
    {open_cmd} "$URL" >/dev/null 2>&1
{wait}    exit 0
  fi
{gone}done
notify "The dashboard did not start. Details are in ~/.murmurent/dashboard.log"
exit 1
"""


_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>murmurent-launcher</string>
    <key>CFBundleIconFile</key><string>murmurent</string>
    <key>CFBundleIdentifier</key><string>org.murmurent.dashboard</string>
    <key>CFBundleName</key><string>Murmurent Dashboard</string>
    <key>CFBundleDisplayName</key><string>Murmurent Dashboard</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>1.0</string>
    <key>CFBundleShortVersionString</key><string>1.0</string>
    <key>LSMinimumSystemVersion</key><string>12.0</string>
    <key>LSBackgroundOnly</key><true/>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
"""


def _mac_support_files() -> dict[str, Path]:
    """The server script and launchd's description of it. They are kept out of
    the app, so that an icon someone moves or renames still works."""
    d = Path.home() / MAC_SUPPORT
    return {"server": d / "dashboard_server.sh", "job": d / f"{MAC_JOB}.plist"}


def _write_mac_job(user: str) -> list[Path]:
    """Write what launchd runs.

    Not in ``~/Library/LaunchAgents``, where the system would start the
    dashboard at every login. There is no ``KeepAlive``, so a stopped dashboard
    stays stopped. ``AbandonProcessGroup`` leaves alone whatever the dashboard
    itself started (an editor window, say) when it stops.

    launchd reads the description once and keeps it until the person logs out,
    so a change to it would be ignored until then. Put changes in the server
    script instead; if the description itself must change, change ``MAC_JOB``.
    """
    f = _mac_support_files()
    f["server"].parent.mkdir(parents=True, exist_ok=True)
    f["server"].write_text(f"""#!/bin/zsh -l
# Run by launchd for the Murmurent Dashboard icon; written by `murmurent launcher`.
{_who(user)}
export MURMURENT_USER
exec "{murmurent_program()}" dashboard --hifi --port {PORT} > "$HOME/.murmurent/dashboard.log" 2>&1
""", encoding="utf-8")
    f["job"].write_bytes(plistlib.dumps({
        "Label": MAC_JOB,
        "ProgramArguments": ["/bin/zsh", "-l", str(f["server"])],
        "RunAtLoad": True,
        "ProcessType": "Interactive",
        "AbandonProcessGroup": True,
    }))
    return list(f.values())


def _mac_icon(png: Path, resources: Path) -> bool:
    """Convert ``png`` to the Mac's ``.icns`` format with the Mac's own tools.
    Returns False (default icon) when ``sips``/``iconutil`` are unavailable."""
    if not (shutil.which("sips") and shutil.which("iconutil")):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "murmurent.iconset"
        iconset.mkdir()
        for sz in (16, 32, 128, 256, 512):
            for scale, suffix in ((1, ""), (2, "@2x")):
                px = str(sz * scale)
                subprocess.run(
                    ["sips", "-z", px, px, "-s", "format", "png", str(png),
                     "--out", str(iconset / f"icon_{sz}x{sz}{suffix}.png")],
                    capture_output=True, check=False,
                )
        r = subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(resources / "murmurent.icns")],
            capture_output=True, check=False,
        )
        return r.returncode == 0


def _create_mac(user: str) -> LauncherResult:
    app = _mac_app()
    if app.exists():
        shutil.rmtree(app)
    macos = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    macos.mkdir(parents=True)
    resources.mkdir(parents=True)
    script = macos / "murmurent-launcher"
    script.write_text(_launcher_script(
        "#!/bin/zsh -l", "open",
        "osascript -e \"display notification \\\"$1\\\" with title \\\"Murmurent Dashboard\\\"\" "
        ">/dev/null 2>&1 || true;", user, launchd=True), encoding="utf-8")
    script.chmod(0o755)
    support = _write_mac_job(user)
    (app / "Contents" / "Info.plist").write_text(_PLIST, encoding="utf-8")
    (app / "Contents" / "PkgInfo").write_text("APPL????", encoding="utf-8")
    png = icon_source()
    has_icon = bool(png) and _mac_icon(png, resources)
    if shutil.which("xattr"):
        subprocess.run(["xattr", "-cr", str(app)], capture_output=True, check=False)
    return LauncherResult(
        platform=MAC, supported=True, present=True, location=app, files=[app, *support],
        note="" if has_icon else "made with the default icon",
    )


def _create_linux(user: str) -> LauncherResult:
    p = _linux_paths()
    for f in p.values():
        f.parent.mkdir(parents=True, exist_ok=True)
    p["script"].write_text(_launcher_script(
        "#!/usr/bin/env bash", "xdg-open",
        'command -v notify-send >/dev/null 2>&1 && notify-send "Murmurent Dashboard" "$1" || true;',
        user), encoding="utf-8")
    p["script"].chmod(0o755)
    png = icon_source()
    icon = "utilities-terminal"   # a stock icon every desktop theme has
    written = [p["desktop"], p["script"]]
    if png:
        shutil.copyfile(png, p["icon"])
        icon = str(p["icon"])
        written.append(p["icon"])
    p["desktop"].write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={APP_NAME}\n"
        "GenericName=Research dashboard\n"
        "Comment=Open the Murmurent dashboard in your browser\n"
        f"Exec={p['script']}\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Development;\n"
        "Keywords=murmurent;dashboard;research;\n"
        "StartupNotify=true\n",
        encoding="utf-8",
    )
    p["desktop"].chmod(0o755)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(p["desktop"].parent)],
                       capture_output=True, check=False)
    return LauncherResult(platform=LINUX, supported=True, present=True,
                          location=p["desktop"], files=written)


def create(*, user: str = "", platform: str | None = None) -> LauncherResult:
    """Write the icon for this platform, replacing any earlier one.

    ``user`` fixes the handle the dashboard opens as (for a shared demo
    machine); by default the launcher reads ``~/.murmurent/user`` each time.
    """
    plat = platform or current_platform()
    if plat == MAC:
        return _create_mac(user)
    if plat == LINUX:
        return _create_linux(user)
    return LauncherResult(platform=plat, supported=False,
                          note="no dashboard icon on this platform yet")


def status(*, platform: str | None = None) -> LauncherResult:
    """Whether the icon exists, without changing anything."""
    plat = platform or current_platform()
    if plat == MAC:
        app = _mac_app()
        return LauncherResult(platform=MAC, supported=True, present=app.is_dir(),
                              location=app)
    if plat == LINUX:
        desktop = _linux_paths()["desktop"]
        return LauncherResult(platform=LINUX, supported=True,
                              present=desktop.is_file(), location=desktop)
    return LauncherResult(platform=plat, supported=False)


def remove(*, platform: str | None = None) -> LauncherResult:
    """Delete exactly the files :func:`create` writes, and nothing else."""
    plat = platform or current_platform()
    removed: list[Path] = []
    if plat == MAC:
        app = _mac_app()
        if app.is_dir():
            shutil.rmtree(app)
            removed.append(app)
        support = _mac_support_files()
        for f in support.values():
            if f.is_file():
                f.unlink()
                removed.append(f)
        folder = support["job"].parent
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    elif plat == LINUX:
        for f in _linux_paths().values():
            if f.is_file():
                f.unlink()
                removed.append(f)
    else:
        return LauncherResult(platform=plat, supported=False)
    return LauncherResult(platform=plat, supported=True, present=False, files=removed)


def where_to_find(result: LauncherResult) -> str:
    """One plain sentence telling the member where the icon is."""
    if result.platform == MAC:
        return ("You now have a Murmurent Dashboard icon in your Applications folder. "
                "Drag it to your Dock to open the dashboard with one click.")
    if result.platform == LINUX:
        return ("You now have a Murmurent Dashboard icon in your applications menu "
                "(search for \"murmurent\").")
    return ("There is no dashboard icon for this platform yet. "
            "Start the dashboard with: murmurent dashboard --hifi")


# ---------------------------------------------------------------------------
# A second icon: OpenCode with the model on this computer
# ---------------------------------------------------------------------------

LOCAL_NAME = "Murmurent Local Model"


def _local_platform() -> str:
    from . import wsl

    return WSL if wsl.in_wsl() else current_platform()


def _local_paths(platform: str) -> dict[str, Path]:
    if platform == MAC:
        return {"icon": Path.home() / "Applications" / f"{LOCAL_NAME}.app",
                "script": Path.home() / MAC_SUPPORT / "local_model.command"}
    d = _data_home()
    if platform == WSL:
        return {"script": d / "murmurent" / "murmurent-local-model.sh"}
    return {"icon": d / "applications" / "murmurent-local-model.desktop",
            "script": d / "murmurent" / "murmurent-local-model.sh",
            "picture": d / "murmurent" / "murmurent-local-model.png"}


def local_icon_source() -> Path | None:
    """The picture for the model set up on this computer: its own when it has
    one, else the ink drop every other model gets."""
    from . import local_model as _lm

    model = _lm.load()
    own = next((f for start, f in MODEL_ICONS.items() if model and model.alias.lower().startswith(start)), None)
    return (icon_source(own) if own else None) or icon_source(LOCAL_ICON_NAME)


def _local_script(shebang: str) -> str:
    """What the icon's window runs. A window that closed at once on an error
    would hide the reason, so it waits for a key."""
    program = shlex.quote(str(murmurent_program()))
    return f"""{shebang}
# Written by `murmurent local-model setup`; run it again after moving or
# reinstalling murmurent.
PROGRAM={program}
if [ ! -x "$PROGRAM" ]; then
  echo "Cannot find murmurent at $PROGRAM. Reinstall it, then run: murmurent local-model setup"
  STATUS=1
else
  "$PROGRAM" local-model open
  STATUS=$?
fi
if [ "$STATUS" -ne 0 ]; then
  printf 'Press Return to close this window. '
  read -r _
fi
exit "$STATUS"
"""


def create_local_model(*, platform: str | None = None) -> LauncherResult:
    """Write the icon that opens a terminal window with OpenCode and the model
    on this computer, replacing any earlier one."""
    plat = platform or _local_platform()
    if plat not in (MAC, LINUX, WSL):
        return LauncherResult(platform=plat, supported=False, note="no icon on this platform yet")
    p = _local_paths(plat)
    p["script"].parent.mkdir(parents=True, exist_ok=True)
    p["script"].write_text(_local_script("#!/bin/zsh -l" if plat == MAC else "#!/usr/bin/env -S bash -l"),
                           encoding="utf-8")
    p["script"].chmod(0o755)
    if plat == WSL:
        from . import wsl

        png = local_icon_source()
        ico = icon_source(png.with_suffix(".ico").name) if png else None
        try:
            wsl.create_shortcut(LOCAL_NAME, p["script"], ico, "OpenCode with the model on this computer")
        except wsl.WslError as exc:
            return LauncherResult(platform=plat, supported=True, files=list(p.values()), note=str(exc))
        return LauncherResult(platform=plat, supported=True, present=True, location=p["script"], files=list(p.values()))
    if plat == LINUX:
        p["icon"].parent.mkdir(parents=True, exist_ok=True)
        png = local_icon_source()
        if png:
            shutil.copyfile(png, p["picture"])
        p["icon"].write_text(
            "[Desktop Entry]\nType=Application\nVersion=1.0\n"
            f"Name={LOCAL_NAME}\nComment=OpenCode with the model on this computer\n"
            f"Exec=\"{p['script']}\"\nIcon={p['picture'] if png else 'utilities-terminal'}\nTerminal=true\nCategories=Development;\n",
            encoding="utf-8")
        p["icon"].chmod(0o755)
        return LauncherResult(platform=plat, supported=True, present=True, location=p["icon"], files=list(p.values()))
    app = p["icon"]
    if app.exists():
        shutil.rmtree(app)
    macos, resources = app / "Contents" / "MacOS", app / "Contents" / "Resources"
    macos.mkdir(parents=True)
    resources.mkdir(parents=True)
    # Terminal runs the script, so this app exits at once and every click works.
    exe = macos / "murmurent-launcher"
    exe.write_text(f"#!/bin/zsh\nexec open -a Terminal {shlex.quote(str(p['script']))}\n", encoding="utf-8")
    exe.chmod(0o755)
    (app / "Contents" / "Info.plist").write_text(
        _PLIST.replace(APP_NAME, LOCAL_NAME).replace("org.murmurent.dashboard", "org.murmurent.localmodel"),
        encoding="utf-8")
    (app / "Contents" / "PkgInfo").write_text("APPL????", encoding="utf-8")
    png = local_icon_source()
    has_icon = bool(png) and _mac_icon(png, resources)
    if shutil.which("xattr"):
        subprocess.run(["xattr", "-cr", str(app)], capture_output=True, check=False)
    return LauncherResult(platform=plat, supported=True, present=True, location=app, files=list(p.values()),
                          note="" if has_icon else "made with the default icon")


def remove_local_model(*, platform: str | None = None) -> LauncherResult:
    """Delete exactly what :func:`create_local_model` writes."""
    plat = platform or _local_platform()
    if plat not in (MAC, LINUX, WSL):
        return LauncherResult(platform=plat, supported=False)
    removed = []
    files = list(_local_paths(plat).values())
    if plat == WSL:
        from . import wsl

        try:
            if wsl.remove_shortcut(LOCAL_NAME):
                removed.append(Path(f"{LOCAL_NAME}, on the Windows desktop and in the Start menu"))
        except wsl.WslError as exc:
            return LauncherResult(platform=plat, supported=True, present=True, note=(
                f"The icon could not be removed: {exc}. Delete it by hand from the Windows desktop and the Start menu."))
        files = list(_local_paths(LINUX).values())      # an earlier release's icon among them
    for f in files:
        if f.is_dir():
            shutil.rmtree(f)
            removed.append(f)
        elif f.is_file():
            f.unlink()
            removed.append(f)
    return LauncherResult(platform=plat, supported=True, present=False, files=removed)


def where_to_find_local_model(result: LauncherResult) -> str:
    """One plain sentence telling the member where the icon is."""
    if not result.supported:
        return "There is no icon for this platform yet. Open it with: murmurent local-model open"
    if not result.present:
        return f"The icon could not be made: {result.note}. Open the model with: murmurent local-model open"
    place = {MAC: "in your Applications folder", WSL: "on your Windows desktop and in the Start menu"}.get(
        result.platform, "in your applications menu")
    return f"The icon {LOCAL_NAME} is {place}. Or open it with: murmurent local-model open"
