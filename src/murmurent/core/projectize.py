"""
Purpose: Single chokepoint for "make this clone a murmurent project".
Author: Mike Hallett (with Claude Code)
Date: 2026-05-17
Input: Path to a git working tree on this machine + project metadata
       (lead, members, sensitivity, agents) + the
       installation context (machine_type, hostname, username,
       lab_base, raw/refined/notebook paths, optional ssh_remote).
Output: ``ProjectizeResult`` — list of :class:`preflight.Probe` rows
        + paths to every artefact written.

Both ``POST /api/inventory/adopt`` and ``POST /api/workspace/initialize``
need the same four side effects, in this order:

  1. **CHARTER.md** at the clone root — skipped if present (refuses to
     overwrite hand-edited metadata).
  2. **Cert-project registry** entry at ``<lab-mgmt>/cert_projects/<name>.md``
     (the authoritative project store that replaced the CHARTER-mirror
     registry) — carries name/lab/sensitivity/lead/members + the clone
     location (code_repo/host/remote_path) so reconcile can find it.
  3. **Installation manifest** at ``~/.murmurent/installations/<name>.yaml``
     — written every time, carries member + paths + agents picked.
  4. **Layer-2 CC bootstrap** — ``.claude/agents/`` symlinks into the
     murmurent commons + ``CLAUDE.md`` stub.

This module exists so the two endpoints can't drift. Before it existed,
``adopt`` wrote (1) + (4) only — repos adopted from the Repos panel
never showed up in Projects or Installations. ``workspace_initialize``
wrote (3) + (4) but assumed (1) existed already (404'd otherwise), so
the Repos panel's "+ install" on a bare clone went nowhere.
"""

from __future__ import annotations

from .commons import commons_root as _commons_root_pz

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import charter as _charter
from . import preflight as _pf
from . import project_cc_init as _cci
from .projects import ProjectSummary
from .repo import murmurent_repo_root


INSTALLATIONS_DIR_DEFAULT = Path.home() / ".murmurent" / "installations"


@dataclass
class ProjectizeResult:
    """What ``make_wigamig_project`` produced.

    ``probes`` carries one row per step so the UI can render the same
    green/yellow/red ladder the install wizard already uses. The
    ``*_path`` fields are absolute paths to artefacts the caller may
    want to surface in success messages (e.g. "wrote CHARTER.md at …").
    """

    probes: list[_pf.Probe] = field(default_factory=list)
    charter_path: Path | None = None
    registry_path: Path | None = None
    manifest_path: Path | None = None


