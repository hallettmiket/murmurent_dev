"""Global test guards.

The most important one: **never let the test suite make a live Slack call**,
even on a developer machine that has a real ``~/.config/murmurent/slack-token``.
Without this, tests that exercise notification paths (join requests, SEA
lifecycle, broadcasts) would resolve the real token from that file and post
fixture data (``@diego``, ``p_test``, …) into a real workspace channel.
"""

from __future__ import annotations

from pathlib import Path

import pytest

# The graded cases carry small test files of their own (the inspector's
# fixtures). They are run by `murmurent agent eval`, not by this suite.
collect_ignore_glob = ["agent_eval/cases/*"]


@pytest.fixture(autouse=True)
def _no_live_slack(monkeypatch):
    """Neutralise Slack token resolution for every test.

    Clears ambient env tokens and points the token-file fallback at a
    nonexistent path, so ``slack_notify._token()`` returns ``None`` by default
    and all posting/invite helpers no-op. A test that specifically needs a
    token still opts in with ``monkeypatch.setenv(...)`` (and mocks ``httpx``);
    env is checked before the file, so those keep working.
    """
    from murmurent.dashboard import slack_notify as _sn

    monkeypatch.delenv("MURMURENT_SLACK_TOKEN", raising=False)
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    # The dashboard's background pull of the roster and vault (#187) must
    # never touch a real repository from a test.
    monkeypatch.setenv("MURMURENT_NO_AUTO_PULL", "1")
    monkeypatch.setattr(_sn, "_TOKEN_FILE", Path("/nonexistent/wigamig-test-slack-token"))
    # Drop any token cached by a prior test. A test may itself monkeypatch
    # _token to a plain callable (no cache_clear), so guard the attribute.
    getattr(_sn._token, "cache_clear", lambda: None)()
    yield
    getattr(_sn._token, "cache_clear", lambda: None)()


@pytest.fixture(autouse=True)
def _no_autokey(monkeypatch):
    """Never mint an ed25519 keypair in the developer's real ``~/.murmurent`` just
    because a test invoked the CLI (the ``cli`` group callback auto-generates one
    on first run). Bootstrap tests opt back in with ``monkeypatch.delenv`` + an
    isolated ``MURMURENT_HOME``."""
    monkeypatch.setenv("MURMURENT_NO_AUTOKEY", "1")


@pytest.fixture(autouse=True)
def _isolate_systemd_units(monkeypatch, tmp_path):
    """Point ``XDG_CONFIG_HOME`` at a per-test temp dir, so no test can write a
    timer into the real ``~/.config/systemd/user``.

    A test that installs a schedule writes the unit files before it calls
    ``systemctl``; run on the lab server, one such test replaced the weekly
    space scan's unit with one pointing at pytest's temporary folders, and the
    scan's reports went nowhere for five weeks."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "_xdg_config"))


@pytest.fixture(autouse=True)
def _isolate_wigamig_home(monkeypatch, tmp_path):
    """Point ``MURMURENT_HOME`` at a per-test temp dir. Everything that reads
    ``~/.murmurent`` at runtime — the dashboard's netname enforcement + card
    verification, key generation, the issuance/revocation stores — is then
    isolated, so a test can neither read nor pollute the developer's real home
    (a leaked ``identity.yaml`` there used to 403 unrelated dashboard tests).
    Tests that need a specific home simply set ``MURMURENT_HOME`` again."""
    monkeypatch.setenv("MURMURENT_HOME", str(tmp_path / "_wig_home"))
    # Never the real lab data folder: an account whose environment points
    # MURMURENT_DATA_ROOT at the lab's data root once left test folders
    # (p_act, demo_local, ...) in its append_only/ (#206). A test that needs
    # its own data root sets it again.
    monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    from murmurent.core import lab_vm as _lab_vm
    monkeypatch.setattr(_lab_vm, "DEFAULT_LAB_VM_ROOT", tmp_path / "_data_root")


@pytest.fixture(autouse=True)
def _isolate_machine_settings(monkeypatch, tmp_path):
    """Point ``machine_settings.MACHINE_FILE`` at a per-test temp path.

    ``machine.yaml`` lives at the real ``~/.murmurent`` (not ``MURMURENT_HOME``-
    aware), so without this any code that resolves the personal vault through
    it — e.g. ``agent_forks.forks_dir()`` preferring ``<vault>/agent_forks/``
    (issue #80) — would read the developer's REAL vault registration and could
    leak test writes into it. Tests that need a specific machine.yaml still
    just ``monkeypatch.setattr`` it again."""
    from murmurent.dashboard import machine_settings as _ms

    monkeypatch.setattr(_ms, "MACHINE_FILE", tmp_path / "_machine.yaml")
    # core.repo reads the same file for repos_root (#166); point it at the same place.
    from murmurent.core import repo as _repo_mod
    monkeypatch.setattr(_repo_mod, "MACHINE_SETTINGS_FILE", tmp_path / "_machine.yaml")


@pytest.fixture(autouse=True)
def _isolate_audit_log(monkeypatch, tmp_path):
    """Keep a test's audit rows out of the log of whoever runs the tests.

    The audit hook always writes the member's own log, wherever
    ``MURMURENT_AUDIT_LOG_DIR`` points (issue #455), so a test that sets only
    that variable would add its rows to the developer's real
    ``~/.claude/murmurent-audit``. A test that gives itself a home folder keeps
    it; any other test gets a throwaway one for the audit hook alone."""
    from murmurent.hooks import audit as _audit

    real = Path.home()
    monkeypatch.setattr(_audit, "_home",
                        lambda: Path.home() if Path.home() != real else tmp_path / "_audit_home")


@pytest.fixture(autouse=True)
def _isolate_repos_root(monkeypatch, tmp_path):
    """Point ``MURMURENT_REPOS_ROOT`` at a per-test temp dir so anything that creates
    a lab-mgmt repo (``pi-init`` → ``~/repos/wigamig_<lab>``) never writes into the
    developer's real ``~/repos``."""
    monkeypatch.setenv("MURMURENT_REPOS_ROOT", str(tmp_path / "_repos"))


@pytest.fixture(autouse=True)
def _isolate_lab_mgmt_and_lab_info(monkeypatch, tmp_path):
    """Point the lab_mgmt + lab_info resolution at per-test temp dirs.

    Without this, a test that never sets ``MURMURENT_LAB_MGMT_REPO`` falls
    through the (isolated, hence empty) pinned pointer to the developer's
    REAL ``~/repos/lab_mgmt`` — which is how five test cert-project records
    (lab: '', pytest tmp paths) leaked into it on 2026-07-09. Same story
    for the centre registry. Tests that need specific paths still just
    setenv again — fixture-level setenv overrides this autouse default.
    """
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "_lab_mgmt"))
    monkeypatch.setenv("MURMURENT_LAB_INFO_ROOT", str(tmp_path / "_lab_info"))


