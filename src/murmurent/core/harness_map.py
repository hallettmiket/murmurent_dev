"""
Purpose: What you can use, machine by machine: the machines you can reach, the
         harnesses (the programs that run an agent) found on each, and the
         models each harness can use. Facts only, read from the machines
         themselves and the lab's routing table; nothing here chooses a route.
         ``murmurent harness map`` prints it; the dashboard shows the last
         answer.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-17
Input:   The person's machine set (``policy/machines.yaml`` and
         ``~/.murmurent/hosts.yaml``); one read-only shell line per machine,
         run through the same path as ``murmurent machines``; each harness's
         own settings file; the lab's ``policy/models.yaml``.
Output:  :class:`MachineRow` rows, each with :class:`Offer` rows; the last
         answer kept in ``~/.murmurent/harness_map.json``.

The probe runs ``command -v`` for each harness program and prints two small
settings files (OpenCode's and Qwen Code's). It installs nothing, starts
nothing, and writes nothing on the machine. A model server on this computer
that a harness is set up to use is asked which models it serves, with a
two-second limit; it is never started.
"""

from __future__ import annotations

import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import harness_policy as _hp
from . import machine_policy as _mp

#: Program on the path -> harness name. A harness without a murmurent profile
#: is still shown, so a person sees it is there.
PROGRAMS: dict[str, str] = {
    "claude": "claude_code",
    "agy": "antigravity",
    "opencode": "opencode",
    "qwen": "qwen_code",
    "codex": "codex",
}

PROBE_TIMEOUT = 45
SERVER_TIMEOUT = 2
MAX_SETTINGS = 65536

_OC = "${XDG_CONFIG_HOME:-$HOME/.config}/opencode/opencode.json"
_QW = "$HOME/.qwen/settings.json"

PROBE_SCRIPT = (
    f"for b in {' '.join(PROGRAMS)}; do p=$(command -v $b 2>/dev/null) && echo \"BIN $b $p\"; done; "
    f"f={_OC}; [ -f \"$f\" ] && {{ echo OC-BEGIN; head -c {MAX_SETTINGS} \"$f\"; echo; echo OC-END; }}; "
    f"[ -f \"${{f}}c\" ] && echo OC-JSONC; "
    f"f={_QW}; [ -f \"$f\" ] && {{ echo QW-BEGIN; head -c {MAX_SETTINGS} \"$f\"; echo; echo QW-END; }}; "
    "true"
)


@dataclass
class Offer:
    """One model a harness on a machine can use."""

    harness: str
    model: str = ""
    #: Where the answer came from: murmurent's list for the harness, the
    #: harness's own settings, a model server, or the lab's routing table.
    source: str = ""
    #: Where the model runs: a place name, or the machine serving it.
    runs_on: str = ""
    #: For a model on a local server: serving, not serving, or "" if unknown.
    serving: str = ""
    #: The sensitivity tiers a lab route allows for this harness and model.
    allowed_for: list[str] = field(default_factory=list)
    profile: bool = True


@dataclass
class MachineRow:
    name: str
    kind: str
    set_up: bool = True
    reachable: bool = False
    problem: str = ""
    programs: dict[str, str] = field(default_factory=dict)
    offers: list[Offer] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def compute_only(self) -> bool:
        return self.reachable and not self.programs

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["compute_only"] = self.compute_only
        return d


@dataclass
class HarnessMap:
    machines: list[MachineRow]
    checked_at: str = ""
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"checked_at": self.checked_at, "problems": self.problems,
                "machines": [m.to_dict() for m in self.machines]}


# ---------------------------------------------------------------------------
# Reading the probe's answer
# ---------------------------------------------------------------------------


