"""The Gris tracé couche's own settings (CMP-6): the zone of its grey and the techniques
of the Tracés step that draw it, shared by the composition and the effects."""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .generators import GeneratorChoice, zone_mask

COLOR = r"^#[0-9a-fA-F]{6}$"


class Zone(BaseModel):
    """GEN-4, GEN-12: a part of an image, a band of grey and a colour."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    darker_than: float = Field(100.0, ge=0, le=100, description="GEN-4: A, %")
    lighter_than: float = Field(0.0, ge=0, le=100, description="GEN-4: B, %")
    color: str | None = Field(
        None,
        pattern=COLOR,
        description="GEN-12: the couche keeps the pixels nearer this colour than the other "
        "couches' colours and the paper",
    )
    tolerance: float | None = Field(
        None,
        gt=0,
        le=150,
        description="GEN-12: the pixels within this distance of the colour (CIELAB ΔE) are "
        "kept, whatever the other couches; None: the nearest colour",
    )

    def zone(self, gray: np.ndarray) -> np.ndarray:
        """GEN-4: the cells of the grey in the band; all of them for the whole band."""
        if (self.darker_than, self.lighter_than) == (100.0, 0.0):
            return np.ones(gray.shape, dtype=bool)
        return zone_mask(gray, self.darker_than, self.lighter_than)

    @property
    def whole(self) -> bool:
        """Every pixel: no band, no colour."""
        return (self.darker_than, self.lighter_than) == (100.0, 0.0) and not self.color

    @property
    def nearest(self) -> str | None:
        """The colour it shares out with the other couches of its image (GEN-12)."""
        return self.color.lower() if self.color and self.tolerance is None else None

    def key(self) -> list[object]:
        color = self.color.lower() if self.color else None
        return [self.darker_than, self.lighter_than, color, self.tolerance]


class Trace(Zone):
    """CMP-6: what a Gris tracé couche draws: the part of its grey in a zone, a band of grey
    (GEN-4) or a colour of the image (GEN-12), traced by one or more techniques (GEN-3)."""

    generators: list[GeneratorChoice] = Field(default_factory=lambda: [GeneratorChoice()])


FIELD_STYLE = 6  # the rendering of a Gris tracé couche saved before techniques: levels
CONTOUR_STYLE = 1  # its "Contour net": one curve at mid-grey


def style_technique(style: int, density: float) -> GeneratorChoice:
    """The technique that draws like a style of the Gris tracé effect before CMP-6 (its
    first style a sharp outline at mid-grey, then the styles of the shaders)."""
    from .sketch import STYLES, shader_style

    style = min(max(style, 1), len(STYLES) + 1)
    if style == CONTOUR_STYLE:
        return GeneratorChoice(id="levels", params={"levels": 1, "low": 50, "high": 50})
    technique, settings = shader_style(style - 1, min(max(density, 0.3), 3.0))
    return GeneratorChoice(id=technique, params=settings)
