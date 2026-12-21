"""Projects saved when a document was one input (version 1 of project.json): an image, an SVG,
a G-code or a sketch with an attached image. Opened, they become a sheet of couches that draws
the same thing at the same place."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .assets import Asset, AssetStore
from .cleanup import CleanupParams, Frame, Transform, placement, placement_info
from .compose import IMAGE_KEY, SELF, Couche, SheetImage, Step, image_couche
from .documents import drawing_couche
from .image import frame
from .projects import ProjectFile, Settings

NO_PLACEMENT = {"fit": False, "scale": 100.0, "rotation": 0.0, "offset_x": 0.0, "offset_y": 0.0}


def _bind(settings: Settings, asset: Asset | None) -> None:
    """The file of the one image of the document; without it, no couche reads an image."""
    if asset is None:
        settings.images = {}
        for couche in settings.composition or []:
            couche.image = None
        return
    for image in settings.images.values():
        image.asset, image.name = asset.id, asset.name


def _image(settings: Settings, asset: Asset, store: AssetStore, sheet: tuple[float, float]) -> None:
    """The couches of an image were drawn on its own rectangle, which the placement put on the
    sheet. They are now drawn on the whole sheet, the image at its centre: the placement keeps
    its size, and its fit becomes the size it gave."""
    if settings.composition is None:
        settings.composition = [image_couche("image", "Calque 1", 1)]
    if any(c.image == IMAGE_KEY for c in settings.composition):
        settings.images.setdefault(IMAGE_KEY, SheetImage())
    _bind(settings, asset)
    params = settings.images[IMAGE_KEY].params if settings.images else None
    if params is None:  # no couche reads the image any more
        return
    w, h = frame(store.picture(asset.id).image, params).size
    k = min(sheet[0] / w, sheet[1] / h)
    old: Frame = (0.0, 0.0, w * k, h * k)
    tr = placement(old, settings.cleanup, sheet)
    corner = complex(sheet[0] - w * k, sheet[1] - h * k) / 2
    info = placement_info((0.0, 0.0, *sheet), Transform(tr.k, tr.t - corner * tr.k))
    settings.cleanup = settings.cleanup.model_copy(
        update={
            "fit": False,
            "scale": info.scale,
            "offset_x": info.offset_x,
            "offset_y": info.offset_y,
        }
    )


def _drawing(
    settings: Settings, asset: Asset, store: AssetStore, sheet: tuple[float, float]
) -> None:
    """The lines of a file were placed from their own bounds: the couche now has that size,
    rotation and position, and the sheet has none."""
    couche = drawing_couche("drawing", Path(asset.name).stem[:60], asset.id)
    bounds = store.drawing(asset.id).bounds()
    if bounds is not None:
        info = placement_info(bounds, placement(bounds, settings.cleanup, sheet))
        update = {
            "scale": info.scale,
            "rotation": ((settings.cleanup.rotation + 180) % 360) - 180,
            "dx": info.offset_x,
            "dy": info.offset_y,
        }
        couche = Couche.model_validate({**couche.model_dump(), **update})
    settings.composition = [couche]
    settings.images = {}
    cleanup = {**settings.cleanup.model_dump(), **NO_PLACEMENT}
    settings.cleanup = CleanupParams.model_validate(cleanup)


def upgrade(
    project: ProjectFile,
    read: Callable[[str], bytes],
    store: AssetStore,
    sheet: tuple[float, float],
) -> Settings:
    """The settings of a version 1 project, its files in the store. `read` gives the content
    of a file of the project folder."""
    settings = project.settings.model_copy(deep=True)
    if not project.is_sketch:
        asset = store.add(project.input, read(project.stored), sheet[1])
        (_image if asset.kind == "image" else _drawing)(settings, asset, store, sheet)
        return settings
    attached = None
    if project.sketch_image:
        try:
            attached = store.add(project.sketch_image, read(project.sketch_image), sheet[1])
        except (OSError, ValueError):  # gone or damaged: the sketch opens without
            attached = None
    if attached is not None and settings.composition is None:
        settings.composition = [Couche(uid="self", effect=Step(id=SELF), image=IMAGE_KEY)]
    _bind(settings, attached)
    return settings
