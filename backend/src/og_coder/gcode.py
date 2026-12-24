"""G-code writer for the machine profile, and the validator shared with the tests (TST-1)."""

from __future__ import annotations

import re

import numpy as np
from pydantic import BaseModel

from .model import Layer
from .profiles import MachineProfile

COORD_EPS = 1e-3


def _num(v: float) -> str:
    return f"{v:.3f}"


def plain_number(v: float) -> str:
    """A feed or a dwell as a plain number, however large or small: Grbl reads no exponent,
    and rounding a tiny positive value to 0 would make it invalid."""
    return np.format_float_positional(v, trim="-")


def write_gcode(layers: list[Layer], profile: MachineProfile) -> str:
    """Layers in page coordinates (mm, Y down) to G-code in machine coordinates (Y up)."""
    h = profile.height
    dwell = f"G4 P{plain_number(profile.servo_dwell)}"
    out = ["G21", "G90", profile.pen_up, dwell]
    for index, layer in enumerate(layers, start=1):
        out.append(f"(LAYER {index})")
        # a layer may set its own servo angle (pen pressure) and drawing speed
        pen_down = profile.pen_down if layer.servo is None else f"M3 S{layer.servo}"
        feed = f"F{plain_number(profile.feed if layer.feed is None else layer.feed)}"
        for line in layer.lines:
            if len(line) < 2:
                continue
            first = line[0]
            out.append(f"G0 X{_num(first.real)} Y{_num(h - first.imag)}")
            out += [pen_down, dwell]
            out += [f"G1 X{_num(p.real)} Y{_num(h - p.imag)} {feed}" for p in line[1:]]
            out += [profile.pen_up, dwell]
    out += [profile.pen_up, dwell, "G0 X0 Y0"]
    return "\n".join(out) + "\n"


class GcodeIssue(BaseModel):
    line: int
    rule: str
    message: str


_COMMENT = re.compile(r"\(.*?\)|;.*$")
_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
_ALLOWED_G = {0, 1, 4, 21, 90}
_ALLOWED_M = {0, 3, 5}
_ALLOWED_LETTERS = set("GMXYFPS")
_EXPONENT = re.compile(r"\d\.?\d*E[-+]?\d")
# a drawing move as the writer makes it, the most of a file: read in one match, it gives the
# words the general reading would find, and goes through the same checks
_DRAW = re.compile(r"G1 X(-?\d+\.\d+) Y(-?\d+\.\d+) F(\d+(?:\.\d+)?)")


def validate_gcode(text: str, profile: MachineProfile) -> list[GcodeIssue]:
    """MAC-1, MAC-2 and the profile checks of TST-1. An empty list means the file is safe."""
    issues: list[GcodeIssue] = []
    pen_down = False
    feed_set = False
    mm = absolute = False
    w, h = profile.width, profile.height

    def add(n: int, rule: str, message: str) -> None:
        issues.append(GcodeIssue(line=n, rule=rule, message=message))

    def move(n: int, g: int, x: float | None, y: float | None) -> None:
        if not (mm and absolute):
            add(n, "TST-1", "déplacement avant G21 et G90")
        if g == 0 and pen_down:
            add(n, "MAC-2", "G0 stylo baissé : M5 manquant avant le déplacement à vide")
        if g == 1 and not pen_down:
            add(n, "MAC-2", "G1 stylo levé : M3 manquant avant le tracé")
        if g == 1 and not feed_set:
            add(n, "TST-1", "G1 sans vitesse F")
        if x is not None and not -COORD_EPS <= x <= w + COORD_EPS:
            add(n, "MAC-1", f"X{x:g} hors de la zone utile (0 à {w:g} mm)")
        if y is not None and not -COORD_EPS <= y <= h + COORD_EPS:
            add(n, "MAC-1", f"Y{y:g} hors de la zone utile (0 à {h:g} mm)")

    for n, raw in enumerate(text.splitlines(), start=1):
        drawn = _DRAW.fullmatch(raw)
        if drawn:
            feed = float(drawn[3])
            if feed <= 0:
                add(n, "TST-1", f"vitesse F{feed:g} nulle ou négative")
            feed_set = True
            move(n, 1, float(drawn[1]), float(drawn[2]))
            continue
        code = _COMMENT.sub("", raw).strip().upper()
        if not code:
            continue
        words = _WORD.findall(code)
        if not words or _WORD.sub("", code).strip():
            add(n, "TST-1", f"ligne illisible : {raw.strip()}")
            continue
        letters = {letter: float(v) for letter, v in words}
        unknown = {letter for letter, _ in words} - _ALLOWED_LETTERS
        if _EXPONENT.search(code):  # 1E2 reads as the word E2: say what it is
            add(n, "TST-1", "nombre écrit avec un exposant, que Grbl ne lit pas")
            unknown -= {"E"}
        if unknown:
            add(n, "TST-1", f"mot hors du profil : {', '.join(sorted(unknown))}")
        if "M" in letters:
            m = int(letters["M"])
            if m not in _ALLOWED_M:
                add(n, "TST-1", f"commande hors du profil : M{m}")
            elif m == 3:
                pen_down = True
            elif m == 5:
                pen_down = False
            elif pen_down:
                add(n, "MAC-2", "pause M0 stylo baissé")
        if "S" in letters and not 0 <= letters["S"] <= profile.servo_max:
            limit = f"0 à {profile.servo_max}"
            add(n, "TST-1", f"S{letters['S']:g} hors de la plage du servo ({limit})")
        if "F" in letters:
            if letters["F"] <= 0:
                add(n, "TST-1", f"vitesse F{letters['F']:g} nulle ou négative")
            feed_set = True
        if "G" not in letters:
            continue
        g = int(letters["G"])
        if g not in _ALLOWED_G:
            add(n, "TST-1", f"commande hors du profil : G{g}")
            continue
        if g == 21:
            mm = True
        elif g == 90:
            absolute = True
        elif g in (0, 1):
            move(n, g, letters.get("X"), letters.get("Y"))
    if pen_down:
        add(len(text.splitlines()), "TST-1", "le fichier se termine stylo baissé")
    return issues
