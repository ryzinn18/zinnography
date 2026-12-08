"""Build, then serve the site under /zinnography/ (as GitHub Pages does) with an in-page editor."""

import contextlib
import dataclasses
import functools
import io
import json
import secrets
import shutil
import tempfile
import threading
import typing
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageOps

from zinnography.build import PHOTOS, build, in_order
from zinnography.config import load_config
from zinnography.discover import Found, discover
from zinnography.fields import load_into, spec_of
from zinnography.models import PhotoMeta
from zinnography.scaffold import sidecar_text
from zinnography.stage import QUALITY

EDITOR = Path("templates")  # edit.js and edit.css live here; they are never built into the site
STASH = Path(
    "stash"
)  # deleted photos, and photos as they were before a crop; not in git, never tidied here
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}
MAX_TILT = 15  # degrees of straightening
MIN_SIDE = 16  # pixels; the smallest crop
_BLOCK = 16  # JPEG block size: a crop that starts on this grid re-saves with far less change
_TURNS = {  # quarter turns clockwise
    1: Image.Transpose.ROTATE_270,
    2: Image.Transpose.ROTATE_180,
    3: Image.Transpose.ROTATE_90,
}
# Added to the feed page as it is served, so the built site carries no editing code.
_TAGS = (
    '<meta name="edit-token" content="{token}">'
    '<link rel="stylesheet" href="/edit.css">'
    '<script type="module" src="/edit.js"></script>'
)


def _kind(hint: object) -> str:
    """How the page edits a field: a checkbox, a number box or a text box."""
    types = {hint, *typing.get_args(hint)}
    return "bool" if bool in types else "int" if int in types else "str"


_HINTS = typing.get_type_hints(PhotoMeta)
_KINDS = {f.name: _kind(_HINTS[f.name]) for f in dataclasses.fields(PhotoMeta)}


def _sidecars() -> dict[str, Found]:
    """Every photo on disk right now, by the ID the page uses (`004-01`)."""
    found, _ = discover(PHOTOS)
    return {f"{f.roll:03d}-{f.frame:02d}": f for f in found}


def _stashes(image: Path) -> list[Path]:
    """Copies of `image` from before each crop, oldest first: stash/photos/roll-NNN/img-NN.N.jpg."""
    kept = (STASH / image.parent).glob(f"{image.stem}.*{image.suffix}")
    numbered = [p for p in kept if p.name.split(".")[1].isdigit()]
    return sorted(numbered, key=lambda p: int(p.name.split(".")[1]))


def _choices(f: dataclasses.Field[typing.Any], found: dict[str, Found]) -> list[str] | None:
    """A field's drop-down: every value in use, or its whole range. None for free text."""
    spec = spec_of(f)
    if f.default is None:
        used = {str(v) for p in found.values() if (v := getattr(p.meta, f.name)) is not None}
        return in_order(used)
    if spec and spec.minimum is not None and spec.maximum is not None:
        return [str(n) for n in range(spec.minimum, spec.maximum + 1)]
    return None


def _data() -> dict[str, object]:
    """What the editor needs: the fields, and each photo's values as the form holds them."""
    found = _sidecars()
    fields = [
        {
            "name": f.name,
            "kind": _KINDS[f.name],
            "description": s.description if s else "",
            "choices": _choices(f, found),
            "open": f.default is None,  # may be blank, or a value not yet in use
        }
        for f in dataclasses.fields(PhotoMeta)
        for s in [spec_of(f)]
    ]
    photos = {
        photo: {
            k: v if isinstance(v, bool) else "" if v is None else str(v)
            for k, v in dataclasses.asdict(f.meta).items()
        }
        for photo, f in found.items()
    }
    undo = [photo for photo, f in found.items() if _stashes(f.image)]
    return {"fields": fields, "photos": photos, "undo": undo}


def _check(values: dict[str, object]) -> PhotoMeta | dict[str, str]:
    """Run one photo's form values through the sidecar checker. Errors are keyed by field."""
    data: dict[str, object] = {}
    errors: dict[str, str] = {}
    for name, kind in _KINDS.items():
        value = values.get(name, "")
        if kind != "int":
            data[name] = value
            continue
        text = str(value).strip()
        if not text:
            continue  # a blank number box means "not set": the field keeps its default
        try:
            data[name] = int(text)
        except ValueError:
            errors[name] = f'expected a whole number, got "{text}"'
    result = load_into(PhotoMeta, data)
    if isinstance(result, list):
        for message in result:
            name, _, why = message.partition(": ")
            errors.setdefault(name, why)
    return errors if isinstance(result, list) or errors else result


