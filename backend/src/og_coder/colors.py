"""Colour separation (GEN-12): dominant colours of the image, and the pixels of each.

Colours are compared in CIELAB, where distances follow what the eye sees. The
paper (white) is always one of the colours, so light areas belong to no layer.
"""

from __future__ import annotations

import numpy as np
from scipy.cluster.vq import kmeans2
from skimage import color

PAPER = np.array([100.0, 0.0, 0.0])  # white in CIELAB
SAMPLES = 20000  # pixels the dominant colours are computed on
SEED = 0  # GEN-2: the same image gives the same palette


def to_lab(rgb: np.ndarray) -> np.ndarray:
    """(h, w, 3) uint8 RGB to float CIELAB."""
    return np.asarray(color.rgb2lab(rgb), dtype=np.float32)


def _hex(lab: np.ndarray) -> str:
    rgb = np.clip(color.lab2rgb(lab.reshape(1, 1, 3)).reshape(3) * 255, 0, 255).round()
    return "#" + "".join(f"{int(v):02x}" for v in rgb)


def _lab(hex_color: str) -> np.ndarray:
    rgb = np.array([int(hex_color[i : i + 2], 16) for i in (1, 3, 5)], dtype=np.uint8)
    return np.asarray(color.rgb2lab(rgb.reshape(1, 1, 3)), dtype=np.float64).reshape(3)


def dominant_colors(lab: np.ndarray, count: int) -> list[str]:
    """The `count` dominant colours besides the paper, most frequent first, as #rrggbb."""
    pixels = lab.reshape(-1, 3).astype(np.float64)
    rng = np.random.default_rng(SEED)
    if len(pixels) > SAMPLES:
        pixels = pixels[rng.choice(len(pixels), SAMPLES, replace=False)]
    centres, labels = kmeans2(pixels, count + 1, minit="++", seed=rng)
    paper = int(np.argmin(np.linalg.norm(centres - PAPER, axis=1)))
    shares = np.bincount(labels, minlength=len(centres))
    order = [int(i) for i in np.argsort(-shares, kind="stable") if i != paper and shares[i] > 0]
    return [_hex(centres[i]) for i in order]


def lab_hex(lab: np.ndarray) -> str:
    """A CIELAB colour as #rrggbb."""
    return _hex(np.asarray(lab, dtype=np.float64))


def color_distance(lab: np.ndarray, color: str) -> np.ndarray:
    """The distance of each pixel to a colour, CIELAB ΔE (1976)."""
    return np.asarray(np.sqrt(np.sum((lab - _lab(color)) ** 2, axis=-1)), dtype=np.float32)


def nearest_color(lab: np.ndarray, colors: list[str]) -> np.ndarray:
    """Index in `colors` of the nearest colour of each pixel, -1 where the paper is nearer."""
    refs = np.array([PAPER, *(_lab(c) for c in colors)], dtype=np.float32)
    h, w, _ = lab.shape
    flat = lab.reshape(-1, 3)
    best = np.zeros(len(flat), dtype=np.int16)
    best_d = np.sum((flat - refs[0]) ** 2, axis=1)
    for i, ref in enumerate(refs[1:], start=1):
        d = np.sum((flat - ref) ** 2, axis=1)
        closer = d < best_d
        best[closer], best_d[closer] = i, d[closer]
    return (best - 1).reshape(h, w)
