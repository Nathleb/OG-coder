"""The zone of an image a couche keeps (GEN-4, GEN-12): a band of its grey, a colour, its
opaque pixels."""

from __future__ import annotations

import numpy as np

from .image import ImageParams
from .picture import Picture
from .traces import Zone


def zone_pixels(
    picture: Picture,
    params: ImageParams,
    gray: np.ndarray,
    zone: Zone,
    colors: list[str],
) -> np.ndarray:
    """The pixels of the zone. `colors` are the colours the couches of the image share out
    (each pixel to the nearest, GEN-12); a colour with a tolerance keeps its pixels alone."""
    mask = zone.zone(gray).copy()
    if zone.color and zone.tolerance is not None:
        mask &= picture.near(params, zone.color, zone.tolerance)
    elif zone.color:
        shared = colors if zone.color.lower() in colors else [*colors, zone.color.lower()]
        labels = picture.color_labels(params, shared)
        mask &= labels == shared.index(zone.color.lower())
    inside = picture.inside(params)
    if inside is not None:
        mask &= inside
    return mask
