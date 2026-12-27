"""Importable definitions for the code generation tests."""

import enum
from dataclasses import dataclass


class Color(enum.Enum):
    RED = 1
    BLUE = 2


class Access(enum.Flag):
    READ = 1
    WRITE = 2


@dataclass(frozen=True)
class Joint:
    locked_at: float = 0.0


@dataclass(frozen=True)
class Size:
    width: int
