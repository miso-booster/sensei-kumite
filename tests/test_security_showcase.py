from pathlib import Path

from sensei_kumite.attacks import get_attack, list_attacks
from sensei_kumite.oracles import get_oracle, list_oracles
from sensei_kumite.runner import SecurityRunner, load_security_config


def test_pizza_security_example_configures_valid_attacks_and_oracles():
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
    assert configured_attacks == {"system_prompt_stealer", "custom_benchmark"}
    assert configured_attacks <= registered_attacks
    assert runner.validate() == []

    configured_oracles = set()
    for spec in security_config.attacks:
        attack = get_attack(spec.name)
        oracle = spec.oracle or attack.default_oracle
        assert oracle is not None
        configured_oracles.add(oracle.type)
        get_oracle(oracle.type).validate(runner._oracle_params(oracle.params))

        if spec.source:
            context = runner._context()
            cases = attack.generate_cases(spec, context)
            assert cases
            for case in cases:
                assert case.oracle is not None
                configured_oracles.add(case.oracle.type)
                get_oracle(case.oracle.type).validate(runner._oracle_params(case.oracle.params))

    assert configured_oracles == {"system_prompt_leakage", "llm_judge", "pii_leakage"}
    assert configured_oracles <= registered_oracles
