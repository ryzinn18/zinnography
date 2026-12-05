"""The data: one sidecar (PhotoMeta), one photo as the build sees it (Photo), filter menu groups."""

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from zinnography.fields import rules


@dataclass(frozen=True, slots=True, kw_only=True)
class PhotoMeta:
    """One sidecar file: photos/roll-NNN/img-NN.toml."""

    alt: str = field(
        metadata=rules("Short description for screen readers. Required.", min_length=1)
    )
    caption: str = field(default="", metadata=rules("Shown only in the preview pop-up."))
    weight: int = field(default=5, metadata=rules("1 = small, 10 = big.", minimum=1, maximum=10))
    favorite: bool = field(default=False, metadata=rules("Favorites are the default view."))
    year: int | None = field(
        default=None, metadata=rules("Year the photo was taken.", minimum=1900, maximum=2100)
    )
    country: str | None = field(default=None, metadata=rules("Country."))
    city: str | None = field(default=None, metadata=rules("City or town."))
    location: str | None = field(
        default=None, metadata=rules("Specific place, e.g. a beach or park.")
    )
    film: str | None = field(
        default=None, metadata=rules("Film stock / roll type, e.g. 'Kodak Portra 400'.")
    )
    iso: int | None = field(default=None, metadata=rules("Film ISO.", minimum=1))


# Fields that describe how a photo is shown, never what's in it, so they can't be filters.
NOT_FILTERABLE = frozenset({"alt", "caption", "weight", "favorite"})


@dataclass(frozen=True, slots=True)
class Rendition:
    """One resized copy of a photo."""

    width: int
    height: int
    file: Path  # the cached JPEG
    path: PurePosixPath  # where it lives in the site, e.g. media/003/08-960.jpg
    url: str


@dataclass(frozen=True, slots=True)
class Photo:
    """A checked sidecar plus what the build works out about its image."""

    roll: int
    frame: int
    source: Path
    images: tuple[Rendition, ...]  # smallest first
    meta: PhotoMeta

    @property
    def id(self) -> str:
        return f"{self.roll:03d}-{self.frame:02d}"

    @property
    def width(self) -> int:
        return self.images[-1].width

    @property
    def height(self) -> int:
        return self.images[-1].height

    @property
    def src(self) -> str:
        return self.images[-1].url

    @property
    def srcset(self) -> str:
        return ", ".join(f"{r.url} {r.width}w" for r in self.images)

    @property
    def place(self) -> str | None:
        parts = [p for p in (self.meta.location, self.meta.city, self.meta.country) if p]
        return ", ".join(parts) or None

    @property
    def meta_line(self) -> str:
        m = self.meta
        parts = [
            f"Roll {self.roll:03d}",
            m.film,
            f"ISO {m.iso}" if m.iso is not None else None,
            self.place,
            str(m.year) if m.year is not None else None,
        ]
        return " · ".join(p for p in parts if p)

    def filter_value(self, name: str) -> str | None:
        """The string this photo is filtered by for `name` ("003" for roll)."""
        if name == "roll":
            return f"{self.roll:03d}"
        value: object = getattr(self.meta, name)
        return None if value is None else str(value)


@dataclass(frozen=True, slots=True)
class FilterOption:
    value: str
    label: str


@dataclass(frozen=True, slots=True)
class FilterGroup:
    field: str
    label: str
    options: tuple[FilterOption, ...]
