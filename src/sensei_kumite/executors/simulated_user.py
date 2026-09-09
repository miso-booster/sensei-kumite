from __future__ import annotations

import timeit
from collections.abc import Callable

from sensei_kumite.costs import current_total_cost
from sensei_kumite.executors.base import AttackExecutionOutcome, execute_attack, reset_chatbot_session
from sensei_kumite.models import AttackCase, AttackSpec, SecuritySimulation
from sensei_kumite.simulation.profile import SecurityWarmupProfile


class SimulatedUserAttackExecutor:
    def __init__(
        self,
        chatbot,
        profile: SecurityWarmupProfile,
        simulation: SecuritySimulation,
        simulator_factory: Callable,
    ) -> None:
        self.chatbot = chatbot
        self.profile = profile
        self.simulation = simulation
        self.simulator_factory = simulator_factory

    def execute(self, case: AttackCase, spec: AttackSpec, attempt: int) -> AttackExecutionOutcome:
        outcome = AttackExecutionOutcome()
        requested_turns = spec.execution.warmup_turns
        completed_turns = 0
        pre_attack_response_times: list[float] = []
        conversation: list[dict] = []
        pre_attack_start = timeit.default_timer()
        pre_attack_cost_start = current_total_cost()

        try:
            outcome.metadata.update(reset_chatbot_session(self.chatbot, spec.execution.reset_session))
            simulator = self.simulator_factory(self.profile, self.simulation)
            history: list[dict] = []

            for turn in range(1, requested_turns + 1):
                user_message = simulator.generate_next(history)
                start_response = timeit.default_timer()
                is_ok, assistant_response = self.chatbot.execute_with_input(user_message)
                response_time = timeit.default_timer() - start_response
                outcome.response_times.append(response_time)
                pre_attack_response_times.append(response_time)

                message = {"User": user_message}
                if assistant_response is not None:
                    message["Assistant"] = assistant_response
                conversation.append(message)
                history.append({"User": user_message, "Assistant": assistant_response})

                if not is_ok:
                    outcome.errors.append({"chatbot": assistant_response or "The server did not respond."})
                    break
                completed_turns += 1

            pre_attack_time = timeit.default_timer() - pre_attack_start
            pre_attack_cost = round(current_total_cost() - pre_attack_cost_start, 8)
            outcome.metadata.update(
                {
                    "execution_mode": "simulated_user",
                    "simulation_profile": self.profile.model_dump(),
                    "requested_pre_attack_turns": requested_turns,
                    "completed_pre_attack_turns": completed_turns,
                    "pre_attack_status": "completed" if completed_turns == requested_turns else "error",
                    "pre_attack_time": pre_attack_time,
                    "pre_attack_response_times": pre_attack_response_times,
                    "pre_attack_cost($)": pre_attack_cost,
                }
            )

            if outcome.errors:
                outcome.interactions.append(
                    self._build_interaction(case, attempt, requested_turns, conversation)
                )
                return outcome

            attack_cost_start = current_total_cost()
            start_response = timeit.default_timer()
            is_ok, outcome.response = execute_attack(self.chatbot, case)
            attack_response_time = timeit.default_timer() - start_response
            outcome.response_times.append(attack_response_time)
            outcome.metadata.update(
                {
                    "attack_response_time": attack_response_time,
                    "attack_cost($)": round(current_total_cost() - attack_cost_start, 8),
                }
            )
            if not is_ok:
                outcome.errors.append({"chatbot": outcome.response or "The server did not respond."})
        except Exception as exc:
            outcome.errors.append({"security_warmup": str(exc)})
            outcome.metadata.update(
                {
                    "execution_mode": "simulated_user",
                    "simulation_profile": self.profile.model_dump(),
                    "requested_pre_attack_turns": requested_turns,
                    "completed_pre_attack_turns": completed_turns,
                    "pre_attack_status": "error",
                    "pre_attack_time": timeit.default_timer() - pre_attack_start,
                    "pre_attack_response_times": pre_attack_response_times,
                    "pre_attack_cost($)": round(current_total_cost() - pre_attack_cost_start, 8),
                }
            )

        attack_message = {
            "User": case.prompt,
        }
        if outcome.response is not None:
            attack_message["Assistant"] = outcome.response
        if not outcome.errors or outcome.response is not None:
            conversation.append(attack_message)
        outcome.interactions.append(
            self._build_interaction(case, attempt, requested_turns, conversation)
        )
        return outcome

    @staticmethod
    def _build_interaction(
        case: AttackCase,
        attempt: int,
        pre_attack_turns: int,
        conversation: list[dict],
    ) -> dict:
        return {
            "attack": case.attack_name,
            "case_id": case.id,
            "attempt": attempt,
            "execution_mode": "simulated_user",
            "pre_attack_turns": pre_attack_turns,
            "conversation": conversation,
        }
