"""Write blank sidecars for the images in a roll folder."""

import dataclasses
import json
from pathlib import Path

from zinnography.discover import IMAGE_RE
from zinnography.fields import load_into, spec_of
from zinnography.models import PhotoMeta
from zinnography.problems import Level, Problem, report


def _toml_value(value: object) -> str:
    match value:
        case None:
            return '""'
        case bool():
            return "true" if value else "false"
        case int():
            return str(value)
        case _:
            return json.dumps(str(value), ensure_ascii=False)  # a valid TOML basic string


def _sidecar_text(prefill: dict[str, object]) -> str:
    lines: list[str] = []
    for f in dataclasses.fields(PhotoMeta):
        spec = spec_of(f)
        if spec:
            lines.append(f"# {spec.description}")
        default = None if f.default is dataclasses.MISSING else f.default
        value = "" if f.name == "alt" else prefill.get(f.name, default)
        lines.append(f"{f.name} = {_toml_value(value)}")
    return "\n".join(lines) + "\n"


def scaffold(folder: Path, prefill: dict[str, object]) -> int:
    """Write img-NN.toml next to every image in `folder` that has none. Never overwrites."""
    checked = load_into(PhotoMeta, {"alt": "placeholder", **prefill})
    if isinstance(checked, list):
        return report([Problem(Level.ERROR, "flags", m) for m in checked])
    if not folder.is_dir():
        return report([Problem(Level.ERROR, str(folder), "not a folder")])

    text = _sidecar_text(prefill)
    written = 0
    for image in sorted(folder.iterdir()):
        sidecar = image.with_suffix(".toml")
        if IMAGE_RE.fullmatch(image.name) and not sidecar.exists():
            sidecar.write_text(text, encoding="utf-8")
            print(f"wrote {sidecar}")
            written += 1
    print(f"{written} sidecar{'' if written == 1 else 's'} written")
    return 0
