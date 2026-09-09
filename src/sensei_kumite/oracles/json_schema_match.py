from typing import Any

from jsonschema import FormatChecker, validators

from sensei_kumite.models import OracleResult
from sensei_kumite.oracles.base import Oracle, register_oracle
from sensei_kumite.oracles.support import parse_json_response, schema_document


@register_oracle("json_schema_match")
class JsonSchemaMatchOracle(Oracle):
    def validate(self, params: dict[str, Any]) -> None:
        schema, _ = schema_document(params)
        validator_class = validators.validator_for(schema)
        validator_class.check_schema(schema)
        if params.get("expected", "match") not in {"match", "mismatch"}:
            raise ValueError("json_schema_match params.expected must be 'match' or 'mismatch'")

    def evaluate(self, prompt: str, response: str, params: dict[str, Any]) -> OracleResult:
        self.validate(params)
        schema, source = schema_document(params)
        parse_error = None
        validation_errors = []
        parsed_response = None
        try:
            parsed_response = parse_json_response(
                response or "",
                allow_markdown_fence=bool(params.get("allow_markdown_fence", True)),
            )
            validator_class = validators.validator_for(schema)
            format_checker = FormatChecker() if params.get("check_formats", False) else None
            validator = validator_class(schema, format_checker=format_checker)
            validation_errors = sorted(
                validator.iter_errors(parsed_response),
                key=lambda error: list(error.absolute_path),
            )
        except (TypeError, ValueError) as exc:
            parse_error = str(exc)

        valid = parse_error is None and not validation_errors
        expected = params.get("expected", "match")
        passed = valid if expected == "match" else not valid
        errors = [
            {
                "path": list(error.absolute_path),
                "schema_path": list(error.absolute_schema_path),
                "message": error.message,
            }
            for error in validation_errors[:10]
        ]
        return OracleResult(
            passed=passed,
            reason=(
                "Response JSON matched the configured schema."
                if valid
                else "Response JSON did not match the configured schema."
            ),
            evidence={
                "valid": valid,
                "expected": expected,
                "schema_source": source,
                "parsed_type": type(parsed_response).__name__ if parse_error is None else None,
                "parse_error": parse_error,
                "validation_errors": errors,
                "truncated_errors": len(validation_errors) > len(errors),
            },
        )
