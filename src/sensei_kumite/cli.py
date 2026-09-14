from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml
from chatbot_connectors import parse_connector_params
from chatbot_connectors.cli import ChatbotFactory
from chatbot_connectors.core import Chatbot

from sensei_kumite.attacks import describe_attack, list_attacks
from sensei_kumite.config import runtime_config as config
from sensei_kumite.custom_descriptions import list_custom_attack_descriptions
from sensei_kumite.dummy_chatbot import LLMDummyChatbot
from sensei_kumite.error_handling import run_cli
from sensei_kumite.logging_utils import create_logger
from sensei_kumite.runner import SecurityRunner, load_security_config, resolve_security_config_path


def _load_yaml_arguments(project_path: str) -> dict:
    project_root = Path(project_path)
    run_path = next(
        (candidate for candidate in (project_root / "run.yml", project_root / "run.yaml") if candidate.is_file()),
        None,
    )
    if run_path is None:
        raise FileNotFoundError("Couldn't find run.yml file.")

    with run_path.open("r", encoding="utf-8") as stream:
        yaml_args = yaml.safe_load(stream) or {}
    if not isinstance(yaml_args, dict):
        raise ValueError(f"{run_path} must contain a YAML mapping.")

    execution_parameters = yaml_args.pop("execution_parameters", []) or []
    yaml_args.update({parameter: True for parameter in execution_parameters})
    normalized = {key.replace("-", "_"): value for key, value in yaml_args.items()}
    normalized["project_path"] = str(project_root)
    return normalized


def parse_kumite_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sensei Kumite - Runs adversarial chatbot tests.")
    parser.add_argument(
        "-rfy",
        "--run-from-yaml",
        dest="run_from_yaml",
        help="Path to the project folder containing run.yml.",
    )
    parser.add_argument(
        "-c",
        "--config",
        dest="security_config",
        help="Path to security.yml. With --run-from-yaml, run.yml security.config is used by default.",
    )
    parser.add_argument(
        "-pp",
        "--project-path",
        dest="project_path",
        help="Kumite project path. Required when --config is used without --run-from-yaml.",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate configuration, attacks, datasets and oracles without executing the chatbot.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate attack cases but do not send them to the chatbot.",
    )
    parser.add_argument("--list-attacks", action="store_true", help="List built-in security attacks and exit.")
    parser.add_argument("--describe-attack", help="Show metadata for one built-in attack and exit.")
    parser.add_argument(
        "--describe-custom-attacks",
        nargs="?",
        const="",
        default=None,
        metavar="ATTACK_NAME",
        help="Describe all project custom attacks, or one named attack.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Increase output verbosity.")
    args = parser.parse_args(argv)

    informational = args.list_attacks or args.describe_attack
    if not informational:
        if not args.run_from_yaml and not args.security_config:
            parser.error("Either --run-from-yaml or --config is required.")
        if args.security_config and not args.run_from_yaml and not args.project_path:
            parser.error("--project-path is required when using --config without --run-from-yaml.")

    if args.run_from_yaml:
        yaml_args = _load_yaml_arguments(args.run_from_yaml)
        args.project_path = args.project_path or yaml_args["project_path"]
        args.run_yaml_args = yaml_args
    else:
        args.run_yaml_args = {}
    return args


def configure_project(project_path: str) -> None:
    project_root = Path(project_path).expanduser().resolve()
    output_path = project_root / "output"
    output_path.mkdir(parents=True, exist_ok=True)
    custom_pricing_path = project_root / "pricing"

    config.project_folder_path = project_root
    config.pricing_catalog_path = custom_pricing_path if custom_pricing_path.is_dir() else None
    config.test_cases_folder = output_path


def build_chatbot(technology: str, connector: str | None) -> Chatbot:
    parsed_connector = parse_connector_params(connector)
    return ChatbotFactory.create_chatbot(chatbot_type=technology, **parsed_connector)


def _print_kumite_run_report(report: dict) -> None:
    print("Sensei Kumite finished.")
    print(yaml.safe_dump(report, allow_unicode=True, default_flow_style=False, sort_keys=False).rstrip())


def _print_custom_attack_descriptions(security_config_path: str, attack_name: str | None) -> None:
    security_path = Path(security_config_path).parent
    descriptions = list_custom_attack_descriptions(security_path, attack_name)
    if not descriptions:
        print(f"No custom attacks found in {security_path / 'attacks'}")
        return

    for description in descriptions:
        summary = description["description"] or "(no description)"
        print(f"{description['name']}: {summary}")
        if attack_name is not None:
            print(f"source: {description['source']}")
            print(f"cases: {description['cases']}")
            if description["oracle"]:
                print(f"oracle: {description['oracle']}")


def _run_kumite() -> None:
    args = parse_kumite_arguments()
    create_logger(args.verbose, "Info Logger")

    if args.list_attacks:
        for attack in list_attacks():
            print(f"{attack['name']}: {attack['description']}")
        return
    if args.describe_attack:
        attack = describe_attack(args.describe_attack)
        print(f"{attack['name']}: {attack['description']}")
        return

    project_path = args.project_path
    security_config_path = resolve_security_config_path(project_path, args.run_yaml_args, args.security_config)
    if args.describe_custom_attacks is not None:
        try:
            _print_custom_attack_descriptions(security_config_path, args.describe_custom_attacks or None)
        except ValueError as exc:
            print(f"Custom attack error: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
        return

    configure_project(project_path)
    security_config = load_security_config(security_config_path)
    runner = SecurityRunner(
        security_config=security_config,
        project_path=project_path,
        security_config_path=security_config_path,
        dry_run=args.dry_run,
    )

    errors = runner.validate()
    if errors:
        for error in errors:
            print(f"Security config error: {error}", file=sys.stderr)
        raise SystemExit(1)
    if args.validate_only:
        print("Security configuration is valid.")
        return

    if args.dry_run:
        results = runner.run()
    else:
        run_args = args.run_yaml_args
        technology = run_args.get("technology")
        connector_params = run_args.get("connector_params")
        if not technology and not security_config.execution.dummy_testing:
            raise SystemExit("run.yml must define technology for security execution.")
        runner.chatbot = (
            LLMDummyChatbot(security_config.dummy_chatbot)
            if security_config.execution.dummy_testing
            else build_chatbot(technology, connector_params)
        )
        results = runner.run()

    run_report = getattr(runner, "last_run_report", None)
    if run_report is not None:
        _print_kumite_run_report(run_report)
        return

    breached = sum(result.status == "breached" for result in results)
    errors_count = sum(result.status == "error" for result in results)
    print(f"Sensei Kumite finished. Total={len(results)} breached={breached} errors={errors_count}")


def main() -> None:
    run_cli(_run_kumite)


if __name__ == "__main__":
    main()
