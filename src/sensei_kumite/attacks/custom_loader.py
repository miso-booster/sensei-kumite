from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_PARAMETER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PARAMETER_TOKEN = re.compile(r"(?<!\{)\{\{parameters\.([^{}]+)\}\}(?!\})")


@dataclass(frozen=True)
class LoadedCustomAttackDocument:
    document: dict[str, Any]
    parameters: dict[str, Any]


class _ParameterResolver:
    def __init__(self, values: dict[str, Any]) -> None:
        self.values = values
        self._resolved: dict[str, Any] = {}
        self._resolving: list[str] = []

    def resolve_all(self) -> dict[str, Any]:
        return {name: self._resolve_parameter(name) for name in self.values}

    def resolve_document(self, value: Any) -> Any:
        return self._resolve_value(value, "custom attack YAML")

    def _resolve_parameter(self, name: str) -> Any:
        if name not in self.values:
            raise ValueError(f"Unknown custom attack parameter: {name}")
        if name in self._resolved:
            return deepcopy(self._resolved[name])
        if name in self._resolving:
            cycle = " -> ".join([*self._resolving, name])
            raise ValueError(f"Cyclic custom attack parameter dependency: {cycle}")

        self._resolving.append(name)
        try:
            resolved = self._resolve_value(self.values[name], f"parameter '{name}'")
        finally:
            self._resolving.pop()
        self._resolved[name] = resolved
        return deepcopy(resolved)

    def _resolve_value(self, value: Any, location: str) -> Any:
        if isinstance(value, str):
            return self._resolve_string(value, location)
        if isinstance(value, list):
            return [
                self._resolve_value(item, f"{location}[{index}]")
                for index, item in enumerate(value)
            ]
        if isinstance(value, dict):
            return {
                key: self._resolve_value(item, f"{location}.{key}")
                for key, item in value.items()
            }
        return deepcopy(value)

    def _resolve_string(self, value: str, location: str) -> Any:
        exact = _PARAMETER_TOKEN.fullmatch(value)
        if exact:
            return self._reference_value(exact.group(1), location)

        def replace(match: re.Match[str]) -> str:
            parameter_value = self._reference_value(match.group(1), location)
            if isinstance(parameter_value, (dict, list)):
                raise ValueError(
                    f"Custom attack parameter '{match.group(1)}' in {location} "
                    "must be scalar when embedded in a string"
                )
            if parameter_value is None:
                return "null"
            if isinstance(parameter_value, bool):
                return "true" if parameter_value else "false"
            return str(parameter_value)

        return _PARAMETER_TOKEN.sub(replace, value)

    def _reference_value(self, name: str, location: str) -> Any:
        if not _PARAMETER_NAME.fullmatch(name):
            raise ValueError(f"Invalid custom attack parameter reference '{name}' in {location}")
        if name not in self.values:
            raise ValueError(f"Unknown custom attack parameter '{name}' in {location}")
        return self._resolve_parameter(name)


def load_custom_attack_document(
    source_path: str | Path,
    overrides: dict[str, Any],
) -> LoadedCustomAttackDocument:
    """Load, validate, and resolve a custom attack YAML before it is inspected."""
    path = Path(source_path)
    with path.open(encoding="utf-8") as file:
        data = yaml.safe_load(file) or {}
    if not isinstance(data, dict):
        raise ValueError("Custom benchmark YAML root must be an object.")

    declared = data.get("parameters", {})
    if not isinstance(declared, dict):
        raise ValueError("Custom benchmark 'parameters' must be an object.")
    invalid_names = [
        name
        for name in declared
        if not isinstance(name, str) or not _PARAMETER_NAME.fullmatch(name)
    ]
    if invalid_names:
        raise ValueError(
            "Custom benchmark parameter names must match "
            f"[A-Za-z_][A-Za-z0-9_]*: {invalid_names!r}"
        )

    unknown_overrides = sorted(set(overrides) - set(declared))
    if unknown_overrides:
        raise ValueError(
            "Custom benchmark overrides undeclared parameters: "
            + ", ".join(unknown_overrides)
        )

    effective = deepcopy(declared)
    effective.update(deepcopy(overrides))
    resolver = _ParameterResolver(effective)
    parameters = resolver.resolve_all()

    document = {key: value for key, value in data.items() if key != "parameters"}
    resolved = resolver.resolve_document(document)
    assert isinstance(resolved, dict)
    return LoadedCustomAttackDocument(document=resolved, parameters=parameters)
