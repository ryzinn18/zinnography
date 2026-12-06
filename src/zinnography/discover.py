"""Walk photos/, pair each image with its sidecar, and check both."""

import re
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from zinnography.fields import load_into
from zinnography.models import PhotoMeta
from zinnography.problems import Level, Problem

IMAGE_MB_WARN = 5
LONG_EDGE_PX_WARN = 4000

ROLL_RE = re.compile(r"roll-(\d{3})")
IMAGE_RE = re.compile(r"img-(\d{2})\.(?i:jpe?g|png|webp)")
SIDECAR_RE = re.compile(r"img-(\d{2})\.toml")


@dataclass(frozen=True, slots=True)
class Found:
    roll: int
    frame: int
    image: Path
    meta: PhotoMeta


def discover(root: Path) -> tuple[list[Found], list[Problem]]:
    """Find every photo under `root`. Collects all problems instead of stopping at the first."""
    found: list[Found] = []
    problems: list[Problem] = []
    for entry in sorted(root.iterdir()):
        if entry.name.startswith("."):
            continue
        m = ROLL_RE.fullmatch(entry.name)
        if m and entry.is_dir():
            f, p = _discover_roll(entry, int(m.group(1)))
            found += f
            problems += p
        elif entry.name.startswith("roll-"):
            problems.append(
                Problem(Level.IGNORED, str(entry), "roll folders need exactly 3 digits: roll-NNN")
            )
    return found, problems


def _discover_roll(folder: Path, roll: int) -> tuple[list[Found], list[Problem]]:  # noqa: C901 (one pass over the folder reads clearer than split helpers)
    images: defaultdict[int, list[Path]] = defaultdict(list)
    sidecars: dict[int, Path] = {}
    problems: list[Problem] = []

    for entry in sorted(folder.iterdir()):
        if entry.name.startswith(".") or not entry.is_file():
            continue
        if m := IMAGE_RE.fullmatch(entry.name):
            images[int(m.group(1))].append(entry)
        elif m := SIDECAR_RE.fullmatch(entry.name):
            sidecars[int(m.group(1))] = entry
        elif entry.name.lower().startswith("img-"):
            problems.append(
                Problem(
                    Level.IGNORED, str(entry), "names must be img-NN.jpg/.jpeg/.png/.webp or .toml"
                )
            )

    found: list[Found] = []
    for frame in sorted(images.keys() | sidecars.keys()):
        files = images.get(frame, [])
        sidecar = sidecars.get(frame)
        if len(files) > 1:
            names = ", ".join(f.name for f in files)
            problems.append(Problem(Level.ERROR, str(folder), f"same frame twice: {names}"))
            continue
        if not files:
            assert sidecar is not None  # noqa: S101 (the frame came from one of the two dicts)
            problems.append(Problem(Level.ERROR, str(sidecar), "sidecar with no photo"))
            continue
        image = files[0]
        if sidecar is None:
            want = image.with_suffix(".toml")
            problems.append(
                Problem(
                    Level.ERROR,
                    str(image),
                    f"no sidecar: create {want} (try `uv run zinnography scaffold {folder}`)",
                )
            )
            continue
        meta, p = _read_sidecar(sidecar)
        problems += p + _check_image(image)
        if meta is not None:
            found.append(Found(roll, frame, image, meta))
    return found, problems


def _read_sidecar(path: Path) -> tuple[PhotoMeta | None, list[Problem]]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        return None, [Problem(Level.ERROR, str(path), f"not valid TOML: {e}")]
    result = load_into(PhotoMeta, data)
    if isinstance(result, list):
        return None, [Problem(Level.ERROR, str(path), m) for m in result]
    return result, []


def _check_image(path: Path) -> list[Problem]:
    try:
        with Image.open(path) as img:
            long_edge = max(img.size)
    except OSError as e:
        return [Problem(Level.ERROR, str(path), f"can't open image: {e}")]
    problems: list[Problem] = []
    mb = path.stat().st_size / 1_000_000
    if mb > IMAGE_MB_WARN:
        problems.append(
            Problem(
                Level.WARNING,
                str(path),
                f"{mb:.1f} MB is large for the repo (warn above {IMAGE_MB_WARN} MB)",
            )
        )
    if long_edge > LONG_EDGE_PX_WARN:
        problems.append(
            Problem(
                Level.WARNING,
                str(path),
                f"{long_edge} px long edge (warn above {LONG_EDGE_PX_WARN} px)",
            )
        )
    return problems
