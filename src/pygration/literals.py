"""Write default values as Python source."""

from __future__ import annotations

import builtins
import enum
import importlib
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any


@dataclass(frozen=True, slots=True)
class Source:
    """An expression and the modules it needs."""

    text: str
    modules: frozenset[str] = frozenset()


def render_value(value: Any) -> Source:
    """Return source that creates an equal value, or raise ``ValueError``."""

    cls = type(value)
    if value is None or value is ... or cls in (bool, int, str, bytes):
        return Source(repr(value))
    if cls is float:
        return _render_float(value)
    if cls in (list, tuple, set, frozenset, dict):
        return _render_container(value)
    if isinstance(value, enum.Enum):
        owner = _render_global(cls)
        if value.name in cls.__members__ and value.name.isidentifier():
            return Source(f"{owner.text}.{value.name}", owner.modules)
        raw = render_value(value.value)  # a combination of flags has no name of its own
        return Source(f"{owner.text}({raw.text})", owner.modules | raw.modules)
    if isinstance(value, PurePath) and cls.__module__.split(".")[0] == "pathlib":
        # Path picks the right class for the platform that runs the source.
        name = "Path" if isinstance(value, Path) else cls.__name__
        return Source(f"pathlib.{name}({str(value)!r})", frozenset({"pathlib"}))
    if isinstance(value, type) or callable(value) and hasattr(value, "__qualname__"):
        return _render_global(value)
    return _render_repr(value)


def is_shareable(value: Any) -> bool:
    """Tell whether instances can share one value. Hashable values cannot be changed in place."""

    try:
        hash(value)
    except TypeError:
        return False
    return True


def _render_float(value: float) -> Source:
    if math.isfinite(value):
        return Source(repr(value))
    name = "nan" if math.isnan(value) else "inf"
    return Source(f"{'-' if value < 0 else ''}math.{name}", frozenset({"math"}))


def _render_container(value: Any) -> Source:
    if isinstance(value, dict):
        pairs = [(render_value(key), render_value(item)) for key, item in value.items()]
        text = "{" + ", ".join(f"{key.text}: {item.text}" for key, item in pairs) + "}"
        return Source(text, _modules(source for pair in pairs for source in pair))

    items = [render_value(item) for item in value]
    if isinstance(value, set | frozenset):
        items.sort(key=lambda item: item.text)  # set order changes between runs
    text = ", ".join(item.text for item in items)
    if isinstance(value, list):
        text = f"[{text}]"
    elif isinstance(value, tuple):
        text = f"({text},)" if len(items) == 1 else f"({text})"
    else:
        text = f"{{{text}}}" if items else ""
        if isinstance(value, frozenset) or not items:
            text = f"{type(value).__name__}({text})"
    return Source(text, _modules(items))


def _render_global(value: Any) -> Source:
    """Render a class or function by its name."""

    module, name = value.__module__, value.__qualname__
    found: Any = importlib.import_module(module) if module else None
    for part in name.split("."):
        found = getattr(found, part, None)
    if found is not value:
        raise ValueError(f"{name} cannot be imported from {module}")
    return Source(name) if module == builtins.__name__ else Source(f"{module}.{name}", frozenset({module}))


def _render_repr(value: Any) -> Source:
    """Use the repr of a value, such as ``Decimal('1')``, if it recreates the value."""

    module = type(value).__module__
    for text in (repr(value), f"{module}.{value!r}"):
        try:
            namespace = {module.split(".")[0]: importlib.import_module(module.split(".")[0])}
            importlib.import_module(module)
            copy = eval(text, namespace)  # noqa: S307 - the same source runs when types are built
            if type(copy) is type(value) and copy == value:
                return Source(text, frozenset() if module == builtins.__name__ else frozenset({module}))
        except Exception:
            continue
    raise ValueError(f"{value!r} does not have a repr that recreates it")


def _modules(sources: Iterable[Source]) -> frozenset[str]:
    return frozenset().union(*(source.modules for source in sources))
