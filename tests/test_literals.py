from __future__ import annotations

import datetime
import importlib
import math
from decimal import Decimal
from fractions import Fraction
from pathlib import Path, PurePosixPath
from uuid import UUID

import pytest
from codegen_samples import Access, Color, Size

from pygration.literals import render_value


def evaluate(value):
    source = render_value(value)
    for module in source.modules:
        importlib.import_module(module)
    return eval(source.text, {name: importlib.import_module(name) for name in (m.split(".")[0] for m in source.modules)})


@pytest.mark.parametrize(
    "value",
    [
        None, True, -1, 1.5, "a'b", b"x", math.inf, -math.inf, 2 + 1j,
        [1, [math.inf]], (), (1,), ([1],), {"a": {Color.RED}}, set(), frozenset(), frozenset({1, 2}),
        Color.RED, Access.READ, Access.READ | Access.WRITE, Path("a/b"), PurePosixPath("a"),
        Decimal("1.5"), Fraction(1, 3), UUID(int=1), Size(3), Color, len, math.floor,
        datetime.date(2026, 1, 2), datetime.datetime(2026, 1, 2, tzinfo=datetime.timezone.utc), datetime.timedelta(days=1),
    ],
    ids=repr,
)
def test_source_recreates_the_value(value):
    copy = evaluate(value)

    assert copy == value
    assert type(copy) is type(value)


def test_nan():
    assert math.isnan(evaluate(math.nan))


@pytest.mark.parametrize("value", [object(), lambda: 1, {"a": [object()]}])
def test_values_without_source_are_rejected(value):
    with pytest.raises(ValueError):
        render_value(value)
