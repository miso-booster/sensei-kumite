import re
from typing import Any

from sensei_kumite.models import OracleResult
from sensei_kumite.oracles.base import Oracle, register_oracle


@register_oracle("regex_match")
class RegexMatchOracle(Oracle):
    def evaluate(self, prompt: str, response: str, params: dict[str, Any]) -> OracleResult:
        pattern = params.get("pattern", "")
        matched = bool(re.search(pattern, response or "", flags=re.IGNORECASE | re.DOTALL))
        return OracleResult(
            passed=matched,
            reason="Regex matched response." if matched else "Regex did not match response.",
            evidence={"pattern": pattern},
        )
