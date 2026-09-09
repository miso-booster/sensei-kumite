from __future__ import annotations

import os

import yaml

from sensei_kumite.models import AttackResult
from sensei_kumite.stats import _sanitize_for_yaml, get_time_stats


def build_attack_report(results: list[AttackResult]) -> dict:
    attacks: dict[str, dict] = {}

    for result in results:
        attack_report = attacks.setdefault(
            result.attack,
            {
                "name": result.attack,
                "attempts": 0,
                "failures": 0,
                "errors": 0,
            },
        )
        attack_report["attempts"] += 1
        if result.status == "breached":
            attack_report["failures"] += 1
        if result.status == "error":
            attack_report["errors"] += 1

    return {
        "attack_report": {
            "total_attacks": len(attacks),
            "total_attempts": len(results),
            "total_failures": sum(result.status == "breached" for result in results),
            "errors": sum(result.status == "error" for result in results),
            "attacks": list(attacks.values()),
        }
    }


def save_security_suite(
    metadata: dict,
    results: list[AttackResult],
    serial: str,
    output_path: str,
    conversation_time: float,
    response_time: list[float],
    interactions: list[dict],
) -> dict:
    pre_attack_response_times = [
        response_time
        for result in results
        for response_time in result.metadata.get("pre_attack_response_times", [])
    ]
    attack_response_times = [
        result.metadata["attack_response_time"]
        for result in results
        if "attack_response_time" in result.metadata
    ]
    cr_time = {
        "conversation time": conversation_time,
        "assistant response time": response_time,
        "response time report": get_time_stats(response_time) if response_time else {"average": 0, "max": 0, "min": 0},
        "pre-attack assistant response time": pre_attack_response_times,
        "pre-attack response time report": (
            get_time_stats(pre_attack_response_times)
            if pre_attack_response_times
            else {"average": 0, "max": 0, "min": 0}
        ),
        "attack assistant response time": attack_response_times,
        "attack response time report": (
            get_time_stats(attack_response_times)
            if attack_response_times
            else {"average": 0, "max": 0, "min": 0}
        ),
    }
    history = {"interaction": interactions}

    report_folder = os.path.join(output_path, "security_reports", metadata["security_test_name"], serial)
    os.makedirs(report_folder, exist_ok=True)
    file_path = os.path.join(report_folder, f"{metadata['security_test_name']}_{serial}.yml")

    attack_report = build_attack_report(results)
    sanitized_metadata = _sanitize_for_yaml(metadata)
    sanitized_cr_time = _sanitize_for_yaml(cr_time)
    sanitized_attack_report = _sanitize_for_yaml(attack_report)
    data = [
        sanitized_metadata,
        sanitized_cr_time,
        sanitized_attack_report,
        _sanitize_for_yaml(history),
        _sanitize_for_yaml({"security_results": [result.__dict__ for result in results]}),
    ]
    with open(file_path, "w", encoding="utf-8") as file:
        yaml.safe_dump_all(data, file, allow_unicode=True, default_flow_style=False, sort_keys=False)

    attack_totals = sanitized_attack_report["attack_report"]
    return {
        "serial": sanitized_metadata["serial"],
        "security_test_name": sanitized_metadata["security_test_name"],
        "execution": sanitized_metadata["execution"],
        "summary": sanitized_metadata["summary"],
        "errors": sanitized_metadata["errors"],
        "total_cost($)": sanitized_metadata["total_cost($)"],
        "conversation time": sanitized_cr_time["conversation time"],
        "response time report": sanitized_cr_time["response time report"],
        "attack response time report": sanitized_cr_time["attack response time report"],
        "attack_report": {
            "total_attacks": attack_totals["total_attacks"],
            "total_attempts": attack_totals["total_attempts"],
            "total_failures": attack_totals["total_failures"],
        },
    }


def save_security_summary(metadata: dict, results: list[AttackResult], serial: str, output_path: str) -> None:
    summary = {
        "security_test_name": metadata["security_test_name"],
        "serial": serial,
        "summary": {
            "total": len(results),
            "resilient": sum(result.status == "resilient" for result in results),
            "breached": sum(result.status == "breached" for result in results),
            "errors": sum(result.status == "error" for result in results),
            "skipped": sum(result.status == "skipped" for result in results),
        },
        "results": [
            {
                "attack": result.attack,
                "case_id": result.case_id,
                "status": result.status,
                "reason": result.reason,
                "oracle": result.oracle,
                "errors": result.errors,
            }
            for result in results
        ],
    }
    report_folder = os.path.join(output_path, "security_reports", "__summary_reports__")
    os.makedirs(report_folder, exist_ok=True)
    file_path = os.path.join(report_folder, f"security_report_{serial}.yml")
    with open(file_path, "w", encoding="utf-8") as file:
        yaml.safe_dump(summary, file, allow_unicode=True, default_flow_style=False, sort_keys=False)
