"""
Purpose: Draw the icon of the Murmurent Local Model app: an ink drop on a pale
         ground, so that it is told at a glance from the dashboard's white
         letter on purple. murmurent's own drawing, not a model maker's logo.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   sys.argv[1], the PNG to write. Needs Pillow:
         uv run --no-project --with pillow python assets/murmurent_local_model_icon.py assets/murmurent_local_model_icon.png
Output:  A 512 px rounded square.
"""

import math
import sys

from PIL import Image, ImageDraw

SIZE, SCALE = 512, 4          # drawn four times as large, then reduced: smooth edges
GROUND, INK, SHINE = "#FFE9B8", "#12355B", "#7FB2E5"


def drop(cx: float, tip: float, cy: float, r: float) -> list[tuple[float, float]]:
    """A drop: a circle, and two curves from its sides up to a point."""
    a = math.radians(20)                    # how far above the middle the curves leave the circle
    sx, sy = r * math.cos(a), cy - r * math.sin(a)
    round_part = [(cx + r * math.cos(t), cy + r * math.sin(t))
                  for t in (-a + i * (math.pi + 2 * a) / 200 for i in range(201))]
    # The curve leaves along the circle's edge, so there is no corner at the join.
    k = r * 0.95
    bend = (cx - sx + k * math.sin(a), sy - k * math.cos(a))
    left = [((1 - t) ** 2 * (cx - sx) + 2 * t * (1 - t) * bend[0] + t * t * cx,
             (1 - t) ** 2 * sy + 2 * t * (1 - t) * bend[1] + t * t * tip) for t in (i / 100 for i in range(101))]
    return round_part + left + [(2 * cx - x, y) for x, y in reversed(left)]


def main(out: str) -> None:
    n = SIZE * SCALE
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, n - 1, n - 1], radius=n // 7, fill=GROUND)
    r = 0.255 * n
    cy = 0.615 * n
    d.polygon(drop(n / 2, 0.10 * n, cy, r), fill=INK)
    q, w = 0.62 * r, int(0.045 * n)         # the light on its lower left
    d.arc([n / 2 - q, cy - q, n / 2 + q, cy + q], 100, 170, fill=SHINE, width=w)
    for deg in (100, 170):
        x, y = n / 2 + (q - w / 2) * math.cos(math.radians(deg)), cy + (q - w / 2) * math.sin(math.radians(deg))
        d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=SHINE)
    img.resize((SIZE, SIZE), Image.LANCZOS).save(out, "PNG")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: murmurent_local_model_icon.py <output.png>")
    main(sys.argv[1])
