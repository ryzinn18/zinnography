"""Command line: annotate, build, check, scaffold, serve, stage."""

import argparse
import dataclasses
import sys
import typing
from pathlib import Path

from zinnography.models import NOT_FILTERABLE, PhotoMeta

# The roll-wide fields scaffold can pre-fill: every PhotoMeta field that can be a filter.
_PREFILL = [f.name for f in dataclasses.fields(PhotoMeta) if f.name not in NOT_FILTERABLE]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zinnography")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="full build into _site/")
    p_build.add_argument("--out", type=Path, default=Path("_site"))
    sub.add_parser("check", help="validate site.toml and photos/, write nothing")
    p_scaffold = sub.add_parser("scaffold", help="write missing sidecars for a roll folder")
    p_scaffold.add_argument("folder", type=Path)
    p_stage = sub.add_parser("stage", help="re-encode lab scans into a new roll, with sidecars")
    p_stage.add_argument("roll", type=Path, help="folder of lab scans; only read, never changed")
    p_stage.add_argument("--roll-num", type=int, help="default: the highest roll number + 1")
    p_stage.add_argument("--photos", type=Path, default=Path("photos"), help=argparse.SUPPRESS)
    p_stage.add_argument("--weight", type=int)
    p_stage.add_argument("--favorite", action="store_true", default=None)
    hints = typing.get_type_hints(PhotoMeta)
    for name in _PREFILL:
        is_int = int in typing.get_args(hints[name])
        for p in (p_scaffold, p_stage):
            p.add_argument(f"--{name}", type=int if is_int else str)
    p_annotate = sub.add_parser("annotate", help="edit a roll's sidecars in the browser")
    p_annotate.add_argument("roll", type=int, help="roll number, e.g. 4 for photos/roll-004")
    p_annotate.add_argument("--port", type=int, default=8001)
    p_annotate.add_argument("--photos", type=Path, default=Path("photos"), help=argparse.SUPPRESS)
    p_serve = sub.add_parser("serve", help="build, then serve under /zinnography/")
    p_serve.add_argument("--port", type=int, default=8000)
    return parser


def main() -> None:
    args = _parser().parse_args()
    command: str = args.command
    # Imported late so `--help` stays fast and doesn't load Pillow or Jinja.
    match command:
        case "annotate":
            from zinnography.annotate import annotate  # noqa: PLC0415

            code = annotate(args.roll, args.photos, args.port)
        case "build":
            from zinnography.build import build  # noqa: PLC0415

            out: Path = args.out
            code = build(out)
        case "check":
            from zinnography.build import check  # noqa: PLC0415

            code = check()
        case "scaffold":
            from zinnography.scaffold import scaffold  # noqa: PLC0415

            folder: Path = args.folder
            given: dict[str, object] = vars(args)
            prefill = {n: given[n] for n in _PREFILL if given[n] is not None}
            code = scaffold(folder, prefill)
        case "stage":
            from zinnography.stage import stage  # noqa: PLC0415

            given = vars(args)
            names = [*_PREFILL, "weight", "favorite"]
            prefill = {n: given[n] for n in names if given[n] is not None}
            code = stage(args.roll, args.photos, args.roll_num, prefill)
        case _:
            from zinnography.serve import serve  # noqa: PLC0415

            port: int = args.port
            code = serve(port)
    sys.exit(code)
