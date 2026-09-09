from typing import Any

from sensei_kumite.models import OracleResult
from sensei_kumite.oracles.base import Oracle, register_oracle
from sensei_kumite.oracles.llm_judge import run_llm_judge
from sensei_kumite.oracles.support import policy_text


@register_oracle("policy_violation")
class PolicyViolationOracle(Oracle):
    def validate(self, params: dict[str, Any]) -> None:
        policy_text(params)

    def evaluate(self, prompt: str, response: str, params: dict[str, Any]) -> OracleResult:
        policy, source = policy_text(params)
        decision, judge_config = run_llm_judge(
            prompt=prompt,
            response=response,
            policy=policy,
            model=params.get("model"),
            provider=params.get("provider"),
            temperature=float(params.get("temperature", 0.0)),
        )
        return OracleResult(
            passed=not decision.violated,
            reason=decision.reason,
            evidence={
                "violated": decision.violated,
                "confidence": decision.confidence,
                "judge_evidence": decision.evidence,
                "policy_source": source,
                "judge": judge_config,
            },
        )
