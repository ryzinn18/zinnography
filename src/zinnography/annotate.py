"""Annotate a roll in the browser: one photo at a time, with its sidecar fields beside it."""

import contextlib
import dataclasses
import json
import mimetypes
import secrets
import threading
import typing
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from zinnography.discover import discover_roll
from zinnography.fields import load_into, spec_of
from zinnography.models import PhotoMeta
from zinnography.problems import Level, Problem, report
from zinnography.scaffold import sidecar_text

PAGE = Path("templates/annotate.html")
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def _kind(hint: object) -> str:
    """How the page edits a field: a checkbox, a number box or a text box."""
    types = {hint, *typing.get_args(hint)}
    return "bool" if bool in types else "int" if int in types else "str"


_HINTS = typing.get_type_hints(PhotoMeta)
_KINDS = {f.name: _kind(_HINTS[f.name]) for f in dataclasses.fields(PhotoMeta)}


def _form_values(meta: PhotoMeta) -> dict[str, object]:
    """A sidecar as the page holds it: booleans as they are, everything else as text."""
    values = dataclasses.asdict(meta)
    return {k: v if isinstance(v, bool) else "" if v is None else str(v) for k, v in values.items()}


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


def _save(sidecar: Path, meta: PhotoMeta) -> None:
    tmp = sidecar.with_suffix(".toml.tmp")  # never leave a half-written sidecar
    tmp.write_text(sidecar_text(dataclasses.asdict(meta)), encoding="utf-8")
    tmp.replace(sidecar)


def _apply(images: dict[str, Path], edits: dict[str, dict[str, object]]) -> dict[str, object]:
    """Save every edited photo that is valid. One failure doesn't stop the rest."""
    saved: list[str] = []
    errors: dict[str, dict[str, str]] = {}
    for name, values in edits.items():
        if name not in images:
            errors[name] = {"photo": "not in this roll"}
            continue
        checked = _check(values)
        if isinstance(checked, dict):
            errors[name] = checked
            continue
        sidecar = images[name].with_suffix(".toml")
        try:
            _save(sidecar, checked)
        except OSError as exc:
            errors[name] = {"file": f"could not write {sidecar}: {exc}"}
        else:
            saved.append(name)
            print(f"saved {sidecar}")
    return {"saved": saved, "errors": errors}


class _Server(ThreadingHTTPServer):
    """The server, plus what every request needs."""

    def __init__(self, port: int, images: dict[str, Path], page: bytes, data: bytes) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.images = images
        self.page = page
        self.data = data
        self.token = secrets.token_urlsafe()


class _Handler(BaseHTTPRequestHandler):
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

    def do_GET(self) -> None:
        image = self.server.images.get(self.path.removeprefix("/img/"))
        if not self._local():
            self.send_error(HTTPStatus.FORBIDDEN)
        elif self.path == "/":
            page = self.server.page.replace(b"__TOKEN__", self.server.token.encode())
            self._send(page, "text/html; charset=utf-8")
        elif self.path == "/data":
            self._send(self.server.data, "application/json")
        elif image:
            kind = mimetypes.guess_type(image.name)[0] or "application/octet-stream"
            self._send(image.read_bytes(), kind)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        # Only our own page knows the token, so no other website can write sidecars.
        if not self._local() or self.headers.get("X-Token") != self.server.token:
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        result: object = {}
        match self.path:
            case "/check":
                checks = {name: _check(values) for name, values in body.items()}
                result = {n: c for n, c in checks.items() if isinstance(c, dict)}
            case "/apply":
                result = _apply(self.server.images, body)
            case "/exit":
                # shutdown() waits for serve_forever, so it can't run on this request's thread.
                threading.Thread(target=self.server.shutdown).start()
            case _:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
        self._send(json.dumps(result).encode(), "application/json")

    @typing.override
    def log_message(self, format: str, *args: object) -> None:
        pass  # the live checks would flood the terminal


def annotate(roll: int, photos: Path, port: int) -> int:
    """Check roll `roll`, then serve its editing page until Exit or Ctrl-C."""
    # Phase 1: every photo needs a valid sidecar. Report every problem before any page opens.
    folder = photos / f"roll-{roll:03d}"
    if not folder.is_dir():
        return report([Problem(Level.ERROR, str(folder), "no such roll")])
    found, problems = discover_roll(folder, roll)
    if not found and not problems:
        problems.append(Problem(Level.ERROR, str(folder), "no photos in this roll"))
    if any(p.level is Level.ERROR for p in problems):
        return report(problems)

    # Phase 2: the page. Everything it needs is loaded above.
    images = {f.image.stem: f.image for f in found}
    fields = [
        {"name": f.name, "kind": _KINDS[f.name], "description": s.description if s else ""}
        for f in dataclasses.fields(PhotoMeta)
        for s in [spec_of(f)]
    ]
    rows = [{"name": f.image.stem, "values": _form_values(f.meta)} for f in found]
    data = json.dumps({"roll": folder.name, "fields": fields, "photos": rows}).encode()
    page = PAGE.read_bytes()

    with _Server(port, images, page, data) as server:
        url = f"http://127.0.0.1:{port}/"
        print(f"annotating {folder} at {url}  (Exit in the page, or Ctrl-C here, to stop)")
        webbrowser.open(url)
        with contextlib.suppress(KeyboardInterrupt):
            server.serve_forever()
    return 0
