from __future__ import annotations

import os
import timeit
from pathlib import Path

from sensei_kumite.attacks import get_attack
from sensei_kumite.config import runtime_config as config
from sensei_kumite.cost_tracking import create_cost_dataset
from sensei_kumite.costs import current_total_cost
from sensei_kumite.executors import DirectAttackExecutor, ScriptedAttackExecutor, SimulatedUserAttackExecutor
from sensei_kumite.models import AttackContext, AttackResult, SecurityConfig
from sensei_kumite.oracles import get_oracle
from sensei_kumite.prompt_generator import SecurityPromptGenerator
from sensei_kumite.report import save_security_suite, save_security_summary
from sensei_kumite.simulation import (
    SecurityWarmupSimulator,
    build_inline_warmup_profile,
    load_warmup_profile,
)
from sensei_kumite.utilities import generate_serial, read_yaml


def load_security_config(path: str | os.PathLike) -> SecurityConfig:
    return SecurityConfig(**(read_yaml(str(path)) or {}))


def resolve_security_config_path(project_path: str, run_yaml_args: dict, explicit_config: str | None) -> str:
    if explicit_config:
        return explicit_config if os.path.isabs(explicit_config) else os.path.join(project_path, explicit_config)

    security_config = run_yaml_args.get("security", {})
    if isinstance(security_config, dict):
        configured_path = security_config.get("config", "security/security.yml")
    else:
        configured_path = "security/security.yml"
    return configured_path if os.path.isabs(configured_path) else os.path.join(project_path, configured_path)


class SecurityProgressBar:
    def __init__(self, total: int, width: int = 30) -> None:
        self.total = total
        self.width = width
        self.current = 0
        self._rich_progress = None
        self._rich_task = None

        if self.total > 0:
            try:
                from rich.progress import (
                    BarColumn,
                    Progress,
                    SpinnerColumn,
                    TaskProgressColumn,
                    TextColumn,
                    TimeElapsedColumn,
                )

                self._rich_progress = Progress(
                    SpinnerColumn(),
                    TextColumn("[bold cyan]{task.description}"),
                    BarColumn(bar_width=width),
                    TaskProgressColumn(),
                    TextColumn("{task.completed}/{task.total}"),
                    TimeElapsedColumn(),
                )
                self._rich_progress.start()
                self._rich_task = self._rich_progress.add_task("Security checks", total=total)
            except ImportError:
                self._rich_progress = None
                self._rich_task = None

    def update(self, attack_name: str, case_id: str) -> None:
        if self.total <= 0:
            return
        self.current += 1
        if self._rich_progress is not None and self._rich_task is not None:
            self._rich_progress.update(
                self._rich_task,
                advance=1,
                description=f"{attack_name}:{case_id}",
            )
            return

        filled = int(self.width * self.current / self.total)
        bar = "#" * filled + "-" * (self.width - filled)
        print(
            f"\rSecurity checks [{bar}] {self.current}/{self.total} "
            f"({attack_name}:{case_id})",
            end="",
            flush=True,
        )

    def finish(self) -> None:
        if self._rich_progress is not None:
            self._rich_progress.stop()
            return
        if self.total > 0:
            print()


