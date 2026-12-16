#!/usr/bin/env python3
"""
Purpose: Where the lookout's reports live, for a machine without the `murmurent` command
         (the scheduled cloud run of murmurent's own lookout). The code is
         src/murmurent/core/lookout_reports.py, loaded here by its path so that nothing but
         the Python standard library and `gh` is needed. Everywhere murmurent is installed,
         use `murmurent lookout report ...` instead: the same commands.
Author: Mike Hallett (with Claude Code)
Date: 2026-12-16
Input/Output/Usage: as `murmurent lookout report --help`:
       python3 scripts/lookout_reports.py [--repo owner/name] where|list|view|post|comment|move-issues
"""
import importlib.util
import sys
from pathlib import Path

_CODE = Path(__file__).resolve().parents[1] / "src" / "murmurent" / "core" / "lookout_reports.py"
_spec = importlib.util.spec_from_file_location("lookout_reports_core", _CODE)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["lookout_reports_core"] = _mod
_spec.loader.exec_module(_mod)

if __name__ == "__main__":
    sys.exit(_mod.main())
