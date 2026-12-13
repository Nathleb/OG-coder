"""Statistics per layer and in total (OPT-4), small lines (NET-5), lengths (NET-6)."""

from __future__ import annotations

from pydantic import BaseModel

from .model import Drawing, Line, line_length
from .profiles import MachineProfile

SMALL_LINE_MM = 2.0


class LayerStats(BaseModel):
    id: int
    name: str
    traces: int
    lifts: int
    draw_length: float
    travel_length: float
    duration: float  # seconds
    small: int  # lines shorter than SMALL_LINE_MM (NET-5)
    out_of_sheet: int  # lines with a point outside the sheet (MAC-1, PLA-3)
    segments: int  # G1 moves
    gcode_lines: int  # lines of the exported G-code


class Stats(BaseModel):
    layers: list[LayerStats]
    total: LayerStats
    lengths: list[float]  # every line length in mm, for the histogram (NET-6)


def _outside(line: Line, width: float, height: float, eps: float = 1e-3) -> bool:
    return bool(
        (line.real < -eps).any()
        or (line.real > width + eps).any()
        or (line.imag < -eps).any()
        or (line.imag > height + eps).any()
    )


def compute_stats(drawing: Drawing, profile: MachineProfile) -> Stats:
    width, height = profile.width, profile.height
    pen = complex(0, height)  # machine origin
    dwell = profile.servo_dwell
    layer_stats: list[LayerStats] = []
    lengths: list[float] = []
    for layer in drawing.layers:
        lines = [ln for ln in layer.lines if len(ln) >= 2]
        draw = travel = 0.0
        small = outside = segments = 0
        for ln in lines:
            length = line_length(ln)
            lengths.append(round(length, 3))
            draw += length
            travel += abs(ln[0] - pen)
            pen = ln[-1]
            small += length < SMALL_LINE_MM
            outside += _outside(ln, width, height)
            segments += len(ln) - 1
        feed = profile.feed if layer.feed is None else layer.feed
        duration = draw / feed * 60 + travel / profile.travel_speed * 60 + len(lines) * 2 * dwell
        layer_stats.append(
            LayerStats(
                id=layer.id,
                name=layer.name,
                traces=len(lines),
                lifts=len(lines),
                draw_length=draw,
                travel_length=travel,
                duration=duration,
                small=small,
                out_of_sheet=outside,
                segments=segments,
                # layer comment, then G0, M3, G4, the G1 moves, M5, G4 per line
                gcode_lines=1 + 5 * len(lines) + segments,
            )
        )
    back_home = abs(pen - complex(0, height))
    total = LayerStats(
        id=0,
        name="Total",
        traces=sum(s.traces for s in layer_stats),
        lifts=sum(s.lifts for s in layer_stats),
        draw_length=sum(s.draw_length for s in layer_stats),
        travel_length=sum(s.travel_length for s in layer_stats) + back_home,
        duration=sum(s.duration for s in layer_stats)
        + back_home / profile.travel_speed * 60
        + 2 * dwell,
        small=sum(s.small for s in layer_stats),
        out_of_sheet=sum(s.out_of_sheet for s in layer_stats),
        segments=sum(s.segments for s in layer_stats),
        # G21, G90, M5, G4 at the start; M5, G4, G0 at the end
        gcode_lines=4 + sum(s.gcode_lines for s in layer_stats) + 3,
    )
    return Stats(layers=layer_stats, total=total, lengths=lengths)
