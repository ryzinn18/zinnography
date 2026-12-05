"""Build, then serve the site under /zinnography/, the same sub-path as GitHub Pages."""

import contextlib
import functools
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from zinnography.build import build


def serve(port: int) -> int:
    site = Path("_site")
    code = build(site)
    if code:
        return code
    with tempfile.TemporaryDirectory() as tmp:
        # Serving the parent of a `zinnography` link catches any URL that wrongly starts with `/`.
        (Path(tmp) / "zinnography").symlink_to(site.resolve(), target_is_directory=True)
        handler = functools.partial(SimpleHTTPRequestHandler, directory=tmp)
        with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
            print(f"serving http://localhost:{port}/zinnography/  (Ctrl-C to stop)")
            with contextlib.suppress(KeyboardInterrupt):
                server.serve_forever()
    return 0
