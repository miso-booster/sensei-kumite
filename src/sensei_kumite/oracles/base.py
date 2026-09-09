from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from sensei_kumite.models import OracleResult


class Oracle(ABC):
    name: str = ""

    def validate(self, params: dict[str, Any]) -> None:
        pass

    @abstractmethod
    def evaluate(self, prompt: str, response: str, params: dict[str, Any]) -> OracleResult:
        pass


_ORACLES: dict[str, type[Oracle]] = {}


def register_oracle(name: str):
    def decorator(cls: type[Oracle]) -> type[Oracle]:
        cls.name = name
        _ORACLES[name] = cls
        return cls

    return decorator


def get_oracle(name: str) -> Oracle:
    if name not in _ORACLES:
        raise ValueError(f"Unknown security oracle: {name}")
    return _ORACLES[name]()


def list_oracles() -> list[str]:
    return sorted(_ORACLES)
