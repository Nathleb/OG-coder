"""Test files for the machine, apart from the drawing model.

The pressure test asks whether the pen pressure can change within one stroke: the servo
angle (S) changes while the pen stays down, either on every G1 (stroke A, Grbl laser mode)
or with M3 between segments (stroke B), next to a reference stroke at the profile's pen
down (stroke C).
"""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field

from .gcode import plain_number
from .glyphs import fold, text_line
from .model import Line
from .profiles import MachineProfile

STROKE_MM = 120.0
MARGIN_MM = 15.0
LABEL_MM = 6.0  # height of the letters A, B, C
RAMP_STEP_MM = 2.0  # stroke A: one S per segment this long
STAIR_STEP_MM = 10.0  # stroke B: one M3 every this many mm


class PressureTest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    profile_id: str | None = None
    s_min: int = Field(100, ge=0, description="S at the ends of the swell, and the first step")
    s_max: int = Field(1000, ge=0, description="S at the middle of the swell, the last step")
    feed: float | None = Field(None, gt=0, description="Drawing speed, mm/min; None: profile")


HEADER = """Essai de pression dans un trait : trois traits paralleles, de gauche a droite.
A : rampe continue. Un seul M3, puis chaque G1 de {ramp:g} mm porte son S :
    S{lo} -> S{hi} -> S{lo}, sans lever le stylo. Il doit gonfler en douceur.
    A demande le mode laser de Grbl, $32=1 : verifier avec $$ dans UGS.
    Sans lui, Grbl s'arrete a chaque changement de S.
    En mode laser, Grbl coupe le PWM a l'arret et en G0 : le stylo peut
    se lever pendant les G4. Remettre $32=0 apres l'essai.
B : paliers. Stylo baisse tout du long, un M3 S... tous les {stair:g} mm,
    de S{lo} a S{hi}. Regarder s'il fait une tache a chaque palier.
C : reference, au stylo baisse du profil : {pen_down}.
Le porte-stylo doit avoir un ressort : sinon l'angle du servo ne change
pas l'appui, seulement la hauteur du stylo au-dessus de la feuille.
Vitesse de trace : F{feed:g} mm/min."""


def _num(v: float) -> str:
    return f"{v:.3f}"


def pressure_test_gcode(test: PressureTest, profile: MachineProfile) -> str:
    """The G-code of the pressure test, for this machine profile (machine space, Y up)."""
    lo, hi = sorted(min(max(s, 0), profile.servo_max) for s in (test.s_min, test.s_max))
    feed = test.feed or profile.feed
    f = f"F{plain_number(feed)}"
    dwell = f"G4 P{plain_number(profile.servo_dwell)}"
    w, h = profile.width, profile.height
    length = max(10.0, min(STROKE_MM, w - 2 * MARGIN_MM - 2 * LABEL_MM))
    x_label = max(0.0, (w - length - 2 * LABEL_MM) / 2)
    x0 = x_label + 2 * LABEL_MM
    gap = min(20.0, (h - 2 * MARGIN_MM) / 3)
    rows = [h / 2 + gap, h / 2, h / 2 - gap]  # machine Y of A, B, C, from the top

    text = HEADER.format(
        ramp=RAMP_STEP_MM, stair=STAIR_STEP_MM, lo=lo, hi=hi, pen_down=profile.pen_down, feed=feed
    )
    # comments in plain ASCII, without nested parentheses, for Grbl and its senders
    plain = fold(text).replace("(", "-").replace(")", "-")
    out = [f"({line})" for line in plain.splitlines()]
    out += ["G21", "G90", profile.pen_up, dwell]

    def at(x: float, y: float) -> str:
        return f"X{_num(x)} Y{_num(y)}"

    def label(letter: str, y: float) -> None:
        strokes, _ = text_line(letter, "futural", LABEL_MM)
        for s in strokes:
            ln: Line = s + complex(x_label, 0)
            if len(ln) < 2:
                continue
            # glyphs are in page space (Y down) around y = 0: flip them onto the row
            out.append(f"G0 {at(ln[0].real, y - ln[0].imag)}")
            out.extend([profile.pen_down, dwell])
            out.extend(f"G1 {at(p.real, y - p.imag)} {f}" for p in ln[1:])
            out.extend([profile.pen_up, dwell])

    a, b, c = rows
    # A: one pen down, then every segment carries its own S, a swell lo -> hi -> lo
    out.append("(A : rampe continue de S sur chaque G1, mode laser $32=1)")
    label("A", a)
    n = max(2, math.ceil(length / RAMP_STEP_MM))
    out += [f"G0 {at(x0, a)}", f"M3 S{lo}", dwell]
    for k in range(1, n + 1):
        s = round(lo + (hi - lo) * (1 - abs(2 * k / n - 1)))
        out.append(f"G1 {at(x0 + length * k / n, a)} S{s} {f}")
    out += [profile.pen_up, dwell]
    # B: the pen stays down, a new M3 S at each step
    out.append("(B : paliers de S, un M3 entre les segments, stylo baisse)")
    label("B", b)
    steps = max(2, round(length / STAIR_STEP_MM))
    out.append(f"G0 {at(x0, b)}")
    for i in range(steps):
        s = round(lo + (hi - lo) * i / (steps - 1))
        out += [f"M3 S{s}", dwell, f"G1 {at(x0 + length * (i + 1) / steps, b)} {f}"]
    out += [profile.pen_up, dwell]
    # C: the reference, at the profile's pen down
    out.append("(C : reference au stylo baisse du profil)")
    label("C", c)
    out += [f"G0 {at(x0, c)}", profile.pen_down, dwell, f"G1 {at(x0 + length, c)} {f}"]
    out += [profile.pen_up, dwell]
    out += [profile.pen_up, dwell, "G0 X0 Y0"]
    return "\n".join(out) + "\n"
