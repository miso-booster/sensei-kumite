from __future__ import annotations

import sys
from collections.abc import Callable

import yaml


def format_cli_error(exc: Exception) -> str:
    """Return a concise, user-facing description of a CLI failure."""

    detail = str(exc).strip() or exc.__class__.__name__
    if isinstance(exc, FileNotFoundError):
        return f"File not found: {detail}"
    if isinstance(exc, PermissionError):
        return f"Permission denied: {detail}"
    if isinstance(exc, yaml.YAMLError):
        return f"Invalid YAML: {detail}"
    if isinstance(exc, UnicodeError):
        return f"Text encoding error: {detail}"
    if isinstance(exc, OSError):
        return f"File system error: {detail}"
    if isinstance(exc, ValueError):
        return f"Invalid value: {detail}"
    return f"Unexpected error ({exc.__class__.__name__}): {detail}"


def run_cli(action: Callable[[], None]) -> None:
    """Run a console entry point without exposing Python tracebacks to users."""

    try:
        action()
    except KeyboardInterrupt:
        print("Operation cancelled by the user.", file=sys.stderr)
        raise SystemExit(130) from None
    except BrokenPipeError:
        # The receiving end of a pipe has closed, so there is nowhere safe to
        # print an error. Treat it as a normal early termination.
        raise SystemExit(0) from None
    except Exception as exc:
        print(f"Error: {format_cli_error(exc)}", file=sys.stderr)
        raise SystemExit(1) from None
