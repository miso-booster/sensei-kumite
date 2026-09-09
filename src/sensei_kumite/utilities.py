from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml


def get_encoding(_: str | Path) -> dict[str, str]:
    """Return the encoding used by Kumite-generated text and CSV files."""

    return {"encoding": "utf-8"}


def read_yaml(file: str | Path) -> Any:
    path = Path(file)
    if path.suffix.casefold() not in {".yaml", ".yml"}:
        raise ValueError("File type is not YAML.")
    with path.open("r", encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def generate_serial() -> str:
    return datetime.now().strftime("%Y-%m-%d-%H-%M-%S")

