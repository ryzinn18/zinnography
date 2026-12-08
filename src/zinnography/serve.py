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

from zinnography.build import PHOTOS, build
from zinnography.config import load_config
from zinnography.discover import Found, discover
from zinnography.fields import load_into, spec_of
from zinnography.models import PhotoMeta
from zinnography.scaffold import sidecar_text

EDITOR = Path("templates")  # edit.js and edit.css live here; they are never built into the site
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}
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


def _data() -> dict[str, object]:
    """What the editor needs: the fields, and each photo's values as the form holds them."""
    fields = [
        {"name": f.name, "kind": _KINDS[f.name], "description": s.description if s else ""}
        for f in dataclasses.fields(PhotoMeta)
        for s in [spec_of(f)]
    ]
    photos = {
        photo: {
            k: v if isinstance(v, bool) else "" if v is None else str(v)
            for k, v in dataclasses.asdict(f.meta).items()
        }
        for photo, f in _sidecars().items()
    }
    return {"fields": fields, "photos": photos}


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
    """Remove one photo and its sidecar for good. Returns what failed, or ""."""
    found = _sidecars().get(photo)  # the paths come from disk, never from the request
    if not found:
        return "no such photo"
    config = load_config(Path("site.toml"))
    if not isinstance(config, list) and config.banner == photo:
        return "this is the banner photo; change `banner` in site.toml first"
    failed: list[str] = []
    for path in (found.image, found.image.with_suffix(".toml")):
        try:
            path.unlink()
        except OSError as exc:
            failed.append(f"could not delete {path}: {exc}")
        else:
            print(f"deleted {path}")
    return "; ".join(failed)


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
            case "/edit/delete":
                with self.server.lock:
                    error = _delete(str(body))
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