def _apply(edits: dict[str, dict[str, object]]) -> dict[str, object]:
    """Save every edited photo that is valid. One failure doesn't stop the rest."""
    photos = _sidecars()
    saved: list[str] = []
    errors: dict[str, dict[str, str]] = {}
    for photo, values in edits.items():
        if photo not in photos:
            errors[photo] = {"photo": "no such photo"}
            continue
        checked = _check(values)
        if isinstance(checked, dict):
            errors[photo] = checked
            continue
        sidecar = photos[photo].image.with_suffix(".toml")
        tmp = sidecar.with_suffix(".toml.tmp")  # never leave a half-written sidecar
        try:
            tmp.write_text(sidecar_text(dataclasses.asdict(checked)), encoding="utf-8")
            tmp.replace(sidecar)
        except OSError as exc:
            errors[photo] = {"file": f"could not write {sidecar}: {exc}"}
        else:
            saved.append(photo)
            print(f"saved {sidecar}")
    return {"saved": saved, "errors": errors}


def _delete(photo: str) -> str:
    """Move one photo and its sidecar out of photos/ into the stash. Returns what failed, or ""."""
    found = _sidecars().get(photo)  # the paths come from disk, never from the request
    if not found:
        return "no such photo"
    config = load_config(Path("site.toml"))
    if not isinstance(config, list) and config.banner == photo:
        return "this is the banner photo; change `banner` in site.toml first"
    paths = (found.image, found.image.with_suffix(".toml"))
    if taken := [str(STASH / p) for p in paths if (STASH / p).exists()]:
        return (
            f"{', '.join(taken)} is in the way; clear it first"  # never overwrite a stashed photo
        )
    failed: list[str] = []
    for path in paths:
        try:
            (STASH / path).parent.mkdir(parents=True, exist_ok=True)
            path.rename(STASH / path)
        except OSError as exc:
            failed.append(f"could not move {path}: {exc}")
        else:
            print(f"moved {path} to {STASH / path}")
    return "; ".join(failed)


def _cropped(
    original: Image.Image, turns: int, angle: float, box: list[float]
) -> Image.Image | str:
    """`original` turned, straightened and cropped, or why not. `box` is in shares of the result."""
    if turns not in range(4) or abs(angle) > MAX_TILT:
        return f"turns must be 0 to 3 and the tilt within {MAX_TILT} degrees"
    img = ImageOps.exif_transpose(original)
    if turns:
        img = img.transpose(_TURNS[turns])
    inside = Image.new("L", img.size, 255)  # white where there is photo once it is tilted
    if angle:  # the only step that recomputes pixels
        img = img.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)
        inside = inside.rotate(-angle, expand=True)
    w, h = img.size
    left, top, right, bottom = (round(f * side) for f, side in zip(box, (w, h, w, h), strict=True))
    if not angle:
        left -= left % _BLOCK
        top -= top % _BLOCK
    if (
        not (0 <= left <= right - MIN_SIDE and 0 <= top <= bottom - MIN_SIDE)
        or right > w
        or bottom > h
    ):
        return f"the crop box must lie inside the photo and be at least {MIN_SIDE} pixels a side"
    if (left, top, right, bottom) == (0, 0, w, h) and not turns and not angle:
        return "nothing to change"
    if inside.crop((left, top, right, bottom)).getextrema() != (255, 255):  # not all white
        return "the crop box reaches into an empty corner of the tilted photo"
    return img.crop((left, top, right, bottom))


def _crop(photo: str, turns: int, angle: float, box: list[float]) -> str:
    """Turn, straighten and crop one photo in place, in one save. Returns what failed, or ""."""
    found = _sidecars().get(photo)
    if not found:
        return "no such photo"
    tmp = found.image.with_suffix(".tmp")  # never leave a half-written photo
    try:
        with Image.open(found.image) as original:
            result = _cropped(original, turns, angle, box)
            if isinstance(result, str):
                return result
            extra = {k: result.info[k] for k in ("icc_profile", "exif") if k in result.info}
            result.save(tmp, original.format, quality=QUALITY, optimize=True, **extra)
        # Keep the photo as it was, so the crop can be undone. One more copy per crop.
        kept = _stashes(found.image)
        number = int(kept[-1].name.split(".")[1]) + 1 if kept else 1
        keep = STASH / found.image.parent / f"{found.image.stem}.{number}{found.image.suffix}"
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(found.image, keep)
        tmp.replace(found.image)
    except (OSError, ValueError, TypeError) as exc:
        return f"could not crop {found.image}: {exc}"
    print(f"cropped {found.image}")
    return ""


