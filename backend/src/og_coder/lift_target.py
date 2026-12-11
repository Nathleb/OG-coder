"""Lift target (NET-8): find a minimum length and a group tolerance that reach a lift count."""

from __future__ import annotations

from pydantic import BaseModel

from .cleanup import CleanupParams, fit_to_sheet, merge_lines
from .model import Drawing, line_length

MIN_LENGTHS = [0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0]
GROUP_TOLERANCES = [0.0, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0]


class LiftCandidate(BaseModel):
    min_length: float
    group_tolerance: float
    lifts: int
    lost_length: float  # mm of line removed by the minimum length


class LiftTargetResult(BaseModel):
    target: int
    best: LiftCandidate | None  # None: no candidate reaches the target
    candidates: list[LiftCandidate]  # Pareto front: fewer lifts cost more lost length


def suggest(
    drawing: Drawing, params: CleanupParams, sheet: tuple[float, float], target: int
) -> LiftTargetResult:
    """Estimate lifts for each (min length, group tolerance) pair.

    The estimate runs group and minimum length only; the other steps barely
    change the count. The chosen pair is then meant to be applied and checked
    with the full pipeline.
    """
    if params.fit:
        drawing = fit_to_sheet(drawing, *sheet, params.margin)
    candidates: list[LiftCandidate] = []
    for tol in GROUP_TOLERANCES:
        tol_eff = max(tol, params.merge_tolerance)
        lengths = sorted(
            line_length(ln)
            for layer in drawing.layers
            for ln in merge_lines(layer.lines, tol_eff)
            if len(ln) >= 2
        )
        for min_len in MIN_LENGTHS:
            short = [v for v in lengths if v < min_len]
            candidates.append(
                LiftCandidate(
                    min_length=min_len,
                    group_tolerance=tol,
                    lifts=len(lengths) - len(short),
                    lost_length=round(sum(short), 2),
                )
            )
    reaching = [c for c in candidates if c.lifts <= target]
    best = min(reaching, key=lambda c: (c.lost_length, c.group_tolerance), default=None)
    front: list[LiftCandidate] = []
    for c in sorted(candidates, key=lambda c: (c.lost_length, c.lifts, c.group_tolerance)):
        if not front or c.lifts < front[-1].lifts:
            front.append(c)
    return LiftTargetResult(target=target, best=best, candidates=front)
