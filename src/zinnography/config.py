"""site.toml: the few settings the owner changes."""

import dataclasses
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from zinnography.fields import load_into, rules
from zinnography.models import NOT_FILTERABLE, PhotoMeta
from zinnography.problems import Level, Problem


class FeedOrder(StrEnum):
    OLDEST_FIRST = "oldest_first"
    NEWEST_FIRST = "newest_first"


@dataclass(frozen=True, slots=True, kw_only=True)
class Filter:
    field: str
    label: str = dataclasses.field(metadata=rules("Menu label.", min_length=1))


@dataclass(frozen=True, slots=True, kw_only=True)
class Feed:
    order: FeedOrder = FeedOrder.OLDEST_FIRST


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteConfig:
    title: str = dataclasses.field(metadata=rules("Page title.", min_length=1))
    url: str = dataclasses.field(metadata=rules("The live site address.", min_length=1))
    banner: str = dataclasses.field(metadata=rules("Photo ID of the banner.", min_length=1))
    filters: tuple[Filter, ...] = ()
    feed: Feed = dataclasses.field(default_factory=Feed)


def load_config(path: Path) -> SiteConfig | list[Problem]:
    """Read and check site.toml."""

    def err(message: str) -> Problem:
        return Problem(Level.ERROR, str(path), message)

    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        return [err(f"can't read: {e.strerror}")]
    except tomllib.TOMLDecodeError as e:
        return [err(f"not valid TOML: {e}")]

    result = load_into(SiteConfig, data)
    if isinstance(result, list):
        return [err(m) for m in result]

    allowed = {"roll"} | {f.name for f in dataclasses.fields(PhotoMeta)} - NOT_FILTERABLE
    problems: list[Problem] = []
    if not (result.url.startswith("https://") and result.url.endswith("/")):
        problems.append(err('url: must start with "https://" and end with "/"'))
    seen: set[str] = set()
    for i, f in enumerate(result.filters):
        if f.field not in allowed:
            problems.append(err(f"filters[{i}].field: can't filter by {f.field!r}"))
        if f.field in seen:
            problems.append(err(f"filters[{i}].field: {f.field!r} is listed twice"))
        seen.add(f.field)
    return problems or result
