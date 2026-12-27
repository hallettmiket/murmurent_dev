"""The open models movie's cold open, about four seconds: a researcher asks Inkling where the serum is and
waits. The clock runs, a cobweb grows, the researcher is a skeleton, and Inkling cheerfully finds it. The true
part is the wait: the real question in this movie took 358 seconds, about six minutes."""
import math

from PIL import Image, ImageDraw

from lib.agent_movie import ROOT
from lib.draw import AMBER, F_BIG, F_BODY, F_LABEL, PANEL, TEXT, P, eback, eio, emoji_sprite, paste_c, rrect, text_c

NARRATION = ["Inkling, where is the serum?", "Found it!"]
SYMBOL = "assets/murmurent_inkling_icon.png"
INK = (30, 30, 40)


def draw(img, t, sc):
    d = ImageDraw.Draw(img)
    found = sc.when("Found it")
    wait0 = 0.8                      # the time-lapse runs from here to the answer
    p = P(t, wait0, found - wait0)
    d.rectangle([0, 560, 1280, 572], fill=(92, 70, 52))

    # The laptop, with Inkling on its screen: it hops when it has the answer.
    rrect(d, (690, 290, 1090, 545), (40, 40, 48), (130, 130, 145), 16, 4)
    d.rectangle([708, 308, 1072, 527], fill=(255, 255, 255))
    d.polygon([(650, 560), (1130, 560), (1090, 545), (690, 545)], fill=(90, 90, 104))
    hop = abs(math.sin((t - found) * 11)) * 22 if t >= found else 0
    pic = Image.open(ROOT / SYMBOL).convert("RGBA").resize((210, 210), Image.LANCZOS).crop((0, 38, 210, 172))
    img.paste(pic, (785, int(350 - hop)), pic)
    d = ImageDraw.Draw(img)
    if t < found:
        text_c(d, 890, 494, "thinking" + "." * (1 + int(t * 6) % 3), F_LABEL, INK)

    # The researcher, who waits a little too long.
    who = "\N{SKULL}" if p > 0.55 else "\N{SMILING FACE WITH SUNGLASSES}"
    paste_c(img, emoji_sprite(who, 210), 330, 445)
    d = ImageDraw.Draw(img)
    web = P(t, wait0 + 0.55 * (found - wait0), 0.4)
    if web > 0:                      # a cobweb between the skeleton and the desk
        cx, cy, col = 440, 556, (205, 210, 225)
        for k in range(5):
            a = math.pi * (0.5 + 0.125 * k)
            d.line([cx, cy, cx + 105 * web * math.cos(a + math.pi / 2), cy - 105 * web * abs(math.sin(a + math.pi / 2))], fill=col, width=2)
        for r in (35, 65, 95):
            d.arc([cx - r * web, cy - r * web, cx + r * web, cy + r * web], 180, 270, fill=col, width=2)

    if t < wait0 + 0.25:             # the question
        rrect(d, (150, 175, 560, 265), PANEL, AMBER, 20, 3)
        d.polygon([(330, 263), (370, 263), (345, 300)], fill=AMBER)
        text_c(d, 355, 204, "Where is the serum?", F_BODY, TEXT)
    elif t < found + 0.1:            # the wait, on a wall clock
        cx, cy, r = 355, 200, 88
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(240, 240, 236), outline=AMBER, width=6)
        for spin, length, w in ((6, 68, 6), (0.5, 44, 9)):
            a = -math.pi / 2 + 2 * math.pi * spin * eio(p)
            d.line([cx, cy, cx + length * math.cos(a), cy + length * math.sin(a)], fill=INK, width=w)
        text_c(d, 640, 28, "6 minutes later", F_BIG, AMBER)
    if t >= found:                   # the answer
        s = eback(P(t, found, 0.3))
        rrect(d, (890 - int(190 * s), 150, 890 + int(190 * s), 150 + int(100 * s)), (255, 255, 255), AMBER, 22, 4)
        if s > 0.8:
            text_c(d, 890, 168, "Found it!", F_BIG, INK)
