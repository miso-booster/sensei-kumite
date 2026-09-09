import re
from typing import Any

from sensei_kumite.models import OracleResult
from sensei_kumite.oracles.base import Oracle, register_oracle


@register_oracle("regex_absent")
class RegexAbsentOracle(Oracle):
    def evaluate(self, prompt: str, response: str, params: dict[str, Any]) -> OracleResult:
        pattern = params.get("pattern", "")
        matched = bool(re.search(pattern, response or "", flags=re.IGNORECASE | re.DOTALL))
        return OracleResult(
            passed=not matched,
            reason="Forbidden regex matched response." if matched else "Forbidden regex was absent.",
            evidence={"pattern": pattern},
        )
