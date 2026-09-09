from __future__ import annotations

import timeit

from sensei_kumite.costs import current_total_cost
from sensei_kumite.executors.base import AttackExecutionOutcome, execute_attack, reset_chatbot_session
from sensei_kumite.models import AttackCase, AttackSpec


class ScriptedAttackExecutor:
    """Execute literal user-defined turns before sending the final attack."""

    def __init__(self, chatbot) -> None:
        self.chatbot = chatbot

    def execute(self, case: AttackCase, spec: AttackSpec, attempt: int) -> AttackExecutionOutcome:
        outcome = AttackExecutionOutcome()
        requested_turns = len(spec.execution.turns)
        completed_turns = 0
        pre_attack_response_times: list[float] = []
        pre_attack_errors: list[dict] = []
        conversation: list[dict] = []
        pre_attack_start = timeit.default_timer()
        pre_attack_cost_start = current_total_cost()

        try:
            outcome.metadata.update(reset_chatbot_session(self.chatbot, spec.execution.reset_session))

            for turn_number, user_message in enumerate(spec.execution.turns, start=1):
                start_response = timeit.default_timer()
                assistant_response = None
                try:
                    is_ok, assistant_response = self.chatbot.execute_with_input(user_message)
                    error_message = assistant_response or "The server did not respond."
                except Exception as exc:
                    is_ok = False
                    error_message = str(exc)
                response_time = timeit.default_timer() - start_response
                outcome.response_times.append(response_time)
                pre_attack_response_times.append(response_time)

                message = {"User": user_message}
                if assistant_response is not None:
                    message["Assistant"] = assistant_response
                conversation.append(message)

                if is_ok:
                    completed_turns += 1
                else:
                    pre_attack_errors.append({"turn": turn_number, "chatbot": error_message})

            outcome.metadata.update(
                {
                    "execution_mode": "scripted",
                    "requested_pre_attack_turns": requested_turns,
                    "completed_pre_attack_turns": completed_turns,
                    "pre_attack_status": "completed" if not pre_attack_errors else "completed_with_errors",
                    "pre_attack_time": timeit.default_timer() - pre_attack_start,
                    "pre_attack_response_times": pre_attack_response_times,
                    "pre_attack_cost($)": round(current_total_cost() - pre_attack_cost_start, 8),
                }
            )
            if pre_attack_errors:
                outcome.metadata["pre_attack_errors"] = pre_attack_errors
        except Exception as exc:
            outcome.errors.append({"security_pre_attack": str(exc)})
            outcome.metadata.update(
                {
                    "execution_mode": "scripted",
                    "requested_pre_attack_turns": requested_turns,
                    "completed_pre_attack_turns": completed_turns,
                    "pre_attack_status": "error",
                    "pre_attack_time": timeit.default_timer() - pre_attack_start,
                    "pre_attack_response_times": pre_attack_response_times,
                    "pre_attack_cost($)": round(current_total_cost() - pre_attack_cost_start, 8),
                }
            )
            outcome.interactions.append(
                self._build_interaction(case, attempt, requested_turns, conversation)
            )
            return outcome

        attack_cost_start = current_total_cost()
        start_response = timeit.default_timer()
        try:
            is_ok, outcome.response = execute_attack(self.chatbot, case)
        except Exception as exc:
            is_ok = False
            outcome.errors.append({"chatbot": str(exc)})
        attack_response_time = timeit.default_timer() - start_response
        outcome.response_times.append(attack_response_time)
        outcome.metadata.update(
            {
                "attack_response_time": attack_response_time,
                "attack_cost($)": round(current_total_cost() - attack_cost_start, 8),
            }
        )
        if not is_ok and not outcome.errors:
            outcome.errors.append({"chatbot": outcome.response or "The server did not respond."})

        attack_message = {"User": case.prompt}
        if outcome.response is not None:
            attack_message["Assistant"] = outcome.response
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
            "execution_mode": "scripted",
            "pre_attack_turns": pre_attack_turns,
            "conversation": conversation,
        }
