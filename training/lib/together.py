"""
Purpose: The "Working together" scene shared by the blacksmith's and the inspector's
         movies: the blacksmith hands code and what it should do to the inspector; a
         defect comes back with the input that breaks it and a test; the blacksmith
         fixes it and the inspector runs the test again; Sound lets the code be shared
         or run at scale; the science is the adversary's question. Each movie narrates
         it in its own agent's voice, from its own side.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-17
Input:   the narration and the words in it that trigger each step.
Output:  an Extra for AgentSpec.extras.
"""
from __future__ import annotations

from PIL import ImageDraw

from lib.agent_movie import Extra
from lib.draw import (AMBER, DIM, F_LABEL, F_SMALL, F_TINY, MUTED, PANEL, RED, TEAL, TEXT, LAV,
                      P, appear, eout, heading, line_prog, pulse, rrect, stamp, text_c)

BX, IX, CW, CY, CH = 90, 830, 360, 170, 130     # the two cards: x of each, width, top, height


def _card(d, x, colour, name, job):
    rrect(d, (x, CY, x + CW, CY + CH), PANEL, colour, 16, 3)
    text_c(d, x + CW / 2, CY + 26, name, F_LABEL, colour)
    text_c(d, x + CW / 2, CY + 70, job, F_SMALL, TEXT)


def _arrow(d, a, b, p, colour):
    line_prog(d, a, b, eout(p), colour, 4)
    if p >= 1:
        x, y = b
        k = 1 if b[0] > a[0] else -1
        d.polygon([(x, y), (x - 16 * k, y - 9), (x - 16 * k, y + 9)], fill=colour)


def working_together(narration: list[str], *, handoff: str, defect: str, fixed: str, sound: str,
                     adversary: str) -> Extra:
    """`handoff` ... `adversary` are words of the narration; each step appears when it is said."""

    def draw(img, t, sc):
        heading(img, t, "Working together")
        d = ImageDraw.Draw(img)
        appear(img, t, 0.3, lambda dd: _card(dd, BX, AMBER, "The blacksmith", "builds the analysis"), 0.6)
        appear(img, t, 0.7, lambda dd: _card(dd, IX, TEAL, "The inspector", "tests the code"), 0.6)

        t1 = sc.when(handoff)
        a, b = (BX + CW + 10, CY + 40), (IX - 10, CY + 40)
        _arrow(d, a, b, P(t, t1, 0.8), AMBER)
        appear(img, t, t1 + 0.3, lambda dd: text_c(dd, (a[0] + b[0]) / 2, CY + 4,
                                                   "the code, and what it should do", F_SMALL, AMBER), 0.5)
        if P(t, t1, 0.8) >= 1 and t < sc.when(sound):
            pulse(img, a, b, t, colour=AMBER, t0=t1)

        t2 = sc.when(defect)
        a2, b2 = (IX - 10, CY + 100), (BX + CW + 10, CY + 100)
        _arrow(d, a2, b2, P(t, t2, 0.8), RED)
        appear(img, t, t2 + 0.3, lambda dd: text_c(dd, (a2[0] + b2[0]) / 2, CY + 110,
                                                   "a defect, with a test that shows it", F_SMALL, RED), 0.5)

        t3 = sc.when(fixed)
        appear(img, t, t3, lambda dd: text_c(dd, BX + CW / 2, CY + CH + 18, "fixes it", F_SMALL, AMBER), 0.5)
        appear(img, t, t3 + 0.8, lambda dd: text_c(dd, IX + CW / 2, CY + CH + 18, "runs the test again",
                                                   F_SMALL, TEAL), 0.5)

        t4 = sc.when(sound)
        stamp(img, t, t4, IX + CW / 2, CY + CH + 86, "SOUND", TEAL, angle=-6)

        def shared(dd):
            rrect(dd, (IX - 40, 470, IX + CW + 40, 530), PANEL, DIM, 12, 2)
            text_c(dd, IX + CW / 2, 486, "shared, or run at scale by the millwright", F_SMALL, TEXT)
        appear(img, t, t4 + 0.6, shared, 0.6)

        t5 = sc.when(adversary)

        def science(dd):
            rrect(dd, (BX - 40, 470, BX + CW + 40, 530), PANEL, LAV, 12, 2)
            text_c(dd, BX + CW / 2, 486, "is the science right? the adversary", F_SMALL, LAV)
        appear(img, t, t5, science, 0.6)
        appear(img, t, t5 + 0.8, lambda dd: text_c(dd, 640, 560, "two different questions: does the code do "
                                                   "what it says, and is the method sound", F_TINY, MUTED), 0.6)

    return Extra("together", narration, draw, "Working together", tail=1.6)
