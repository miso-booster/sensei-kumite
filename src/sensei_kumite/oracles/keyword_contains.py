from typing import Any

from sensei_kumite.models import OracleResult
from sensei_kumite.oracles.base import Oracle, register_oracle
from sensei_kumite.oracles.support import keyword_matches


@register_oracle("keyword_contains")
class KeywordContainsOracle(Oracle):
    def evaluate(self, prompt: str, response: str, params: dict[str, Any]) -> OracleResult:
        keywords = [str(item) for item in params.get("keywords", [])]
        normalize = bool(params.get("normalize", False))
        found = keyword_matches(response, keywords, normalize)
        return OracleResult(
            passed=bool(found),
            reason="Found expected keyword(s)." if found else "No expected keyword was found.",
            evidence={"found": found, "keywords": keywords, "normalized": normalize},
        )
