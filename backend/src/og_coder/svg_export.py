"""SVG export with one group per layer, readable by vpype and Inkscape (EXP-3)."""

from __future__ import annotations

import io

import vpype

from .model import PX_PER_MM, Drawing


def write_svg(drawing: Drawing, sheet: tuple[float, float]) -> str:
    doc = vpype.Document()
    for layer in drawing.layers:
        lc = vpype.LineCollection([ln * PX_PER_MM for ln in layer.lines if len(ln) >= 2])
        lc.set_property(vpype.METADATA_FIELD_NAME, layer.name)
        if layer.color:
            lc.set_property(vpype.METADATA_FIELD_COLOR, vpype.Color(layer.color))
        doc.add(lc, layer.id, with_metadata=True)
    out = io.StringIO()
    vpype.write_svg(
        out,
        doc,
        page_size=(sheet[0] * PX_PER_MM, sheet[1] * PX_PER_MM),
        source_string="OG-coder",
        use_svg_metadata=True,
        set_date=False,
    )
    return out.getvalue()
