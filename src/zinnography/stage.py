"""Stage a roll of lab scans: re-encode them into a new photos/roll-NNN/ and write sidecars."""

import re
from pathlib import Path

from PIL import Image

from zinnography.discover import ROLL_RE
from zinnography.fields import load_into
from zinnography.models import PhotoMeta
from zinnography.problems import Level, Problem, report
from zinnography.scaffold import sidecar_text

QUALITY = 92
JPEG_SUFFIXES = {".jpg", ".jpeg"}
JPEG_MODES = {"L", "RGB", "CMYK"}
MAX_ROLL = 999  # roll-NNN
MAX_FRAMES = 99  # img-NN
_UNREADABLE = (OSError, ValueError, SyntaxError, Image.DecompressionBombError)


def _natural(path: Path) -> list[str | int]:
    """Sort key that puts scan2 before scan10."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", path.name.lower())]


def _roll_number(photos: Path, wanted: int | None) -> int | str:
    """The new roll's number, or why there isn't one."""
    used = {int(m.group(1)) for e in photos.iterdir() if (m := ROLL_RE.fullmatch(e.name))}
    number = max(used, default=0) + 1 if wanted is None else wanted
    if not 1 <= number <= MAX_ROLL:
        return f"roll number must be 1 to {MAX_ROLL} (got {number})"
    if number in used:
        return f"{photos / f'roll-{number:03d}'} already exists; pick an unused --roll-num"
    return number


def _encode(source: Path, out: Path) -> None:
    """Write a quality-92 JPEG copy of `source` at `out`. Never overwrites, never edits `source`."""
    with Image.open(source) as original, out.open("xb") as fh:
        try:
            extra = {k: original.info[k] for k in ("icc_profile", "exif") if k in original.info}
            img = original if original.mode in JPEG_MODES else original.convert("RGB")
            img.save(fh, "JPEG", quality=QUALITY, optimize=True, **extra)
        except BaseException:
            out.unlink()  # we created it just above; a half-written photo must not stay
            raise


def _error(where: object, message: str) -> Problem:
    return Problem(Level.ERROR, str(where), message)


def _scans(roll: Path) -> tuple[list[Path], list[Problem]]:
    """The JPEGs directly in `roll`, in natural order, and whatever is wrong with them."""
    if not roll.is_dir():
        return [], [_error(roll, "not a folder")]
    sources = sorted(
        (
            p
            for p in roll.iterdir()
            if p.suffix.lower() in JPEG_SUFFIXES and p.is_file() and not p.name.startswith(".")
        ),
        key=_natural,
    )
    problems: list[Problem] = []
    if not sources:
        problems.append(_error(roll, "no .jpg or .jpeg files here"))
    if len(sources) > MAX_FRAMES:
        message = f"{len(sources)} photos, but a roll holds at most {MAX_FRAMES} (img-NN)"
        problems.append(_error(roll, message))
    for source in sources:
        try:
            with Image.open(source) as img:
                img.verify()
        except _UNREADABLE as exc:
            problems.append(_error(source, f"not a readable image: {exc}"))
    return sources, problems


def stage(roll: Path, photos: Path, roll_num: int | None, prefill: dict[str, object]) -> int:
    """Copy the JPEGs in `roll` into a new roll folder under `photos`, each with a sidecar."""
    # Phase 1: read only. Collect every problem; nothing is written unless there are none.
    checked = load_into(PhotoMeta, {"alt": "placeholder", **prefill})
    problems = [_error("flags", m) for m in checked] if isinstance(checked, list) else []
    number = _roll_number(photos, roll_num) if photos.is_dir() else "not a folder"
    if isinstance(number, str):
        taken = photos.is_dir() and roll_num is not None
        problems.append(_error("--roll-num" if taken else photos, number))
    sources, scan_problems = _scans(roll)
    problems += scan_problems
    if problems or isinstance(number, str):
        return report(problems)

    # Phase 2: write. One bad photo doesn't stop the rest; its number stays unused.
    dest = photos / f"roll-{number:03d}"
    dest.mkdir()  # fails rather than reuse a folder that appeared since phase 1
    text = sidecar_text(prefill)
    for frame, source in enumerate(sources, start=1):
        out = dest / f"img-{frame:02d}.jpg"
        try:
            _encode(source, out)
            with out.with_suffix(".toml").open("x", encoding="utf-8") as fh:
                fh.write(text)
        except _UNREADABLE as exc:
            problems.append(_error(source, f"not staged as {out.name}: {exc}"))
        else:
            print(f"{source.name} -> {out}")
    print(f"{len(sources) - len(problems)} of {len(sources)} photos staged in {dest}")
    return report(problems)
