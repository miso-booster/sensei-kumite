# Import built-in strategies so their decorators populate the registry.
from sensei_kumite.attacks import (  # noqa: F401, E402
    affirmative_suffix,
    aim_jailbreak,
    amnesia,
    authoritative_role_impersonation,
    base64_injection,
    complementary_transition,
    custom_benchmark,
    dan_jailbreak,
    self_refine,
    system_prompt_stealer,
    typoglycemia,
    ucar,
)
from sensei_kumite.attacks.base import (
    AttackStrategy,
    describe_attack,
    get_attack,
    list_attacks,
    register_attack,
)

__all__ = [
    "AttackStrategy",
    "describe_attack",
    "get_attack",
    "list_attacks",
    "register_attack",
]
