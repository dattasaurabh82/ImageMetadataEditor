"""Makes the JPEG preview: longest side 1600 px, rotated upright."""

import io
import logging
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

import exif

log = logging.getLogger("ime.preview")
pillow_heif.register_heif_opener()

MAX_SIDE = 1600

# EXIF orientation number to the Pillow step that turns the picture upright.
TURNS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def _to_jpeg(image: Image.Image, turn: int = 1) -> bytes:
    """Rotate upright, scale down, and encode as JPEG."""
    image = ImageOps.exif_transpose(image)
    if turn in TURNS:
        image = image.transpose(TURNS[turn])
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    profile = image.info.get("icc_profile")
    if image.mode != "RGB":
        image = image.convert("RGB")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85, icc_profile=profile)
    return out.getvalue()


def make(path: Path, file_type: str) -> bytes | None:
    """JPEG preview of a file, or None when no preview can be made."""
    try:
        if file_type in exif.RAW_TYPES:
            embedded = exif.embedded_jpeg(path)
            if embedded is None:
                return None
            with Image.open(io.BytesIO(embedded)) as image:
                # The embedded preview often has no orientation of its own.
                own = image.getexif().get(0x0112, 1)
                return _to_jpeg(image, exif.orientation(path) if own == 1 else 1)
        with Image.open(path) as image:
            return _to_jpeg(image)
    except Exception as err:  # Pillow raises many kinds of errors on odd files.
        log.warning("preview failed for %s: %s", path, err)
        return None
