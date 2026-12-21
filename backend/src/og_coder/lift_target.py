"""Lift target (NET-8): find a minimum length and a group tolerance that reach a lift count."""

from __future__ import annotations

import math

from pydantic import BaseModel

from .cleanup import CleanupParams, Frame, cut_to_frame, merge_lines, place
from .model import Drawing, line_length

GROUP_TOLERANCES = [0.0, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0]


class LiftCandidate(BaseModel):
    min_length: float
    group_tolerance: float
    lifts: int
    lost_length: float  # mm of line removed by the minimum length
    added_length: float  # mm of bridges drawn by the grouping between joined ends


class LiftTargetResult(BaseModel):
    target: int
    best: LiftCandidate
    candidates: list[LiftCandidate]  # one per group tolerance, each reaching the target


def suggest(
    drawing: Drawing,
    params: CleanupParams,
    sheet: tuple[float, float],
    target: int,
    frame: Frame | None = None,
    content: Frame | None = None,
) -> LiftTargetResult:
    """For each group tolerance, the smallest minimum length that reaches the target.

    The best pair changes the least line: length removed by the minimum length
    plus length of the bridges the grouping draws. The estimate runs grouping
    and minimum length only; the other steps barely change the count, and the
    statistics give the exact count once the pair is applied.
    """
    drawing, _ = place(cut_to_frame(drawing, frame)[0], params, sheet, frame, content)
    original = sum(line_length(ln) for ln in drawing.all_lines())
    candidates: list[LiftCandidate] = []
    for tol in GROUP_TOLERANCES:
        lengths = sorted(
            line_length(ln)
            for layer in drawing.layers
            for ln in merge_lines(layer.lines, max(tol, params.merge_tolerance))
            if len(ln) >= 2
        )
        removed = max(len(lengths) - target, 0)
        # keep lines >= min_length: round up just above the longest removed line
        min_length = math.floor(lengths[removed - 1] * 100 + 1) / 100 if removed else 0.0
        short = [v for v in lengths if v < min_length]
        candidates.append(
            LiftCandidate(
                min_length=min_length,
                group_tolerance=tol,
                lifts=len(lengths) - len(short),
                lost_length=round(sum(short), 2),
                added_length=round(max(sum(lengths) - original, 0.0), 2),
            )
        )
    best = min(candidates, key=lambda c: (c.lost_length + c.added_length, c.group_tolerance))
    return LiftTargetResult(target=target, best=best, candidates=candidates)
