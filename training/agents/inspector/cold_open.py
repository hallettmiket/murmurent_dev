"""The inspector's cold open: a building inspector walks a house the day before anyone moves in,
clipboard in hand. The front door does what it says; an empty room and a single guest hold; the
third stair, which the builder says copes with a missing board, has one missing, and nobody will
climb it until next month. The stamp comes down. The true part is the last line: the inspector
writes it down with how to fall through it, and does not pick up a hammer. Played before the title."""
from PIL import ImageDraw

from lib.agent_movie import Extra
from lib.draw import (AMBER, DIM, F_H, F_LABEL, F_MONO_S, F_TINY, PANEL, RED, TEXT, W, P,
                      appear, eout, rrect, stamp, text_c, wrap)

NARRATION = [
    "A new house. Built yesterday. Nobody has moved in yet. Good. That is when I come.",
    "Front door. It says it opens. It opens. Tick.",
    "An empty room: the lights still work. One guest alone: the stairs hold.",
    "Third stair. The builder says it copes with a missing board. There is a missing board. "
    "Nobody climbs it today. Next month, somebody will. Defect.",
    "I do not pick up a hammer. I write down the stair, and how to fall through it. The builder fixes it.",
]

CHECKS = [
    # (cue, line on the clipboard, passed)
    ("It opens", "front door opens", True),
    ("lights still work", "empty room: lights", True),
    ("the stairs hold", "one guest: stairs hold", True),
    ("Defect", "missing board: falls through", False),
]

FINE_PRINT = ("Each defect comes with the input that breaks it and a test that shows it. The inspector writes "
              "only new test files, never the code it tests, and fixes nothing: the builder does.")

WALL = (196, 176, 140)
FLOOR = (120, 88, 58)
ROOF = (150, 70, 60)
SKY_DAY = (70, 110, 160)
GROUND = (60, 96, 60)

# The house's cross-section, on the right of the frame.
HX0, HX1 = 560, 1220
GROUND_Y = 600
MID_Y = 400
TOP_Y = 220


def _house(d, t, sc):
    d.rectangle([0, 0, W, GROUND_Y], fill=SKY_DAY)
    d.rectangle([0, GROUND_Y, W, 720], fill=GROUND)
    d.polygon([(HX0 - 30, TOP_Y), ((HX0 + HX1) // 2, 90), (HX1 + 30, TOP_Y)], fill=ROOF)
    d.rectangle([HX0, TOP_Y, HX1, GROUND_Y], fill=WALL)
    # Floors and the inner wall: a room upstairs left, the stair on the right.
    d.rectangle([HX0, MID_Y, HX1 - 220, MID_Y + 12], fill=FLOOR)
    d.rectangle([HX0 + 300, TOP_Y, HX0 + 312, MID_Y], fill=FLOOR)
    # The front door, opening on its cue.
    po = P(t, sc.when("It opens"), 0.6)
    door = (HX0 + 40, GROUND_Y - 150, HX0 + 130, GROUND_Y)
    d.rectangle(door, fill=(40, 30, 24))
    w = int(90 * (1 - 0.8 * eout(po)))
    d.rectangle((door[0], door[1], door[0] + w, door[3]), fill=(110, 70, 40))
    # The empty room's light.
    pl = P(t, sc.when("lights still work"), 0.4)
    if pl > 0:
        d.ellipse([HX0 + 130, TOP_Y + 30, HX0 + 170, TOP_Y + 70], fill=(255, 230, 140))
    # The stair: eight boards up to the landing; the third is missing.
    for k in range(8):
        x = HX1 - 220 + k * 26
        y = GROUND_Y - 24 - k * 24
        if k == 2:
            continue
        d.rectangle([x, y, x + 40, y + 10], fill=FLOOR)
    # The gap is circled on its cue.
    pg = P(t, sc.when("There is a missing board"), 0.5)
    if pg > 0:
        cx, cy = HX1 - 220 + 2 * 26 + 20, GROUND_Y - 24 - 2 * 24 + 5
        r = int(34 * eout(pg))
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=RED, width=4)


def s_walk(img, t, sc):
    d = ImageDraw.Draw(img)
    _house(d, t, sc)

    # The clipboard, on the left: each check is written as it is made.
    rrect(d, (40, 60, 500, 470), (236, 232, 220), DIM, 12, 3)
    d.rectangle([200, 44, 340, 76], fill=(120, 120, 130))
    d.text((64, 96), "INSPECTION  ·  before move-in", font=F_MONO_S, fill=(40, 40, 50))
    y = 140
    for cue, line, ok in CHECKS:
        t0 = sc.when(cue)
        if t < t0:
            break
        colour = (30, 120, 90) if ok else (180, 40, 40)
        if ok:
            d.line([(66, y + 14), (74, y + 22), (88, y + 4)], fill=colour, width=4)
        else:
            d.line([(66, y + 4), (86, y + 24)], fill=colour, width=4)
            d.line([(86, y + 4), (66, y + 24)], fill=colour, width=4)
        d.text((100, y), line, font=F_LABEL, fill=colour)
        y += 48
    stamp(img, t, sc.when("Defect"), 270, 420, "DEFECT", RED, angle=-8)

    # The whole report, and the true part.
    d = ImageDraw.Draw(img)
    def fine(dd):
        yy = 486
        for ln in wrap(FINE_PRINT, F_TINY, 470):
            dd.text((44, yy), ln, font=F_TINY, fill=TEXT)
            yy += 22
    appear(img, t, sc.when("I do not pick up"), fine, 0.5, 8)
    if P(t, sc.when("The builder fixes it"), 0.5) > 0:
        d = ImageDraw.Draw(img)
        rrect(d, (100, 16, 1180, 74), PANEL, AMBER, 12, 2)
        text_c(d, 640, 22, "writes it down with a test; does not pick up a hammer", F_H, TEXT)


COLD_OPEN = Extra("walk", NARRATION, s_walk, "Before move-in", tail=1.2)
