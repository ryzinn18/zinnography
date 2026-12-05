"""Collect and print errors, warnings and ignored names."""

from dataclasses import dataclass
from enum import StrEnum


class Level(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    IGNORED = "ignored"


@dataclass(frozen=True, slots=True)
class Problem:
    level: Level
    where: str  # a path relative to the repo root
    message: str


def _plural(n: int, word: str) -> str:
    return word if n == 1 else f"{word}s"


def report(problems: list[Problem]) -> int:
    """Print every problem, one per line, plus a summary. Return the exit code."""
    width = max((len(p.where) for p in problems), default=0)
    for p in problems:
        print(f"{p.level:<8} {p.where:<{width}}   {p.message}")
    errors = sum(p.level is Level.ERROR for p in problems)
    warnings = sum(p.level is Level.WARNING for p in problems)
    print(f"{errors} {_plural(errors, 'error')}, {warnings} {_plural(warnings, 'warning')}")
    return 1 if errors else 0
