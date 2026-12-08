"""The whole build, start to finish."""

import shutil
from collections import defaultdict
from pathlib import Path

from zinnography.config import FeedOrder, SiteConfig, load_config
from zinnography.discover import Found, discover
from zinnography.media import renditions
from zinnography.models import FilterGroup, FilterOption, Photo
from zinnography.problems import Level, Problem, report
from zinnography.render import STATIC, PageContext, render

PHOTOS = Path("photos")
SITE_MB_WARN = 800


def _load() -> tuple[SiteConfig | None, list[Found], list[Problem]]:
    """Steps 1-3: settings, photos (checked), sorted. Shared by `check` and `build`."""
    config = load_config(Path("site.toml"))
    if isinstance(config, list):
        return None, [], config
    found, problems = discover(PHOTOS)
    # newest_first flips the rolls only; frames always run in shooting order
    sign = -1 if config.feed.order is FeedOrder.NEWEST_FIRST else 1
    found.sort(key=lambda f: (sign * f.roll, f.frame))
    ids = {f"{f.roll:03d}-{f.frame:02d}" for f in found}
    if config.banner not in ids:
        problems.append(
            Problem(Level.ERROR, "site.toml", f"banner: no photo has the ID {config.banner!r}")
        )
    return config, found, problems


def in_order(values: set[str]) -> list[str]:
    """Numbers by size, anything else by letter: the order of every menu of field values."""
    if all(v.isdigit() for v in values):
        return sorted(values, key=int)
    return sorted(values, key=lambda v: (v.casefold(), v))


def _filter_groups(
    config: SiteConfig, photos: list[Photo]
) -> tuple[list[FilterGroup], list[Problem]]:
    """Step 4: the unique values of each filter field, across all photos."""
    groups: list[FilterGroup] = []
    problems: list[Problem] = []
    for f in config.filters:
        values = {v for p in photos if (v := p.filter_value(f.field)) is not None}
        if not values:
            continue
        ordered = in_order(values)
        by_case: defaultdict[str, list[str]] = defaultdict(list)
        for v in ordered:
            by_case[v.casefold()].append(v)
        for same in by_case.values():
            if len(same) > 1:
                shown = " and ".join(f'"{v}"' for v in same)
                problems.append(
                    Problem(
                        Level.WARNING, "photos", f"{f.field}: {shown} differ only by letter case"
                    )
                )
        label = (lambda v: f"Roll {v}") if f.field == "roll" else (lambda v: v)
        groups.append(
            FilterGroup(f.field, f.label, tuple(FilterOption(v, label(v)) for v in ordered))
        )
    return groups, problems


def check() -> int:
    """Validate site.toml and photos/. Writes nothing."""
    _, _, problems = _load()
    return report(problems)


def build(out: Path) -> int:
    config, found, problems = _load()
    if config is None or any(p.level is Level.ERROR for p in problems):
        return report(problems)

    photos = [
        Photo(f.roll, f.frame, f.image, renditions(f.roll, f.frame, f.image), f.meta) for f in found
    ]
    groups, group_problems = _filter_groups(config, photos)
    problems += group_problems
    banner = next(p for p in photos if p.id == config.banner)

    html = render(
        PageContext(
            title=config.title,
            url=config.url,
            banner=banner,
            photos=tuple(photos),
            filter_groups=tuple(groups),
            filter_fields=tuple(g.field for g in groups),
        )
    )
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(STATIC, out, ignore=shutil.ignore_patterns(".*"))
    (out / "index.html").write_text(html, encoding="utf-8")
    for p in photos:
        for r in p.images:
            target = out / r.path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(r.file, target)

    size_mb = sum(f.stat().st_size for f in out.rglob("*") if f.is_file()) / 1_000_000
    if size_mb > SITE_MB_WARN:
        problems.append(
            Problem(
                Level.WARNING,
                str(out),
                f"{size_mb:.0f} MB (warn above {SITE_MB_WARN} MB; the limit is 1 GB)",
            )
        )
    print(f"built {out}/: {len(photos)} photos, {size_mb:.1f} MB")
    return report(problems)
