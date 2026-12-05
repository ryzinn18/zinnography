"""Field rules for dataclasses, and the checker that loads TOML tables into them."""

import dataclasses
import difflib
import types
import typing
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

if typing.TYPE_CHECKING:
    from _typeshed import DataclassInstance

_KEY = "zinnography"


@dataclass(frozen=True, slots=True, kw_only=True)
class FieldSpec:
    """Description and limits for one dataclass field."""

    description: str
    minimum: int | None = None
    maximum: int | None = None
    min_length: int | None = None


def rules(
    description: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
    min_length: int | None = None,
) -> dict[str, FieldSpec]:
    """Build the `metadata` for a dataclass field."""
    return {
        _KEY: FieldSpec(
            description=description, minimum=minimum, maximum=maximum, min_length=min_length
        )
    }


def spec_of(f: dataclasses.Field[object]) -> FieldSpec | None:
    """Read back what `rules()` stored on a field."""
    value = f.metadata.get(_KEY)
    return value if isinstance(value, FieldSpec) else None


class _BadValueError(Exception):
    pass


def _describe(value: object) -> str:
    match value:
        case bool():
            return "true" if value else "false"
        case str():
            return f'text "{value}"'
        case int() | float():
            return f"the number {value}"
        case list():
            return "a list"
        case dict():
            return "a table"
        case _:
            return type(value).__name__


def _convert(name: str, hint: object, value: object, spec: FieldSpec | None) -> object:  # noqa: C901, PLR0911, PLR0912
    """Turn one TOML value into `hint`, or raise _BadValueError with a plain message."""
    args = typing.get_args(hint)
    if isinstance(hint, types.UnionType) and type(None) in args:
        if isinstance(value, str) and not value.strip():
            return None
        (inner,) = (a for a in args if a is not type(None))
        return _convert(name, inner, value, spec)

    if typing.get_origin(hint) is tuple:
        if not isinstance(value, list):
            msg = f"{name}: expected a list, got {_describe(value)}"
            raise _BadValueError(msg)
        return tuple(_convert(f"{name}[{i}]", args[0], v, spec) for i, v in enumerate(value))

    if hint is str:
        if not isinstance(value, str):
            msg = f"{name}: expected text, got {_describe(value)} (add quotes)"
            raise _BadValueError(msg)
        value = value.strip()
        if spec and spec.min_length and len(value) < spec.min_length:
            msg = f"{name}: required, can't be blank"
            raise _BadValueError(msg)
        return value

    if hint is bool:
        if not isinstance(value, bool):
            msg = f"{name}: expected true or false, got {_describe(value)}"
            raise _BadValueError(msg)
        return value

    if hint is int:
        if isinstance(value, bool) or not isinstance(value, int):
            quotes = " (remove the quotes)" if isinstance(value, str) else ""
            msg = f"{name}: expected a whole number, got {_describe(value)}{quotes}"
            raise _BadValueError(msg)
        if spec and spec.minimum is not None and value < spec.minimum:
            msg = f"{name}: must be at least {spec.minimum} (got {value})"
            raise _BadValueError(msg)
        if spec and spec.maximum is not None and value > spec.maximum:
            msg = f"{name}: must be at most {spec.maximum} (got {value})"
            raise _BadValueError(msg)
        return value

    if isinstance(hint, type) and issubclass(hint, StrEnum):
        allowed = [m.value for m in hint]
        if value not in allowed:
            msg = f"{name}: must be one of {', '.join(allowed)} (got {_describe(value)})"
            raise _BadValueError(msg)
        return hint(value)

    if isinstance(hint, type) and dataclasses.is_dataclass(hint):
        if not isinstance(value, dict):
            msg = f"{name}: expected a table, got {_describe(value)}"
            raise _BadValueError(msg)
        result = load_into(hint, value)
        if isinstance(result, list):
            raise _BadValueError("\n".join(f"{name}.{m}" for m in result))
        return result

    msg = f"{name}: unsupported field type {hint!r}"  # a bug in our models, not in the data
    raise TypeError(msg)


def load_into[T: DataclassInstance](cls: type[T], data: Mapping[str, object]) -> T | list[str]:
    """Check a TOML table against dataclass `cls`. Return the instance, or every problem found."""
    hints = typing.get_type_hints(cls)
    fields = {f.name: f for f in dataclasses.fields(cls)}
    errors: list[str] = []

    for key in data:
        if key not in fields:
            close = difflib.get_close_matches(key, fields, n=1)
            hint = f' (did you mean "{close[0]}"?)' if close else ""
            errors.append(f"{key}: unknown field{hint}")

    values: dict[str, object] = {}
    for name, f in fields.items():
        if name not in data:
            has_default = (
                f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING
            )
            if not has_default:
                errors.append(f"{name}: required")
            continue
        try:
            values[name] = _convert(name, hints[name], data[name], spec_of(f))
        except _BadValueError as e:
            errors.extend(str(e).splitlines())

    if errors:
        return errors
    return cls(**values)
