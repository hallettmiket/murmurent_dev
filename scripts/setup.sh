#!/usr/bin/env bash
# Purpose: One-shot per-machine wiring of murmurent into ~/.claude/.
#          Makes murmurent the default Claude Code commons for every
#          project on this machine — re-points ~/.claude/agents/ at
#          murmurent's commons, links the murmurent CLAUDE.md as the
#          global default, and installs murmurent's hooks + MCP servers
#          into ~/.claude/settings.json.
# Author:  Mike Hallett (with Claude Code)
# Date:    2026-05-15
# Usage:   bash scripts/setup.sh
#
# Idempotent. Re-running:
#   - Replaces existing murmurent symlinks (no-op when target unchanged).
#   - Replaces generic_cc symlinks at the same path (legacy migration).
#   - SKIPS files in ~/.claude/agents/ that aren't symlinks
#     (preserves user-authored agent files).
#   - SKIPS ~/.claude/CLAUDE.md if it exists and isn't a symlink
#     (preserves a hand-written global context).
#
# Side effects:
#   - ~/.claude/agents/<agent>.md       → <repo>/agents/<agent>.md
#   - ~/.claude/CLAUDE.md               → <repo>/CLAUDE.md          (if absent)
#   - ~/.agents/skills/<skill>          → <repo>/skills/<skill>     (Antigravity only)
#   - ~/.claude/settings.json           ← murmurent hooks + MCP merged in

set -euo pipefail

