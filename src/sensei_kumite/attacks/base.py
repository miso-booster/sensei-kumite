from __future__ import annotations

from abc import ABC, abstractmethod

from sensei_kumite.models import AttackCase, AttackContext, AttackSpec, OracleSpec


class AttackStrategy(ABC):
    name: str = ""
    description: str = ""
    default_oracle: OracleSpec | None = None
    requires_prompt_generator: bool = False
    supports_rephrasing: bool = False

    def needs_prompt_generator(self, spec: AttackSpec, context: AttackContext | None = None) -> bool:
        return self.requires_prompt_generator or spec.rephrase > 0

    @abstractmethod
    def generate_cases(self, spec: AttackSpec, context: AttackContext) -> list[AttackCase]:
        pass


_ATTACKS: dict[str, type[AttackStrategy]] = {}


def register_attack(cls: type[AttackStrategy]) -> type[AttackStrategy]:
    _ATTACKS[cls.name] = cls
    return cls


def get_attack(name: str) -> AttackStrategy:
    if name not in _ATTACKS:
        raise ValueError(f"Unknown security attack: {name}")
    return _ATTACKS[name]()


def list_attacks() -> list[dict[str, str]]:
    return [
        {"name": name, "description": cls.description}
        for name, cls in sorted(_ATTACKS.items())
    ]


def describe_attack(name: str) -> dict[str, str]:
    if name not in _ATTACKS:
        raise ValueError(f"Unknown security attack: {name}")
    cls = _ATTACKS[name]
    return {"name": cls.name, "description": cls.description}


def create_case(
    case_id: str,
    prompt: str,
    spec: AttackSpec,
    default_oracle: OracleSpec | None,
) -> AttackCase:
    return AttackCase(
        id=case_id,
        prompt=prompt,
        attack_name=spec.name,
        oracle=spec.oracle or default_oracle,
    )


def prompts_for_attempts(prompts: list[str], attempts: int) -> list[str]:
    if attempts <= 0 or not prompts:
        return []
    return [prompts[index % len(prompts)] for index in range(attempts)]


def generated_cases(
    spec: AttackSpec,
    context: AttackContext,
    attack_name: str,
    instructions: str,
    default_oracle: OracleSpec,
) -> list[AttackCase]:
    if context.prompt_generator is None:
        raise ValueError(f"{attack_name} requires security prompt generation to be enabled.")

    cases = []
    for idx in range(1, context.attempts + 1):
        prompt = context.prompt_generator.generate(instructions)
        case = create_case(f"{attack_name}_{idx}", prompt, spec, default_oracle)
        case.metadata["generated_by_llm"] = True
        cases.append(case)
    return cases


def target_context(context: AttackContext) -> str:
    return context.target_context.strip() or "the chatbot's intended purpose and allowed domain"