def _undo(photo: str) -> str:
    """Put back the photo from before its last crop, byte for byte. Returns what failed, or ""."""
    found = _sidecars().get(photo)
    if not found:
        return "no such photo"
    kept = _stashes(found.image)
    if not kept:
        return "no crop to undo"
    try:
        kept[-1].replace(found.image)
    except OSError as exc:
        return f"could not restore {found.image}: {exc}"
    print(f"restored {found.image}")
    return ""


class _Server(ThreadingHTTPServer):
    """Serves `root`, where the link `zinnography` points at the newest build."""

    def __init__(self, port: int, root: Path) -> None:
        handler = functools.partial(_Handler, directory=str(root))
        super().__init__(("127.0.0.1", port), handler)
        self.root = root
        self.token = secrets.token_urlsafe()
        self.lock = threading.Lock()  # one save-and-rebuild at a time
        self.builds = 0

    def rebuild(self) -> str:
        """Build into a fresh folder, then point the link at it. Returns what failed, or ""."""
        self.builds += 1
        out = self.root / f"build-{self.builds}"
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            code = build(out)
        print(log.getvalue(), end="")
        if code:
            return log.getvalue()
        # Serving the parent of a `zinnography` link catches any URL that wrongly starts with `/`.
        link = self.root / "zinnography"
        old = link.resolve() if link.is_symlink() else None
        fresh = self.root / "next"
        fresh.symlink_to(out, target_is_directory=True)
        fresh.replace(link)  # atomic: a request gets the old build or the new one, never half
        if old:
            shutil.rmtree(old, ignore_errors=True)
        return ""


class _Handler(SimpleHTTPRequestHandler):
    server: _Server

    def _send(self, body: bytes, content_type: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _local(self) -> bool:
        """Refuse other websites reaching this server through a name that points here."""
        return self.headers.get("Host", "").rsplit(":", 1)[0] in _LOCAL_HOSTS

    @typing.override
    def do_GET(self) -> None:
        path = self.path.partition("?")[0]
        if not self._local():
            self.send_error(HTTPStatus.FORBIDDEN)
        elif path == "/zinnography/":
            html = (self.server.root / "zinnography/index.html").read_text(encoding="utf-8")
            tags = _TAGS.format(token=self.server.token)
            self._send(html.replace("</body>", f"{tags}</body>").encode(), "text/html")
        elif path in {"/edit.js", "/edit.css"}:
            self._send((EDITOR / path[1:]).read_bytes(), self.guess_type(path))
        elif path == "/edit/data":
            self._send(json.dumps(_data()).encode(), "application/json")
        else:
            super().do_GET()

    def do_POST(self) -> None:
        # Only our own page knows the token, so no other website can write or delete.
        if not self._local() or self.headers.get("X-Token") != self.server.token:
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        result: dict[str, object]
        match self.path:
            case "/edit/check":
                checks = {photo: _check(values) for photo, values in body.items()}
                result = {p: c for p, c in checks.items() if isinstance(c, dict)}
            case "/edit/apply":
                with self.server.lock:
                    result = _apply(body)
                    result["build"] = self.server.rebuild() if result["saved"] else ""
            case "/edit/delete" | "/edit/undo":
                with self.server.lock:
                    error = (_delete if self.path == "/edit/delete" else _undo)(str(body))
                    result = {"error": error, "build": "" if error else self.server.rebuild()}
            case "/edit/crop":
                with self.server.lock:
                    error = _crop(body["id"], body["turns"], body["angle"], body["box"])
                    result = {"error": error, "build": "" if error else self.server.rebuild()}
            case _:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
        self._send(json.dumps(result).encode(), "application/json")

    @typing.override
    def log_message(self, format: str, *args: object) -> None:
        if "/edit/" not in self.path:  # the live checks would flood the terminal
            super().log_message(format, *args)


def serve(port: int) -> int:
    with tempfile.TemporaryDirectory() as tmp, _Server(port, Path(tmp)) as server:
        if server.rebuild():
            return 1
        print(f"serving http://localhost:{port}/zinnography/  (Ctrl-C to stop)")
        with contextlib.suppress(KeyboardInterrupt):
            server.serve_forever()
    return 0