# Ensure ~/.local/bin (where `uv tool install` puts the murmurent shim) is
# on PATH — non-login shells (this script's default invocation) don't
# source ~/.profile, so murmurent won't be findable without this.
export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
# Claude Code reads ~/.claude unless CLAUDE_CONFIG_DIR names another folder,
# and then it reads nothing under ~/.claude. Wire the folder it reads. (A
# value set only in a settings file's env block is not seen here; `murmurent
# install` asks Claude Code and finds it.)
CC_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
if [[ "$CC_DIR" != /* ]]; then
  echo "CLAUDE_CONFIG_DIR is \"$CC_DIR\", which is not a full path. Claude Code takes it as it" >&2
  echo "stands, so it reads a different folder from each folder it is started in, and there" >&2
  echo "is no one folder to install into. Set CLAUDE_CONFIG_DIR to a full path. Nothing was done." >&2
  exit 1
fi
AGENTS_SRC="$REPO_DIR/agents"
RULES_SRC="$REPO_DIR/rules"
SKILLS_SRC="$REPO_DIR/skills"
STYLES_SRC="$REPO_DIR/output_styles"
CLAUDE_MD_SRC="$REPO_DIR/CLAUDE.md"

# Traffic-light helpers — match the dashboard's probe pill semantics
# so output reads the same way as the install flow.
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { printf '  \033[31m✗\033[0m %s\n' "$*"; }

if [[ ! -d "$AGENTS_SRC" ]]; then
  fail "murmurent commons not found at $AGENTS_SRC"
  fail "run this script from inside a murmurent clone (or fix REPO_DIR resolution)"
  exit 1
fi

if [[ "$CC_DIR" != "$HOME/.claude" ]]; then
  echo "Note: CLAUDE_CONFIG_DIR is set, so Claude Code reads $CC_DIR, not ~/.claude."
  echo "      Where a line below says ~/.claude, read $CC_DIR."
fi

# A folder made here is the member's alone, and so is any folder made on the
# way to it: its settings hold commands that run as them.
[[ -d "$CC_DIR" ]] || (umask 077 && mkdir -p "$CC_DIR")
mkdir -p "$CC_DIR/agents"

echo "[1/5] Wiring ~/.claude/agents/ → $AGENTS_SRC/"
swept_legacy=0
created=0
preserved=0
for src in "$AGENTS_SRC"/*.md; do
  [[ -f "$src" ]] || continue
  name="$(basename "$src")"
  dest="$CC_DIR/agents/$name"
  # Three cases for the destination:
  #   (a) symlink → already a murmurent/generic_cc commons link: replace
  #   (b) regular file → user-authored agent override: leave alone
  #   (c) absent → create symlink
  if [[ -L "$dest" ]]; then
    target="$(readlink "$dest")"
    case "$target" in
      */repos/generic_cc/agents/*)
        ln -sfn "$src" "$dest"
        ok "migrated $name (generic_cc → murmurent)"
        swept_legacy=$((swept_legacy + 1))
        ;;
      "$src")
        ok "$name already murmurent"
        ;;
      *)
        ln -sfn "$src" "$dest"
        ok "re-pointed $name → murmurent"
        ;;
    esac
  elif [[ -f "$dest" ]]; then
    warn "preserved user-authored $name (not a symlink) — delete it manually if you want murmurent's version"
    preserved=$((preserved + 1))
  else
    ln -sfn "$src" "$dest"
    ok "created $name → murmurent"
    created=$((created + 1))
  fi
done
# Remove links left behind when an agent is renamed or retired
# (e.g. cable_guy -> millwright): they point into this repo's agents/
# but the file they name no longer exists.
for dest in "$CC_DIR/agents"/*.md; do
  [[ -L "$dest" && ! -e "$dest" ]] || continue
  case "$(readlink "$dest")" in
    "$AGENTS_SRC"/*)
      rm -f "$dest"
      ok "removed stale link $(basename "$dest") (agent renamed or retired)"
      ;;
  esac
done
echo "  -- migrated $swept_legacy generic_cc symlinks, created $created new, preserved $preserved user files."

echo
echo "[2/5] Wiring ~/.claude/rules/ → $RULES_SRC/"
# Same idempotent pattern as agents: replace existing murmurent symlinks,
# preserve user-authored .md files, create missing ones. Skips the step
# entirely when murmurent has no rules/ dir yet (back-compat with older
# clones that pre-date the rules layer).
if [[ -d "$RULES_SRC" ]]; then
  mkdir -p "$CC_DIR/rules"
  rules_created=0
  rules_preserved=0
  for src in "$RULES_SRC"/*.md; do
    [[ -f "$src" ]] || continue
    name="$(basename "$src")"
    dest="$CC_DIR/rules/$name"
    if [[ -L "$dest" ]]; then
      ln -sfn "$src" "$dest"
      ok "re-pointed rules/$name → murmurent"
    elif [[ -f "$dest" ]]; then
      warn "preserved user-authored rules/$name (not a symlink) — delete to use murmurent's version"
      rules_preserved=$((rules_preserved + 1))
    else
      ln -sfn "$src" "$dest"
      ok "created rules/$name → murmurent"
      rules_created=$((rules_created + 1))
    fi
  done
  # Deployment-specific rules (a centre's own Slack IDs, private repos, local
  # conventions) live in rules/local/ and are NOT part of the public release.
  # A public clone simply has no such directory and skips this block.
  if [[ -d "$RULES_SRC/local" ]]; then
    for src in "$RULES_SRC"/local/*.md; do
      [[ -f "$src" ]] || continue
      name="$(basename "$src")"
      dest="$CC_DIR/rules/$name"
      if [[ -L "$dest" ]]; then
        ln -sfn "$src" "$dest"
        ok "re-pointed rules/$name → murmurent (local)"
      elif [[ -f "$dest" ]]; then
        warn "preserved user-authored rules/$name (not a symlink)"
        rules_preserved=$((rules_preserved + 1))
      else
        ln -sfn "$src" "$dest"
        ok "created rules/$name → murmurent (local)"
        rules_created=$((rules_created + 1))
      fi
    done
  fi
  echo "  -- created $rules_created new rules, preserved $rules_preserved user files."
else
  warn "no rules/ dir in murmurent — skipping"
fi

echo
echo "[3/5] Wiring ~/.claude/CLAUDE.md → $CLAUDE_MD_SRC"
if [[ ! -e "$CLAUDE_MD_SRC" ]]; then
  warn "$CLAUDE_MD_SRC is missing — skipping global CLAUDE.md link"
elif [[ -L "$CC_DIR/CLAUDE.md" ]]; then
  ln -sfn "$CLAUDE_MD_SRC" "$CC_DIR/CLAUDE.md"
  ok "re-pointed ~/.claude/CLAUDE.md → murmurent CLAUDE.md"
elif [[ -f "$CC_DIR/CLAUDE.md" ]]; then
  warn "~/.claude/CLAUDE.md is a regular file — preserved. Delete or rename it if you want murmurent's version."
else
  ln -sfn "$CLAUDE_MD_SRC" "$CC_DIR/CLAUDE.md"
  ok "created ~/.claude/CLAUDE.md → murmurent CLAUDE.md"
fi

echo
echo "[4/5] Installing murmurent hooks + MCP into ~/.claude/settings.json"
# Prefer the user's murmurent binary if on PATH; fall back to module
# invocation through the repo's venv. The --hooks flag is the only
# phase implemented so far.
if command -v murmurent >/dev/null 2>&1; then
  murmurent install --hooks && ok "hooks installed"
else
  warn "murmurent CLI not on PATH; trying repo-relative invocation"
  if [[ -x "$REPO_DIR/.venv/bin/murmurent" ]]; then
    "$REPO_DIR/.venv/bin/murmurent" install --hooks && ok "hooks installed (via .venv)"
  else
    fail "murmurent binary not found — run \`uv tool install --python 3.12 -e .\` from $REPO_DIR first"
    exit 2
  fi
fi

echo
echo "[5/5] Wiring ~/.claude/skills/ → $SKILLS_SRC/"
# Skills are directories (each contains SKILL.md), so we symlink the
# DIRECTORY itself rather than per-file. Same idempotent pattern as
# agents/rules: replace existing murmurent symlinks, preserve
# user-authored skill directories (don't clobber a hand-written
# skill that happens to share a name).
if [[ -d "$SKILLS_SRC" ]]; then
  mkdir -p "$CC_DIR/skills"
  skills_created=0
  skills_preserved=0
  for src_dir in "$SKILLS_SRC"/*/; do
    [[ -d "$src_dir" ]] || continue
    src_dir="${src_dir%/}"
    name="$(basename "$src_dir")"
    dest="$CC_DIR/skills/$name"
    if [[ -L "$dest" ]]; then
      ln -sfn "$src_dir" "$dest"
      ok "re-pointed skills/$name → murmurent"
    elif [[ -e "$dest" ]]; then
      warn "preserved user-authored skills/$name (not a symlink) — delete to use murmurent's version"
      skills_preserved=$((skills_preserved + 1))
    else
      ln -sfn "$src_dir" "$dest"
      ok "created skills/$name → murmurent"
      skills_created=$((skills_created + 1))
    fi
  done
  echo "  -- created $skills_created new skills, preserved $skills_preserved user dirs."
else
  warn "no skills/ dir in murmurent — skipping"
fi

# Antigravity (2.36.0 and later) also finds skills in ~/.agents/skills. Linking
# murmurent's there lets a member on Antigravity use the same commands, such as
# /murmurent-push, instead of the system's own. Only when Antigravity is on this
# machine (its settings live in ~/.gemini) or the shared folder already exists.
# Same rules: re-point our links, never touch a member's own skill directory.
AGENTS_SKILLS="$HOME/.agents/skills"
if [[ -d "$SKILLS_SRC" && ( -d "$HOME/.gemini" || -d "$AGENTS_SKILLS" ) ]]; then
  echo
  echo "Wiring ~/.agents/skills/ → $SKILLS_SRC/ (for Antigravity)"
  mkdir -p "$AGENTS_SKILLS"
  for src_dir in "$SKILLS_SRC"/*/; do
    [[ -d "$src_dir" ]] || continue
    src_dir="${src_dir%/}"
    name="$(basename "$src_dir")"
    dest="$AGENTS_SKILLS/$name"
    if [[ -L "$dest" || ! -e "$dest" ]]; then
      ln -sfn "$src_dir" "$dest"
      ok "linked ~/.agents/skills/$name → murmurent"
    else
      warn "preserved your own ~/.agents/skills/$name (not a symlink)"
    fi
  done
fi

echo
echo "Wiring ~/.claude/output-styles/ → $STYLES_SRC/"
# Output styles change how Claude Code WRITES, as distinct from what it knows.
# murmurent ships one, "Plain English", because every document this project
# produces is read by researchers rather than by software engineers, and the
# default register is the wrong one for that audience. Linking it only makes it
# available; selecting it is per-machine, via `/config` -> Output style.
if [[ -d "$STYLES_SRC" ]]; then
  mkdir -p "$CC_DIR/output-styles"
  styles_created=0
  styles_preserved=0
  for src in "$STYLES_SRC"/*.md; do
    [[ -f "$src" ]] || continue
    name="$(basename "$src")"
    dest="$CC_DIR/output-styles/$name"
    if [[ -L "$dest" ]]; then
      ln -sfn "$src" "$dest"
      ok "re-pointed output-styles/$name → murmurent"
    elif [[ -f "$dest" ]]; then
      warn "preserved user-authored output-styles/$name (not a symlink)"
      styles_preserved=$((styles_preserved + 1))
    else
      ln -sfn "$src" "$dest"
      ok "created output-styles/$name → murmurent"
      styles_created=$((styles_created + 1))
    fi
  done
  echo "  -- created $styles_created new output styles, preserved $styles_preserved user files."
  echo "  -- select one with /config -> Output style, then restart Claude Code."
else
  warn "no output_styles/ dir in murmurent — skipping"
fi

# ── Dangling commons links ────────────────────────────────────────────────────
# An agent retired from the commons, or a rule renamed, leaves a symlink in
# ~/.claude/ that points at nothing, and Claude Code loads the broken link every
# session. Only links INTO this clone are removed; a link into a personal vault
# or anywhere else is the member's own and stays as it is.
echo
echo "Dangling commons links:"
pruned=0
for dir in "$CC_DIR/agents" "$CC_DIR/rules" "$CC_DIR/skills" "$CC_DIR/output-styles" "$HOME/.agents/skills"; do
  [[ -d "$dir" ]] || continue
  sub="${dir#$HOME/}"
  for dest in "$dir"/*; do
    [[ -L "$dest" && ! -e "$dest" ]] || continue
    target="$(readlink "$dest")"
    case "$target" in
      "$REPO_DIR"/*)
        rm -f "$dest"
        ok "removed dangling $sub/$(basename "$dest") (it left the commons)"
        pruned=$((pruned + 1))
        ;;
    esac
  done
done
[[ $pruned -eq 0 ]] && ok "none"

# ── Personal vault agents + forks (issue #80) ─────────────────────────────────
# After the commons symlinks, re-materialise this member's OWN agents from
# their personal vault: <vault>/agents/*.md (symlinked) and
# <vault>/agent_forks/*.md (hardlinked, so the loop above preserves them on
# re-runs). Covers the second-machine case: a vault pull brings the files,
# this step loads them into ~/.claude/agents/. Idempotent + best-effort; a
# machine with no registered vault just skips.
echo
echo "Personal vault agents:"
if command -v murmurent >/dev/null 2>&1; then
  if murmurent agent relink; then
    ok "re-linked personal vault agents + forks into ~/.claude/agents/"
  else
    warn "couldn't re-link personal vault agents (run \`murmurent agent relink\` manually)"
  fi
elif [[ -x "$REPO_DIR/.venv/bin/murmurent" ]]; then
  if "$REPO_DIR/.venv/bin/murmurent" agent relink; then
    ok "re-linked personal vault agents + forks into ~/.claude/agents/ (via .venv)"
  else
    warn "couldn't re-link personal vault agents (run \`murmurent agent relink\` manually)"
  fi
else
  warn "murmurent CLI not found — skipping personal-agent re-link"
fi

# ── One-click dashboard launcher (every member: mayor, PI, member) ────────────
# `murmurent launcher` makes the icon on every install route (#156): an app in
# ~/Applications on a Mac, an applications-menu entry on Linux.
echo
echo "Dashboard launcher:"
if command -v murmurent >/dev/null 2>&1; then
  if murmurent launcher; then
    :
  else
    warn "couldn't create the dashboard icon (run: murmurent launcher)"
  fi
else
  warn "murmurent CLI not found; skipping the dashboard icon (later: murmurent launcher)"
fi

echo
echo "Done. Verify with:"
echo "  ls -la ~/.claude/agents/   # should show symlinks into $AGENTS_SRC"
echo "  ls -la ~/.claude/skills/   # should show symlinks into $SKILLS_SRC
  ls -la ~/.claude/output-styles/   # should show symlinks into $STYLES_SRC"
echo "  grep -c murmurent.hooks ~/.claude/settings.json   # should be > 0"
