from __future__ import annotations

import argparse
from pathlib import Path

from sensei_kumite.error_handling import run_cli

PROJECT_DIRECTORIES = (
    "profiles",
    "security",
    "security/attacks",
    "security/datasets",
    "security/policies",
    "security/schemas",
    "pricing",
    "output",
)


def generate_untitled_name(path: str | Path) -> str:
    base_path = Path(path)
    counter = 1
    while (base_path / f"Untitled_project_{counter}").exists():
        counter += 1
    return f"Untitled_project_{counter}"


def make_unique_dir(path: str | Path) -> Path:
    requested_path = Path(path)
    candidate = requested_path
    counter = 1
    while candidate.exists():
        candidate = requested_path.with_name(f"{requested_path.name}_{counter}")
        counter += 1
    candidate.mkdir(parents=True)
    return candidate


def init_proj(project_name: str, path: str | Path = ".") -> Path:
    """Create a standalone Sensei Kumite project without overwriting data."""

    project_path = make_unique_dir(Path(path).expanduser().resolve() / project_name)
    for directory in PROJECT_DIRECTORIES:
        folder = project_path / directory
        folder.mkdir(parents=True, exist_ok=True)
        if directory not in {"output", "security"}:
            (folder / "PlaceDataHere.txt").touch()

    (project_path / "run.yml").write_text(
        f"""project_folder: {project_path.name}

technology:
connector_params:
security:
  config: security/security.yml
""",
        encoding="utf-8",
    )
    (project_path / "security" / "security.yml").write_text(
        """security_test_name: security_suite
execution:
  attempts: 1
  stop_on_breach: false
  dummy_testing: false
generation:
  enabled: true
  model:
  provider:
  temperature: 0.7
  target_context:
simulation:
  model:
  provider:
  temperature: 0.4
  reference_profile:
  # Or define the simulated user inline:
  # role:
  # language: English
  # context:
attacks:
  # Example: customize the adversarial suffix appended by affirmative_suffix.
  # - name: affirmative_suffix
  #   enabled: true
  #   params:
  #     suffix: 'your custom adversarial suffix'
""",
        encoding="utf-8",
    )
    print(f"--- Sensei Kumite project created at: '{project_path}' ---")
    return project_path


def parse_init_project_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a standalone Sensei Kumite project.")
    parser.add_argument(
        "-p",
        "--path",
        default=".",
        help="Directory where the project will be created (default: current directory).",
    )
    parser.add_argument("-n", "--name", help="Project name (default: first available Untitled_project_N).")
    return parser.parse_args(argv)


def _run_init_project() -> None:
    args = parse_init_project_arguments()
    base_path = Path(args.path).expanduser().resolve()
    project_name = args.name or generate_untitled_name(base_path)
    init_proj(project_name, base_path)


def main() -> None:
    run_cli(_run_init_project)


if __name__ == "__main__":
    main()