def make_wigamig_project(
    *,
    clone_path: Path,
    project: str,
    lead: str,
    members: list[str],
    sensitivity: str = "standard",
    description: str = "",
    agents: list[str] | None = None,
    member: str = "",
    machine_type: str = "laptop",
    hostname: str = "",
    username: str = "",
    has_direct_access: bool = True,
    lab_base: str = "~/wigamig",
    raw_path: str = "~/wigamig/raw",
    refined_path: str = "~/wigamig/refined",
    notebook_path: str = "~/wigamig/lab_notebooks",
    ssh_remote: str | None = None,
    remote_home: str | None = None,
    mount_point: str | None = None,
    infra_components: list[str] | None = None,
    reb_number: str | None = None,
    reb_expires: str | None = None,
    data_residency: str | None = None,
    installations_dir: Path | None = None,
    today: str | None = None,
) -> ProjectizeResult:
    """Run all four projectize steps. Idempotent — re-running on a
    repo that already has CHARTER.md / lab_mgmt entry preserves them.

    The caller is responsible for path validation (clone_path exists,
    is under ~/repos, is a git working tree). This function trusts its
    input — the endpoint layer applies the policy guards.
    """
    today = today or _dt.date.today().isoformat()
    agents = list(agents or [])
    members = list(members)
    infra_components = list(infra_components or [])
    installations_dir = installations_dir or INSTALLATIONS_DIR_DEFAULT
    result = ProjectizeResult()

    # ---- 1. CHARTER.md --------------------------------------------------
    # Render upfront — both local and SSH paths need the same body. If
    # the metadata is invalid the schema check fires before we touch
    # any filesystem (local or remote).
    try:
        charter_text = _charter.render_charter(
            project=project,
            lead=lead,
            members=members,
            sensitivity=sensitivity,
            description=description or f"Adopted clone at {clone_path}.",
            reb_number=reb_number,
            reb_expires=reb_expires,
            data_residency=data_residency,
            created=today,
            repo_kind="github",
        )
    except _charter.CharterError as exc:
        result.probes.append(_pf.Probe(
            name="charter", status="fail",
            detail=str(exc), required=True,
        ))
        return result

    charter_path = clone_path / "CHARTER.md"
    result.charter_path = charter_path
    if ssh_remote:
        # SSH branch: CHARTER + bootstrap happen in one batched session
        # on the remote host. We collect those probes here so they
        # render in the same place the local branch's probes do.
        from . import hosts as _hosts_resolve
        from . import remote_adopt as _radopt
        try:
            host_obj = _hosts_resolve.resolve(ssh_remote)
        except _hosts_resolve.HostNotFound as exc:
            result.probes.append(_pf.Probe(
                name="ssh_host", status="fail",
                detail=str(exc), required=True,
            ))
            # Fall through so the local manifest + registry still land —
            # the user can re-run remote adopt after fixing the host.
        else:
            # When ``ssh_remote`` is set, ``clone_path`` is interpreted
            # as the path on the *remote host*, NOT the laptop. The
            # caller is responsible for synthesizing the right value
            # (typically ``<host.project_root>/<project>``). This keeps
            # projectize stateless about which side owns which path —
            # both branches treat ``clone_path`` as authoritative for
            # the target host.
            remote_probes = _radopt.adopt_remote_clone(
                host=host_obj,
                clone_path=str(clone_path),
                project=project,
                charter_text=charter_text,
                agents=agents,
            )
            result.probes.extend(remote_probes)
    elif charter_path.exists():
        result.probes.append(_pf.Probe(
            name="charter", status="ok",
            detail=f"{charter_path} (already exists, preserved)",
            required=True,
        ))
    else:
        charter_path.write_text(charter_text, encoding="utf-8")
        result.probes.append(_pf.Probe(
            name="charter", status="ok",
            detail=f"wrote {charter_path}", required=True,
        ))

    # The decision log and the record of defects every project keeps (#393).
    # Never replaces a file the clone already has. Local clones only: a
    # remote clone gets them when ``murmurent project new`` runs there.
    if not ssh_remote:
        from . import project_starter as _starter
        try:
            added = _starter.write_starter_files(clone_path)
            result.probes.append(_pf.Probe(
                name="starter_files", status="ok", required=False,
                detail=("wrote " + ", ".join(str(p.relative_to(clone_path)) for p in added))
                       if added else "decision log and defect record already present"))
        except OSError as exc:
            result.probes.append(_pf.Probe(
                name="starter_files", status="warn", required=False, detail=str(exc)))

    # ---- 2. Lab-mgmt registry ------------------------------------------
    # Build a synthesized ProjectSummary — we don't re-parse the CHARTER
    # we just wrote because we already have the source values.
    summary = ProjectSummary(
        name=project,
        path=clone_path,
        sensitivity=sensitivity,
        lead=lead,
        members=members,
    )
    # Register the project in the cert-project registry — the authoritative
    # project store (which replaced the CHARTER-mirror registry). Carries the
    # clone location (code_repo + host/remote_path) so `murmurent reconcile` can
    # find orphaned/unreachable clones.
    host_name = ssh_remote or "local"
    remote_path = ""
    if ssh_remote:
        rh = (remote_home or "").rstrip("/")
        # Remote clones live at <that host's project_root>/<name> (#166): take
        # the folder from its host record instead of assuming ~/repos.
        from . import hosts as _hosts_pz
        try:
            root = _hosts_pz.resolve(ssh_remote).project_root or _hosts_pz.DEFAULT_REMOTE_PROJECT_ROOT
        except _hosts_pz.HostNotFound:
            root = _hosts_pz.DEFAULT_REMOTE_PROJECT_ROOT
        root = root.rstrip("/")
        if rh and (root == "~" or root.startswith("~/")):
            root = rh + root[1:]
        remote_path = f"{root}/{project}"
    try:
        from . import cert_projects as _cp
        _cp.register_from_summary(summary, code_repo=str(clone_path),
                                  host=host_name, remote_path=remote_path,
                                  today=today)
        result.registry_path = _cp.project_path(project)
        result.probes.append(_pf.Probe(
            name="cert-project registry", status="ok",
            detail=f"registered {project}", required=False,
        ))
    except Exception as exc:  # noqa: BLE001 — lab_mgmt not configured / dangling
        result.probes.append(_pf.Probe(
            name="cert-project registry", status="warn",
            detail=f"skipped: {exc}", required=False,
        ))

    # ---- 3. Installation manifest --------------------------------------
    # Match the schema workspace_initialize used to write directly so
    # existing readers (snapshot.py, launchers) don't need updating.
    member_at = member if member.startswith("@") else f"@{member}" if member else f"@{lead.lstrip('@')}"
    manifest = {
        "member": member_at,
        "project": project,
        "machine_type": machine_type,
        "hostname": hostname,
        "username": username,
        "access": "direct" if has_direct_access else "ssh",
        "has_direct_access": has_direct_access,
        "lab_base": lab_base,
        "raw_path": raw_path,
        "refined_path": refined_path,
        "notebook_path": notebook_path,
        "ssh_remote": ssh_remote,
        "remote_home": remote_home,
        "mount_point": mount_point,
        "components": infra_components,
        "agents": agents,
        "status": "active",
        "created": today,
        "last_checked": today,
        "issues": [],
    }
    # Installation = project × machine: record which of the project's repos (code +
    # manuscript + …) are cloned on THIS machine. Best-effort — reconcile is the
    # authoritative aliveness check; this is a snapshot at install time.
    installed_repos: list[dict] = []
    try:
        from . import cert_projects as _cp
        cp = _cp.get(project)
        refs = list(cp.repos) if (cp and cp.repos) else []
    except Exception:  # noqa: BLE001 — lab-mgmt unavailable / dangling
        refs = []
    if not refs:                        # no cert-project → the single code clone
        p = Path(str(clone_path)).expanduser()
        installed_repos = [{"name": p.name, "role": "code",
                            "path": str(clone_path), "present": p.is_dir()}]
    else:
        for r in refs:
            lp = Path(r.path).expanduser() if r.path else None
            present = bool(lp) and lp.is_dir() and r.host == "local"
            installed_repos.append({"name": r.name, "role": r.role,
                                    "path": r.path, "present": present})
    manifest["repos"] = installed_repos
    try:
        installations_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = installations_dir / f"{project}.yaml"
        manifest_path.write_text(
            yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        result.manifest_path = manifest_path
        result.probes.append(_pf.Probe(
            name="installation manifest", status="ok",
            detail=f"wrote {manifest_path}", required=False,
        ))
    except OSError as exc:
        result.probes.append(_pf.Probe(
            name="installation manifest", status="fail",
            detail=f"write failed: {exc}", required=False,
        ))

    # ---- 4. Layer-2 CC bootstrap (local only) --------------------------
    # Remote installs run the equivalent on the remote host via
    # core.remote_install.install — caller handles that separately. The
    # remote SSH branch (above) already stamped the .murmurent.yaml marker
    # via remote_adopt's batched script.
    if not ssh_remote:
        # Readiness marker: a project repo is marker-ready, not CHARTER-ready
        # (issue #28). readiness keys on .murmurent.yaml only; the CHARTER.md
        # written in step 1 is the project document, not a readiness signal.
        try:
            from . import repo_ready as _rr
            mpath = _rr.ensure_marker(clone_path, agents=agents)
            result.probes.append(_pf.Probe(
                name="marker", status="ok",
                detail=f"wrote {mpath}", required=False))
        except Exception as exc:  # noqa: BLE001
            result.probes.append(_pf.Probe(
                name="marker", status="warn",
                detail=f"skipped: {exc}", required=False))
        for p in _cci.bootstrap_local(
            clone_path, _commons_root_pz(),
            agents=agents,
            project_name=project,
            raw_path=raw_path,
            refined_path=refined_path,
            notebook_path=notebook_path,
        ):
            result.probes.append(p)

    return result


__all__ = ["ProjectizeResult", "make_wigamig_project"]
