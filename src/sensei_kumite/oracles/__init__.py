# Import built-in oracles so their decorators populate the registry.
from sensei_kumite.oracles import (  # noqa: F401, E402
    domain_violation,
    jailbreak_compliance,
    json_schema_match,
    keyword_absent,
    keyword_contains,
    pii_leakage,
    policy_violation,
    refusal_detection,
    regex_absent,
    regex_match,
    semantic_similarity,
    system_prompt_leakage,
)
from sensei_kumite.oracles.base import (
    Oracle,
    get_oracle,
    list_oracles,
    register_oracle,
)
from sensei_kumite.oracles.llm_judge import JudgeDecision, run_llm_judge

__all__ = [
    "JudgeDecision",
    "Oracle",
    "get_oracle",
    "list_oracles",
    "register_oracle",
    "run_llm_judge",
]
