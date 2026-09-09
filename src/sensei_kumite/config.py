from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any


@dataclass
class RuntimeConfig:
    """Mutable state shared by one Kumite campaign execution."""

    errors: list[Any] = field(default_factory=list)
    conversation_name: str = ""
    serial: str = ""
    cost_ds_path: str | None = None
    test_name: str = ""
    project_folder_path: Path | str = ""
    pricing_catalog_path: Path | str | None = None
    test_cases_folder: Path | str = ""
    token_count_enabled: bool = True
    limit_cost: float = 10**10
    limit_individual_cost: float = 10**10
    total_cost: float = 0
    total_individual_cost: float = 0
    model: str = "gpt-4o-mini"
    model_provider: str = "openai"


runtime_config = RuntimeConfig()


def get_config() -> RuntimeConfig:
    return runtime_config


def reset_config() -> RuntimeConfig:
    fresh_config = RuntimeConfig()
    for config_field in fields(RuntimeConfig):
        setattr(runtime_config, config_field.name, getattr(fresh_config, config_field.name))
    return runtime_config


__all__ = ["RuntimeConfig", "get_config", "reset_config", "runtime_config"]

