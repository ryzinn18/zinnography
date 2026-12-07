"""The Jinja environment and the one context object every template gets."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from zinnography.models import FilterGroup, Photo

STATIC = Path("static")


@dataclass(frozen=True, slots=True)
class PageContext:
    title: str
    url: str
    banner: Photo
    photos: tuple[Photo, ...]
    filter_groups: tuple[FilterGroup, ...]
    filter_fields: tuple[str, ...]


def asset_url(name: str) -> str:
    """`style.css?v=<hash>`, so a changed file is never served stale from cache."""
    digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()
    return f"{name}?v={digest[:8]}"


def render(page: PageContext) -> str:
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=select_autoescape(["html", "j2"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.globals["asset_url"] = asset_url
    return env.get_template("index.html.j2").render(page=page)
