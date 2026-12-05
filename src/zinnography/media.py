"""Resized images: make them with Pillow, cache them, and build their URLs."""

import hashlib
from pathlib import Path, PurePosixPath

from PIL import Image, ImageOps

from zinnography.models import Rendition

WIDTHS = (480, 960, 1600, 2400)
QUALITY = 82
CACHE = Path(".cache/media")
_ROTATED = {5, 6, 7, 8}  # EXIF orientations that swap width and height
_ORIENTATION_TAG = 274


def media_url(path: PurePosixPath, version: str) -> str:
    """The only place an image URL is built. Relative today; a photo host changes only this."""
    return f"{path}?v={version}"


def renditions(roll: int, frame: int, source: Path) -> tuple[Rendition, ...]:
    """Resized copies of `source`, smallest first, from the cache when possible."""
    with source.open("rb") as fh:
        digest = hashlib.file_digest(fh, "sha256").hexdigest()
    with Image.open(source) as img:
        w, h = img.size
        if img.getexif().get(_ORIENTATION_TAG) in _ROTATED:
            w, h = h, w
    widths = [x for x in WIDTHS if x < w] + [min(w, WIDTHS[-1])]
    files = [CACHE / f"{digest[:16]}-{x}-q{QUALITY}.jpg" for x in widths]

    if not all(f.exists() for f in files):
        _resize(source, list(zip(widths, files, strict=True)))

    result: list[Rendition] = []
    for x, f in zip(widths, files, strict=True):
        with Image.open(f) as img:  # reads the header only
            width, height = img.size
        path = PurePosixPath("media", f"{roll:03d}", f"{frame:02d}-{x}.jpg")
        result.append(Rendition(width, height, f, path, media_url(path, digest[:8])))
    return tuple(result)


def _resize(source: Path, targets: list[tuple[int, Path]]) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as original:
        icc = original.info.get("icc_profile")
        img = ImageOps.exif_transpose(original)
        if img.mode != "RGB":
            rgba = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", rgba.size, "black"), rgba).convert("RGB")
        for width, out in targets:
            if out.exists():
                continue
            height = round(img.height * width / img.width)
            small = (
                img if width == img.width else img.resize((width, height), Image.Resampling.LANCZOS)
            )
            tmp = out.with_suffix(".tmp")  # never leave a half-written file that looks like a hit
            extra = {"icc_profile": icc} if icc else {}
            small.save(tmp, "JPEG", quality=QUALITY, optimize=True, progressive=True, **extra)
            tmp.replace(out)
