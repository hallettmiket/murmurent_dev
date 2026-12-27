"""
Purpose: The local model's pictures in the form a Windows shortcut needs
         (.ico, several sizes in one file).
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-27
Input:   assets/murmurent_inkling_icon.png, assets/murmurent_local_model_icon.png
Output:  The same names, ending in .ico.

Run:     uv run --no-project --with pillow python assets/make_windows_icons.py
"""

from pathlib import Path

from PIL import Image

SIZES = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]

for name in ("murmurent_inkling_icon", "murmurent_local_model_icon"):
    picture = Path(__file__).with_name(f"{name}.png")
    Image.open(picture).convert("RGBA").save(picture.with_suffix(".ico"), sizes=SIZES)