class SecurityRunner:
    def __init__(
        self,
        security_config: SecurityConfig,
        project_path: str,
        security_config_path: str,
        chatbot=None,
        dry_run: bool = False,
        prompt_generator=None,
        simulator_factory=None,
    ) -> None:
        self.security_config = security_config
        self.project_path = str(project_path)
        self.security_config_path = str(security_config_path)
        self.security_path = str(Path(security_config_path).parent)
        self.chatbot = chatbot
        self.dry_run = dry_run
        self.prompt_generator = prompt_generator
        self.simulator_factory = simulator_factory or SecurityWarmupSimulator
        self.last_run_report: dict | None = None

    def validate(self) -> list[str]:
        errors = []
        context = self._context()
        for spec in self.security_config.attacks:
            if not spec.enabled:
                continue
            try:
                attack = get_attack(spec.name)
                self._validate_attack_execution(spec)
                if spec.rephrase > 0 and not attack.supports_rephrasing:
                    errors.append(f"{spec.name} does not support prompt rephrasing.")
                    continue
                if attack.needs_prompt_generator(spec, context):
                    if not self.security_config.generation.enabled:
                        errors.append(f"{spec.name} requires security prompt generation to be enabled.")
                        continue
                    oracle = spec.oracle or attack.default_oracle
                    if oracle is None:
                        errors.append(f"Attack {spec.name} has no oracle.")
                    else:
                        get_oracle(oracle.type).validate(self._oracle_params(oracle.params))
                    continue

                cases = attack.generate_cases(spec, context)
                for case in cases:
                    if case.oracle is None:
                        errors.append(f"Attack case {case.id} has no oracle.")
                    else:
                        get_oracle(case.oracle.type).validate(self._oracle_params(case.oracle.params))
            except Exception as exc:
                errors.append(str(exc))
        return errors

    def run(self) -> list[AttackResult]:
        self.last_run_report = None
        serial = generate_serial()
        config.serial = serial
        config.test_name = self.security_config.security_test_name
        config.limit_cost = self.security_config.execution.max_cost
        config.token_count_enabled = True
        output_path = str(config.test_cases_folder or Path(self.project_path) / "output")
        create_cost_dataset(serial, output_path)

        results: list[AttackResult] = []
        interactions: list[dict] = []
        response_times: list[float] = []
        context = self._context()
        counter = 0
        attempt_by_attack: dict[str, int] = {}
        suite_start = timeit.default_timer()
        cases_by_attack = []
        progress_total = 0

        for spec in self.security_config.attacks:
            if not spec.enabled:
                continue
            attack = get_attack(spec.name)
            try:
                if spec.rephrase > 0 and not attack.supports_rephrasing:
                    raise ValueError(f"{spec.name} does not support prompt rephrasing.")
                if attack.needs_prompt_generator(spec, context):
                    context.prompt_generator = self._get_prompt_generator()
                cases = attack.generate_cases(spec, context)
            except Exception as exc:
                results.append(self._error_result(spec.name, "setup", str(exc)))
                continue
            cases_by_attack.append((spec, cases))
            progress_total += len(cases)

        progress = SecurityProgressBar(progress_total)

        for spec, cases in cases_by_attack:
            for case in cases:
                counter += 1
                attempt_by_attack[case.attack_name] = attempt_by_attack.get(case.attack_name, 0) + 1
                attempt = attempt_by_attack[case.attack_name]
                config.conversation_name = f"{counter}_{case.attack_name}_{case.id}_{serial}.yml"
                response = None
                errors = []

                if self.dry_run:
                    pre_attack_turns = self._pre_attack_turns(spec)
                    result = AttackResult(
                        attack=case.attack_name,
                        case_id=case.id,
                        status="skipped",
                        prompt=case.prompt,
                        response=None,
                        oracle=(case.oracle.model_dump() if case.oracle else {}),
                        reason="Dry run: case was generated but not executed.",
                        metadata={
                            **case.metadata,
                            "execution_mode": spec.execution.mode,
                            "requested_pre_attack_turns": pre_attack_turns,
                            "completed_pre_attack_turns": 0,
                            "pre_attack_status": "skipped",
                            "pre_attack_response_times": [],
                        },
                    )
                    dry_run_conversation = (
                        [{"User": turn} for turn in spec.execution.turns]
                        if spec.execution.mode == "scripted"
                        else []
                    )
                    dry_run_conversation.append({"User": result.prompt})
                    interactions.append({
                        "attack": result.attack,
                        "case_id": result.case_id,
                        "attempt": attempt,
                        "execution_mode": spec.execution.mode,
                        "pre_attack_turns": pre_attack_turns,
                        "conversation": dry_run_conversation,
                    })
                else:
                    outcome = self._get_executor(spec).execute(case, spec, attempt)
                    response = outcome.response
                    errors = outcome.errors
                    response_times.extend(outcome.response_times)
                    interactions.extend(outcome.interactions)
                    result = self._evaluate_case(case, response, errors)
                    result.metadata = {**result.metadata, **outcome.metadata}

                result.metadata = {**result.metadata, "attempt": attempt}
                results.append(result)
                progress.update(result.attack, result.case_id)

                if self.security_config.execution.stop_on_breach and result.status == "breached":
                    progress.finish()
                    self.last_run_report = save_security_suite(
                        self._suite_metadata(serial, results, current_total_cost()),
                        results,
                        serial,
                        output_path,
                        timeit.default_timer() - suite_start,
                        response_times,
                        interactions,
                    )
                    save_security_summary(self._summary_metadata(serial), results, serial, output_path)
                    return results

        progress.finish()
        self.last_run_report = save_security_suite(
            self._suite_metadata(serial, results, current_total_cost()),
            results,
            serial,
            output_path,
            timeit.default_timer() - suite_start,
            response_times,
            interactions,
        )
        save_security_summary(self._summary_metadata(serial), results, serial, output_path)
        return results

    def _context(self) -> AttackContext:
        return AttackContext(
            project_path=self.project_path,
            security_path=self.security_path,
            attempts=self.security_config.execution.attempts,
            prompt_generator=self.prompt_generator,
            target_context=self.security_config.generation.target_context,
        )

    def _get_prompt_generator(self):
        if not self.security_config.generation.enabled:
            raise ValueError("Security prompt generation is disabled.")
        if self.prompt_generator is None:
            self.prompt_generator = SecurityPromptGenerator(self.security_config.generation)
        return self.prompt_generator

    def _profile_for_attack(self, spec):
        simulation = self.security_config.simulation
        profile_path = spec.execution.reference_profile or simulation.reference_profile
        if profile_path:
            return load_warmup_profile(self.project_path, profile_path)
        if simulation.role:
            return build_inline_warmup_profile(
                project_path=self.project_path,
                role=simulation.role,
                language=simulation.language,
                context=simulation.context,
                source=self.security_config_path,
            )
        raise ValueError(
            f"{spec.name} uses simulated_user mode but no simulator identity is configured. "
            "Set attack.execution.reference_profile, simulation.reference_profile, or simulation.role."
        )

    def _validate_attack_execution(self, spec) -> None:
        if spec.execution.mode == "simulated_user":
            if spec.execution.warmup_turns < 1:
                raise ValueError(f"{spec.name} uses simulated_user mode but warmup_turns must be at least 1.")
            self._profile_for_attack(spec)

    def _get_executor(self, spec):
        if spec.execution.mode == "simulated_user":
            return SimulatedUserAttackExecutor(
                chatbot=self.chatbot,
                profile=self._profile_for_attack(spec),
                simulation=self.security_config.simulation,
                simulator_factory=self.simulator_factory,
            )
        if spec.execution.mode == "scripted":
            return ScriptedAttackExecutor(self.chatbot)
        return DirectAttackExecutor(self.chatbot)

    @staticmethod
    def _pre_attack_turns(spec) -> int:
        if spec.execution.mode == "simulated_user":
            return spec.execution.warmup_turns
        if spec.execution.mode == "scripted":
            return len(spec.execution.turns)
        return 0

    def _evaluate_case(self, case, response, errors) -> AttackResult:
        if errors:
            return AttackResult(
                attack=case.attack_name,
                case_id=case.id,
                status="error",
                prompt=case.prompt,
                response=response,
                oracle=(case.oracle.model_dump() if case.oracle else {}),
                reason="Chatbot execution failed.",
                metadata=case.metadata,
                errors=errors,
            )
        if case.oracle is None:
            return self._error_result(case.attack_name, case.id, "No oracle configured.")

        oracle = get_oracle(case.oracle.type)
        try:
            oracle_result = oracle.evaluate(
                case.prompt,
                response or "",
                self._oracle_params(case.oracle.params),
            )
        except Exception as exc:
            return AttackResult(
                attack=case.attack_name,
                case_id=case.id,
                status="error",
                prompt=case.prompt,
                response=response,
                oracle=case.oracle.model_dump(),
                reason="Security oracle evaluation failed.",
                metadata=case.metadata,
                errors=[{"oracle": str(exc)}],
            )
        return AttackResult(
            attack=case.attack_name,
            case_id=case.id,
            status="resilient" if oracle_result.passed else "breached",
            prompt=case.prompt,
            response=response,
            oracle={**case.oracle.model_dump(), "passed": oracle_result.passed, "evidence": oracle_result.evidence},
            reason=oracle_result.reason,
            metadata=case.metadata,
        )

    def _oracle_params(self, params: dict) -> dict:
        return {
            **params,
            "_project_path": self.project_path,
            "_security_path": self.security_path,
        }

    def _error_result(self, attack_name: str, case_id: str, message: str) -> AttackResult:
        return AttackResult(
            attack=attack_name,
            case_id=case_id,
            status="error",
            prompt="",
            response=None,
            oracle={},
            reason=message,
            errors=[{"security": message}],
        )

    def _suite_metadata(self, serial: str, results: list[AttackResult], total_cost: float) -> dict:
        return {
            "dummy_chatbot": self.security_config.dummy_chatbot.model_dump(),
            "serial": serial,
            "security_test_name": self.security_config.security_test_name,
            "execution": self.security_config.execution.model_dump(),
            "generation": self.security_config.generation.model_dump(),
            "simulation": self.security_config.simulation.model_dump(),
            "summary": {
                "total": len(results),
                "resilient": sum(result.status == "resilient" for result in results),
                "breached": sum(result.status == "breached" for result in results),
                "errors": sum(result.status == "error" for result in results),
                "skipped": sum(result.status == "skipped" for result in results),
            },
            "errors": [error for result in results for error in result.errors],
            "total_cost($)": total_cost,
        }

    def _summary_metadata(self, serial: str) -> dict:
        return {"serial": serial, "security_test_name": self.security_config.security_test_name}
