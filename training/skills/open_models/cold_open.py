"""The open models movie's cold open, about four seconds: a researcher feeds banknotes to a fire while a paid AI
says its limit is reached and asks for more. Then Inkling takes over the laptop, with a price tag of $0. The true
part: paid plans stop at a usage limit, and Inkling costs nothing to download or run on a laptop you have. The
amounts on the counter are the joke, not anyone's price. The movie says soon after that Inkling is slow."""
import math

from PIL import Image, ImageDraw

from lib.agent_movie import ROOT
from lib.draw import AMBER, F_BIG, F_BODY, F_H, F_LABEL, RED, TEAL, P, eback, emoji_sprite, paste_c, rrect, text_c

NARRATION = ["Limit reached. More money, please!", "Inkling is free."]
SYMBOL = "assets/murmurent_inkling_icon.png"
INK = (30, 30, 40)
FIRE = (520, 470)


def draw(img, t, sc):
    d = ImageDraw.Draw(img)
    free = sc.when("Inkling is free")
    before = t < free
    d.rectangle([0, 560, 1280, 572], fill=(92, 70, 52))
    rrect(d, (690, 290, 1090, 545), (40, 40, 48), (130, 130, 145), 16, 4)
    d.rectangle([708, 308, 1072, 527], fill=(250, 236, 232) if before else (255, 255, 255))
    d.polygon([(650, 560), (1130, 560), (1090, 545), (690, 545)], fill=(90, 90, 104))

    if before:
        text_c(d, 890, 322, "Claude Code, Antigravity ...", F_LABEL, INK)
        text_c(d, 890, 374, "LIMIT REACHED", F_H, RED)
        text_c(d, 890, 430, "Try again in 5 hours,", F_BODY, INK)
        text_c(d, 890, 464, "or pay more.", F_BODY, INK)
        text_c(d, 640, 28, f"${20 * 2 ** min(int(t / free * 8), 7):,}", F_BIG, RED)
        paste_c(img, emoji_sprite("\N{FACE SCREAMING IN FEAR}", 210), 250, 445)
        for k in range(9):               # banknotes, from the researcher into the fire
            q = (t - 0.22 * k) / 0.6
            if 0 <= q < 1:
                x = 290 + (FIRE[0] - 290) * q
                y = 370 + (FIRE[1] - 370) * q - 190 * 4 * q * (1 - q) * 0.75
                paste_c(img, emoji_sprite("\N{MONEY WITH WINGS}", 80), x, y)
        s = 1 + 0.12 * math.sin(t * 19) + 0.25 * t / free
        paste_c(img, emoji_sprite("\N{FIRE}", 170), FIRE[0], FIRE[1] + 85 - 85 * s, s)
        return

    pic = Image.open(ROOT / SYMBOL).convert("RGBA").resize((290, 290), Image.LANCZOS).crop((0, 45, 290, 245))
    img.paste(pic, (745, int(322 - abs(math.sin((t - free) * 8)) * 10)), pic)
    paste_c(img, emoji_sprite("\N{SMILING FACE WITH SUNGLASSES}", 210), 250, 445)
    d = ImageDraw.Draw(img)
    s = eback(P(t, free, 0.3))
    rrect(d, (890 - int(120 * s), 160, 890 + int(120 * s), 160 + int(100 * s)), (255, 255, 255), TEAL, 22, 5)
    if s > 0.8:
        text_c(d, 890, 178, "$0", F_BIG, INK)
    for k in range(3):                   # the fire is out: a little smoke over the ashes
        r = 14 + 7 * k + 16 * (t - free)
        y = 535 - 46 * k - 45 * (t - free)
        d.ellipse([FIRE[0] - r, y - r, FIRE[0] + r, y + r], fill=(70 - 12 * k, 80 - 12 * k, 104 - 12 * k))
    d.ellipse([FIRE[0] - 60, 548, FIRE[0] + 60, 566], fill=(60, 58, 62), outline=AMBER)
