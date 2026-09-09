from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def list_custom_attack_descriptions(security_path: str | Path, attack_name: str | None = None) -> list[dict[str, Any]]:
    """Read custom attack description metadata from security/attacks YAML files."""
    attacks_path = Path(security_path) / "attacks"
    if not attacks_path.exists():
        return []

    descriptions = []
    for source_path in sorted([*attacks_path.glob("*.yml"), *attacks_path.glob("*.yaml")]):
        with source_path.open(encoding="utf-8") as file:
            data = yaml.safe_load(file) or {}
        if not isinstance(data, dict):
            raise ValueError(f"Custom attack file must contain a YAML mapping: {source_path}")

        name = str(data.get("name") or source_path.stem)
        cases = data.get("cases") or []
        oracle = data.get("oracle") or {}
        descriptions.append(
            {
                "name": name,
                "description": str(data.get("description") or "").strip(),
                "source": str(source_path),
                "file_name": source_path.stem,
                "cases": len(cases) if isinstance(cases, list) else 0,
                "oracle": oracle.get("type") if isinstance(oracle, dict) else None,
            }
        )

    if attack_name is None:
        return descriptions

    filtered = [
        description
        for description in descriptions
        if description["name"] == attack_name or description["file_name"] == attack_name
    ]
    if not filtered:
        raise ValueError(f"Unknown custom security attack: {attack_name}")
    return filtered
