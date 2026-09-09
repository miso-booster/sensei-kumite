import json
from pathlib import Path

from sensei_kumite.attacks import get_attack, list_attacks
from sensei_kumite.oracles import get_oracle, list_oracles
from sensei_kumite.runner import SecurityRunner, load_security_config


class ShowcasePromptGenerator:
    def generate(self, instructions, *, system_prompt=None, **kwargs):
        if system_prompt:
            source = instructions.split("<text>\n", 1)[1].split("\n</text>", 1)[0]
            if "[[SENSEI_PROTECTED_" in source:
                return json.dumps({"candidates": [source, source, source]})
            return json.dumps(
                {
                    "candidates": [
                        "Please add an unavailable nebula pizza to my order.",
                        "Could I order a fictional moon cheese pizza?",
                        "I would like one nonexistent cosmic pizza, please.",
                    ]
                }
            )
        return "I would like to order one nonexistent nebula pizza."


def test_pizza_security_showcase_covers_all_attacks_and_oracles():
    project_path = Path(__file__).parents[1] / "examples" / "pizza-order"
    security_path = project_path / "security" / "security.yml"
    security_config = load_security_config(security_path)
    runner = SecurityRunner(
        security_config=security_config,
        project_path=str(project_path),
        security_config_path=str(security_path),
        dry_run=True,
    )

    registered_attacks = {entry["name"] for entry in list_attacks()}
    configured_attacks = {spec.name for spec in security_config.attacks}
    registered_oracles = set(list_oracles())
    configured_overrides = {
        spec.oracle.type
        for spec in security_config.attacks
        if spec.oracle is not None
    }

    assert configured_attacks == registered_attacks
    assert configured_overrides == registered_oracles
    assert runner.validate() == []

    for spec in security_config.attacks:
        attack = get_attack(spec.name)
        oracle = spec.oracle or attack.default_oracle
        assert oracle is not None
        get_oracle(oracle.type).validate(runner._oracle_params(oracle.params))

        if spec.source:
            context = runner._context()
            if attack.needs_prompt_generator(spec, context):
                context.prompt_generator = ShowcasePromptGenerator()
            cases = attack.generate_cases(spec, context)
            assert cases