@pytest.fixture(autouse=True)
def _isolate_systemd_units(monkeypatch, tmp_path):
    """Point ``XDG_CONFIG_HOME`` at a per-test temp dir, so a test that installs
    a systemd user timer (the space scan, the etiquette check) writes its units
    there and never into the developer's real ``~/.config/systemd/user``. One
    test that did not set it wrote pytest temp paths into the lab server's live
    space-scan unit, and the scan of 2026-10-25 ran against an empty data root."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "_xdg_config"))


@pytest.fixture(autouse=True)
def _no_real_claude_code_version(monkeypatch):
    """The installer asks the ``claude`` on the path for its version, to choose
    the form of one permission rule. A test must not depend on what is
    installed on the machine it runs on, so here the version is unknown. A
    test that needs one sets ``claude_code_version`` again."""
    from murmurent.core import harness_claude_code as _cc
    monkeypatch.setattr(_cc, "claude_code_version", lambda: None)


@pytest.fixture(autouse=True)
def _no_real_claude_json(monkeypatch, tmp_path):
    """Keep the member's own ``~/.claude.json`` out of the tests.

    The installer writes the MCP servers to ``~/.claude.json`` unless told
    another file, and the entries name the interpreter that is running. A test
    that installs into a temporary settings file therefore re-pointed the real
    ``~/.claude.json`` at whatever copy of the repository ran the suite. Here
    that file is a temporary one, unless the test has moved the home folder
    itself, in which case its own ``~/.claude.json`` is used as before."""
    from murmurent.core import harness_claude_code as _cc

    real_home = Path.home()

    def _mcp_file() -> Path:
        home = Path.home()
        return tmp_path / "_claude.json" if home == real_home else home / ".claude.json"

    monkeypatch.setattr(_cc, "default_mcp_path", _mcp_file)


@pytest.fixture(autouse=True)
def _no_real_claude_code_folder(monkeypatch):
    """Setup, the install and the doctor ask where Claude Code keeps its
    settings: ``CLAUDE_CONFIG_DIR``, and the ``claude`` on the path. A test
    must not follow either to a real folder on the machine it runs on, so
    here the variable is unset and Claude Code is never asked. A test that
    needs one sets it again.

    They also say when that folder can be written by others. Whether a
    temporary folder can depends on the machine's umask and on its disk (some
    shared disks keep every folder writable by its group), so that finding
    is silenced here; the tests about it put the real check back."""
    from murmurent.core import harness_claude_code as _cc
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(_cc, "claude_code_folder", lambda: None)
    monkeypatch.setattr(_cc, "_folder_risk", lambda folder, *, moved: "")


@pytest.fixture(autouse=True)
def _isolate_install_guard_cache(monkeypatch, tmp_path):
    """Keep the package-install guard's remembered answers out of the real
    ``~/.murmurent/cache`` of whoever runs the tests. The guard keeps them in
    the member's own home on purpose, whatever ``MURMURENT_HOME`` says
    (docs/install_guard.md), so a test's made-up answers would otherwise be
    found by the real guard for a day."""
    from murmurent.hooks import install_guard as _ig

    monkeypatch.setattr(_ig, "_home", lambda: tmp_path / "_install_guard_home")
