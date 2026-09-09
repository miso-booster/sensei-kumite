from __future__ import annotations

from typing import Any

import pandas as pd


def _sanitize_for_yaml(data: Any) -> Any:
    """Recursively convert model outputs and custom values to YAML-safe values."""

    if isinstance(data, dict):
        return {_sanitize_for_yaml(key): _sanitize_for_yaml(value) for key, value in data.items()}
    if isinstance(data, (list, tuple)):
        return [_sanitize_for_yaml(item) for item in data]
    if isinstance(data, (bool, int, float, str)) or data is None:
        return data

    text_value = getattr(data, "text", None)
    if isinstance(text_value, str):
        return text_value

    content_value = getattr(data, "content", None)
    if isinstance(content_value, str):
        return content_value
    if isinstance(content_value, list):
        return "".join(
            item
            if isinstance(item, str)
            else item.get("text", str(item))
            if isinstance(item, dict)
            else str(item)
            for item in content_value
        )
    return str(data)


def get_time_stats(response_time: Any) -> dict[str, float]:
    times = pd.to_timedelta(response_time, unit="s")
    return {
        "average": round(times.mean().total_seconds(), 6),
        "max": round(times.max().total_seconds(), 6),
        "min": round(times.min().total_seconds(), 6),
    }