def parse_probe(out: str) -> tuple[dict[str, str], dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    """``(programs, opencode settings, qwen settings, notes)`` from the probe's output."""
    programs: dict[str, str] = {}
    blocks: dict[str, list[str]] = {}
    notes: list[str] = []
    current = ""
    for line in out.splitlines():
        if current:
            if line == f"{current}-END":
                current = ""
            else:
                blocks[current].append(line)
            continue
        if line.startswith("BIN "):
            parts = line.split(" ", 2)
            if len(parts) == 3 and parts[1] in PROGRAMS:
                programs[parts[1]] = parts[2]
        elif line in ("OC-BEGIN", "QW-BEGIN"):
            current = line[:2]
            blocks[current] = []
        elif line == "OC-JSONC":
            notes.append("OpenCode settings in opencode.jsonc were not read (comments allowed there)")

    def load(key: str, label: str) -> dict[str, Any] | None:
        if key not in blocks:
            return None
        try:
            data = json.loads("\n".join(blocks[key]) or "{}")
        except ValueError:
            notes.append(f"{label} settings could not be read as JSON")
            return None
        return data if isinstance(data, dict) else None

    return programs, load("OC", "OpenCode"), load("QW", "Qwen Code"), notes


def opencode_models(settings: dict[str, Any] | None) -> list[tuple[str, str]]:
    """``(provider/model, base URL)`` for every model OpenCode is set up with,
    the default first. Reads both the newer ``providers`` key and the older
    ``provider`` key."""
    if not settings:
        return []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    provs = settings.get("providers") or settings.get("provider") or {}
    urls: dict[str, str] = {}
    if isinstance(provs, dict):
        for pid, spec in provs.items():
            if not isinstance(spec, dict):
                continue
            opts = spec.get("settings") or spec.get("options") or {}
            urls[str(pid)] = str(opts.get("baseURL") or "") if isinstance(opts, dict) else ""
    default = settings.get("model")
    if isinstance(default, str) and default:
        out.append((default, urls.get(default.split("/", 1)[0], "")))
        seen.add(default)
    if isinstance(provs, dict):
        for pid, spec in provs.items():
            models = spec.get("models") if isinstance(spec, dict) else None
            for m in (models or {}) if isinstance(models, dict) else []:
                name = f"{pid}/{m}"
                if name not in seen:
                    seen.add(name)
                    out.append((name, urls.get(str(pid), "")))
    return out


def qwen_model(settings: dict[str, Any] | None) -> str:
    if not settings:
        return ""
    model = settings.get("model")
    if isinstance(model, dict):
        return str(model.get("name") or "")
    return str(model or "")


def _is_local(url: str) -> bool:
    return any(h in url for h in ("://127.0.0.1", "://localhost", "://[::1]"))


def served_models(base_url: str, timeout: float = SERVER_TIMEOUT) -> list[str] | None:
    """The models a server on this computer says it serves, or None when it
    does not answer. Never starts anything."""
    url = base_url.rstrip("/")
    url = (url if url.endswith("/v1") else url + "/v1") + "/models"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - local only
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except (OSError, ValueError):
        return None
    return [str(m.get("id")) for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]


# ---------------------------------------------------------------------------
# Building the rows
# ---------------------------------------------------------------------------


def _routes() -> tuple[list[Any], list[str]]:
    try:
        from . import route_policy as _rp
        policy = _rp.load_routes()
    except Exception as exc:  # noqa: BLE001 - the table stands without routes
        return [], [f"routing table not read: {exc}"]
    return list(policy.routes.values()), list(policy.problems)


def offers_for(row: MachineRow, oc: dict[str, Any] | None, qw: dict[str, Any] | None,
               policy: _hp.HarnessPolicy, routes: list[Any], *, here: bool,
               ask_server: Any = served_models) -> list[Offer]:
    """The offers on one machine from what its probe found."""
    out: list[Offer] = []
    for prog in row.programs:
        harness = PROGRAMS[prog]
        facts = policy.harnesses.get(harness)
        if harness == "opencode":
            models = opencode_models(oc)
            for name, url in models:
                serving = ""
                runs_on = row.name if _is_local(url) else (url.split("//", 1)[-1].split("/", 1)[0] if url else "")
                if here and url and _is_local(url):
                    served = ask_server(url)
                    if served is None:
                        serving = "not serving"
                    else:
                        serving = "serving" if (not served or name.split("/", 1)[-1] in served) else "not served"
                out.append(Offer(harness, name, "OpenCode settings", runs_on, serving))
            if not models:
                out.append(Offer(harness, "", "no model in OpenCode settings", ""))
        elif harness == "qwen_code":
            m = qwen_model(qw)
            out.append(Offer(harness, m, "Qwen Code settings" if m else "no model in Qwen Code settings",
                             "", profile=harness in policy.harnesses))
        elif facts is not None:
            for m in facts.models or ("",):
                out.append(Offer(harness, m, "murmurent's list" if m else "no models listed", facts.place))
        else:
            out.append(Offer(harness, "", "found; murmurent has no profile for it yet", "", profile=False))
    def same(o: Offer, r: Any, loose: bool) -> bool:
        """A route belongs on a row with its harness and model, and, where the
        row names a place, the same place: a route to this computer never
        lends its tiers to a cloud row."""
        model = (not o.model and loose) or r.model in (o.model, o.model.split("/", 1)[-1])
        return r.harness == o.harness and model and (o.runs_on not in _hp.PLACES or o.runs_on == r.place)

    for o in out:
        o.profile = o.profile and o.harness in policy.harnesses
        tiers: list[str] = []
        for r in routes:
            if same(o, r, loose=True):
                tiers += [t for t in r.data if t not in tiers]
        o.allowed_for = tiers
    # A route this machine's harness can take but no row shows at its place.
    for r in routes:
        if any(o.harness == r.harness for o in out) and not any(same(o, r, loose=False) for o in out):
            out.append(Offer(r.harness, r.model, f"lab route {r.kind}", r.place, "", list(r.data)))
    return out


def build(members: list[_mp.Member] | None = None, runner: _mp.Runner | None = None,
          ask_server: Any = served_models, workers: int = 8) -> HarnessMap:
    """Ask every machine in the person's set, in parallel."""
    problems: list[str] = []
    if members is None:
        machines = _mp.load_machines()
        problems += machines.problems
        members = _mp.person_set(machines)
    policy = _hp.load_harnesses()
    problems += policy.problems
    routes, route_problems = _routes()
    problems += route_problems

    def one(member: _mp.Member) -> MachineRow:
        m = member.machine
        kind = m.profile + (f" via {m.via}" if m.via else "")
        row = MachineRow(name=m.name, kind=kind)
        if not member.set_up:
            row.set_up = False
            row.problem = _mp.setup_hint(m, member)
            return row
        try:
            probe = _mp.probe_for(member, runner)
            code, out, err = probe._run("bash -lc " + _quote(PROBE_SCRIPT), PROBE_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - one machine never takes the table down
            row.problem = f"unreachable: {exc}"
            return row
        if code != 0 and "BIN " not in out and "OC-" not in out:
            row.problem = (err or out).strip().splitlines()[-1][:200] if (err or out).strip() else f"exit {code}"
            return row
        row.reachable = True
        row.programs, oc, qw, row.notes = parse_probe(out)
        row.offers = offers_for(row, oc, qw, policy, routes, here=m.is_local(), ask_server=ask_server)
        return row

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(members) or 1))) as pool:
        rows = list(pool.map(one, members))
    return HarnessMap(machines=rows, checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      problems=problems)


def _quote(s: str) -> str:
    import shlex
    return shlex.quote(s)


# ---------------------------------------------------------------------------
# The last answer
# ---------------------------------------------------------------------------


def state_file(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    home = Path(env.get("MURMURENT_HOME") or (Path.home() / ".murmurent")).expanduser()
    return home / "harness_map.json"


def save(result: HarnessMap, env: dict[str, str] | None = None) -> None:
    path = state_file(env)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result.to_dict(), indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def load_saved(env: dict[str, str] | None = None) -> dict[str, Any] | None:
    try:
        data = json.loads(state_file(env).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
