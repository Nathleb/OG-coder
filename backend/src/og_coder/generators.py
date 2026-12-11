"""Generators: modules that declare their parameters and return polylines (GEN-1, GEN-2).

A generator works on the preprocessed image (float array, 0 is black) and
returns lines in pixel units, x right and y down, the image covering
[0, width] x [0, height]. The interface builds its settings from `spec`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np
from pydantic import BaseModel
from skan import Skeleton, summarize
from skimage import measure, morphology

from .model import Line

ParamValue = float | int | bool


class ParamSpec(BaseModel):
    name: str
    label: str
    type: Literal["float", "int", "bool"]
    default: ParamValue
    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str = ""
    help: str = ""


class GeneratorSpec(BaseModel):
    id: str
    name: str
    description: str
    params: list[ParamSpec]


@dataclass(frozen=True)
class Generator:
    spec: GeneratorSpec
    run: Callable[[np.ndarray, dict[str, ParamValue]], list[Line]]

    def values(self, given: dict[str, ParamValue]) -> dict[str, ParamValue]:
        """Declared parameters only, defaults filled in, numbers clamped to their bounds."""
        out: dict[str, ParamValue] = {}
        for p in self.spec.params:
            v = given.get(p.name, p.default)
            if p.type == "bool":
                out[p.name] = bool(v)
                continue
            num = float(v)
            if p.min is not None:
                num = max(num, p.min)
            if p.max is not None:
                num = min(num, p.max)
            out[p.name] = round(num) if p.type == "int" else num
        return out


THRESHOLD = ParamSpec(
    name="threshold",
    label="Seuil",
    type="float",
    default=55,
    min=0,
    max=100,
    step=1,
    unit="%",
    help="Les pixels plus sombres que ce gris sont de l'encre. 55 % reprend l'ancienne chaîne.",
)
SPECKS = ParamSpec(
    name="specks",
    label="Taches",
    type="int",
    default=0,
    min=0,
    max=10000,
    step=5,
    unit="px²",
    help="NET-1 : efface les taches isolées et bouche les trous de moins de cette surface, "
    "avant la vectorisation. 0 : désactivé.",
)


def ink_mask(gray: np.ndarray, threshold: float, specks: int) -> np.ndarray:
    """Dark pixels, without specks and holes smaller than `specks` px² (NET-1)."""
    mask = gray < threshold / 100
    if specks > 0:
        mask = morphology.remove_small_objects(mask, max_size=specks - 1)
        mask = morphology.remove_small_holes(mask, max_size=specks - 1)
    return mask


def _contours(gray: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    mask = ink_mask(gray, float(v["threshold"]), int(v["specks"]))
    padded = np.pad(mask, 1).astype(np.float32)  # closes the shapes that touch the border
    lines = []
    for c in measure.find_contours(padded, 0.5):
        if len(c) >= 2:
            # pixel (i, j) covers [j, j + 1] x [i, i + 1]; undo the padding
            lines.append((c[:, 1] - 0.5) + 1j * (c[:, 0] - 0.5))
    return lines


CONTOURS = Generator(
    GeneratorSpec(
        id="contours",
        name="Contours par seuil",
        description="GEN-6 : contours fermés des zones plus sombres que le seuil.",
        params=[THRESHOLD, SPECKS],
    ),
    _contours,
)

SPURS = ParamSpec(
    name="spurs",
    label="Branches min",
    type="float",
    default=10,
    min=0,
    max=200,
    step=1,
    unit="px",
    help="Supprime les petites branches qui partent d'un trait (barbules du squelette) et les "
    "traits isolés plus courts que cette longueur. Principale source de petits tracés. "
    "0 : désactivé.",
)
PRUNE_PASSES = 3  # removing a spur can turn the branch it hung on into a new spur


def _centerline(gray: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    mask = ink_mask(gray, float(v["threshold"]), int(v["specks"]))
    skel = morphology.skeletonize(mask)
    if skel.sum() < 2:
        return []
    min_len = float(v["spurs"])
    sk = Skeleton(skel)
    for _ in range(PRUNE_PASSES if min_len > 0 else 0):
        summary = summarize(sk, separator="_")
        # 0: isolated line, 1: line with a free end (spur)
        short = (summary.branch_type <= 1) & (summary.branch_distance < min_len)
        if not short.any() or short.all():
            break
        sk = sk.prune_paths(summary.index[short])
    lines = []
    for i in range(sk.n_paths):
        rc = sk.path_coordinates(i)
        if len(rc) >= 2:
            # pixel (i, j) covers [j, j + 1] x [i, i + 1]: its centre is (j + 0.5, i + 0.5)
            lines.append((rc[:, 1] + 0.5) + 1j * (rc[:, 0] + 0.5))
    return lines


CENTERLINE = Generator(
    GeneratorSpec(
        id="centerline",
        name="Ligne centrale",
        description="GEN-10 : axe des traits sombres, pour un dessin au trait ou une gravure "
        "scannée. Remplace autotrace -centerline.",
        params=[THRESHOLD, SPECKS, SPURS],
    ),
    _centerline,
)


def warm_up() -> None:
    """skan compiles its graph code on first use (several seconds): do it ahead."""
    _centerline(
        np.pad(np.zeros((8, 8), dtype=np.float32), 4, constant_values=1),
        {
            "threshold": 50,
            "specks": 0,
            "spurs": 1,
        },
    )


GENERATORS: dict[str, Generator] = {g.spec.id: g for g in (CENTERLINE, CONTOURS)}
