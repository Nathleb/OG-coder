"""GEN-12: colour separation on a synthetic image."""

import io

import numpy as np
from PIL import Image

from og_coder.documents import Document, GeneratorChoice, LayerSettings
from og_coder.image import ImageParams, load_image


def red_disk_blue_square() -> Document:
    rgb = np.full((200, 400, 3), 255, dtype=np.uint8)
    yy, xx = np.mgrid[0:200, 0:400]
    rgb[np.hypot(xx - 100, yy - 100) < 60] = (220, 30, 30)
    rgb[50:150, 250:350] = (30, 40, 200)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "PNG")
    return Document("test.png", "image", buf.getvalue(), image=load_image(buf.getvalue()))


def test_one_layer_per_dominant_colour_each_on_its_own_pixels():
    doc = red_disk_blue_square()
    params = ImageParams(resolution=400)
    colors = doc.palette(params, 2)
    reds = [c for c in colors if int(c[1:3], 16) > int(c[5:7], 16)]
    blues = [c for c in colors if int(c[5:7], 16) > int(c[1:3], 16)]
    assert len(reds) == 1 and len(blues) == 1

    hatch = GeneratorChoice(id="hatching", params={"follow": False, "spacing": 4})
    layers = [
        LayerSettings(name="Rouge", color=reds[0], generators=[hatch]),
        LayerSettings(name="Bleu", color=blues[0], generators=[hatch]),
    ]
    drawing = doc.source(params, layers, (400.0, 200.0)).drawing  # 1 mm per px
    red, blue = (np.concatenate(la.lines) for la in drawing.layers)
    assert drawing.layers[0].color == reds[0]
    assert red.real.max() < 165 and blue.real.min() > 245
