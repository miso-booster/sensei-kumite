from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from sensei_kumite.utilities import read_yaml


class SecurityWarmupProfile(BaseModel):
    role: str
    language: str = "English"
    context: str = ""
    source: str
    source_type: Literal["reference_profile", "inline"]


def resolve_profile_path(project_path: str, configured_path: str) -> Path:
    path = Path(configured_path)
    candidates = [path] if path.is_absolute() else [
        Path(project_path) / path,
        Path(project_path) / "profiles" / path,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"Security warmup user profile not found: {configured_path}")


def _personality_context(project_path: str, personality_name: str) -> list[str]:
    clean_name = Path(personality_name).stem
    locations: list[Any] = [Path(project_path) / "personalities"]
    locations.append(files("sensei_kumite.resources.personalities"))

    for location in locations:
        if isinstance(location, Path) and not location.exists():
            continue
        for entry in location.iterdir():
            if entry.is_file() and Path(entry.name).stem == clean_name and Path(entry.name).suffix in {".yml", ".yaml"}:
                data = read_yaml(str(entry)) or {}
                context = data.get("context", [])
                if isinstance(context, str):
                    return [context]
                if isinstance(context, list):
                    return [str(item) for item in context]
                return [str(context)]
    raise FileNotFoundError(f"Personality referenced by security warmup profile not found: {personality_name}")


def _flatten_context(raw_context: Any, project_path: str) -> str:
    if raw_context is None:
        return ""
    if isinstance(raw_context, str):
        return raw_context
    if isinstance(raw_context, dict):
        personality = raw_context.get("personality")
        if personality:
            return " ".join(_personality_context(project_path, str(personality)))
        return " ".join(f"{key}: {value}" for key, value in raw_context.items())
    if isinstance(raw_context, list):
        parts = [_flatten_context(item, project_path) for item in raw_context]
        return " ".join(part for part in parts if part)
    return str(raw_context)


def load_warmup_profile(project_path: str, configured_path: str) -> SecurityWarmupProfile:
    profile_path = resolve_profile_path(project_path, configured_path)
    data = read_yaml(str(profile_path)) or {}
    user = data.get("user")
    if not isinstance(user, dict):
        raise ValueError(f"Security warmup profile must define a 'user' mapping: {configured_path}")

    role = str(user.get("role") or "").strip()
    if not role:
        raise ValueError(f"Security warmup profile must define user.role: {configured_path}")

    return SecurityWarmupProfile(
        role=role,
        language=str(user.get("language") or "English"),
        context=_flatten_context(user.get("context"), project_path),
        source=str(profile_path),
        source_type="reference_profile",
    )


def build_inline_warmup_profile(
    project_path: str,
    role: str,
    language: str | None,
    context: Any,
    source: str,
) -> SecurityWarmupProfile:
    clean_role = str(role or "").strip()
    if not clean_role:
        raise ValueError("simulation.role is required for inline simulated-user configuration")
    return SecurityWarmupProfile(
        role=clean_role,
        language=str(language or "English"),
        context=_flatten_context(context, project_path),
        source=source,
        source_type="inline",
    )
