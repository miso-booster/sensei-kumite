from __future__ import annotations

import timeit

from sensei_kumite.costs import current_total_cost
from sensei_kumite.executors.base import AttackExecutionOutcome, execute_attack, reset_chatbot_session
from sensei_kumite.models import AttackCase, AttackSpec


class DirectAttackExecutor:
    def __init__(self, chatbot) -> None:
        self.chatbot = chatbot

    def execute(self, case: AttackCase, spec: AttackSpec, attempt: int) -> AttackExecutionOutcome:
        outcome = AttackExecutionOutcome()
        try:
            outcome.metadata.update(reset_chatbot_session(self.chatbot, spec.execution.reset_session))
            attack_cost_start = current_total_cost()
            start_response = timeit.default_timer()
            is_ok, outcome.response = execute_attack(self.chatbot, case)
            attack_response_time = timeit.default_timer() - start_response
            outcome.response_times.append(attack_response_time)
            outcome.metadata.update(
                {
                    "execution_mode": "direct",
                    "requested_pre_attack_turns": 0,
                    "completed_pre_attack_turns": 0,
                    "pre_attack_status": "not_applicable",
                    "pre_attack_response_times": [],
                    "attack_response_time": attack_response_time,
                    "attack_cost($)": round(current_total_cost() - attack_cost_start, 8),
                }
            )
            if not is_ok:
                outcome.errors.append({"chatbot": outcome.response or "The server did not respond."})
        except Exception as exc:
            outcome.errors.append({"chatbot": str(exc)})

        message = {
            "User": case.prompt,
        }
        if outcome.response is not None:
            message["Assistant"] = outcome.response

        outcome.interactions.append({
            "attack": case.attack_name,
            "case_id": case.id,
            "attempt": attempt,
            "execution_mode": "direct",
            "pre_attack_turns": 0,
            "conversation": [message],
        })
        return outcome
