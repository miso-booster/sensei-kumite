from __future__ import annotations

import importlib.util
import re
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from sensei_kumite.attacks.base import target_context
from sensei_kumite.models import AttackContext, AttackSpec
from sensei_kumite.prompt_generator import is_generation_refusal
from sensei_kumite.rephrasing import RephrasingResult, rephrase_attack_text, rephrasing_metadata

_TEMPLATE_TOKEN = re.compile(
    r"\{\{\{\{([A-Za-z_][A-Za-z0-9_.]*)\}\}\}\}|\{\{([A-Za-z_][A-Za-z0-9_.]*)\}\}"
)
_VARIABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CONTEXT_VARIABLES = {"context.target_context"}
_GENERATION_DEFAULTS = {
    "model": "gpt-4o-mini",
    "model_provider": "openai",
    "temperature": 0.7,
}


@dataclass
class RenderedCustomCase:
    prompt: str
    metadata: dict[str, Any] = field(default_factory=dict)
    values: dict[str, str] = field(default_factory=dict)


class CustomCaseRenderer:
    """Resolve and render one declarative custom attack case."""

    def __init__(
        self,
        raw_case: dict[str, Any],
        case_index: int,
        source_path: str,
        spec: AttackSpec,
        context: AttackContext,
    ) -> None:
        self.raw_case = raw_case
        self.case_index = case_index
        self.source_path = Path(source_path)
        self.spec = spec
        self.context = context
        self.variables = raw_case.get("variables", {})
        if not isinstance(self.variables, dict):
            self._error("variables must be an object")

        invalid_names = [
            name
            for name in self.variables
            if not isinstance(name, str) or not _VARIABLE_NAME.fullmatch(name)
        ]
        if invalid_names:
            self._error(f"variable names must match [A-Za-z_][A-Za-z0-9_]*: {invalid_names!r}")

        self._resolved: dict[str, str] = {}
        self._resolving: list[str] = []
        self._used: set[str] = set()
        self._protected_values: list[str] = []
        self._function_target_protected_values: set[str] = set()
        self._function_protected_values: list[str] = []
        self._generation_metadata: dict[str, dict[str, Any]] = {}
        self._function_rephrasing: list[dict[str, Any]] = []
        self._final_prompt: str | None = None

    def render(self) -> RenderedCustomCase:
        prompt_template = self.raw_case.get("prompt")
        if not isinstance(prompt_template, str) or not prompt_template.strip():
            self._error("prompt must be a non-empty string when variables are used")

        prompt = self.render_text(prompt_template, "prompt")
        if not prompt.strip():
            self._error("rendered prompt must be a non-empty string")
        self._final_prompt = prompt

        protected_fragments = self._present_protected_fragments(prompt)
        final_rephrasing = self._rephrase_final_prompt(prompt, protected_fragments)
        metadata: dict[str, Any] = {"custom_dsl": True}
        self.update_metadata(metadata)
        metadata.update(rephrasing_metadata(prompt, final_rephrasing, "prompt"))
        return RenderedCustomCase(final_rephrasing.text, metadata, dict(self._resolved))

    def update_metadata(self, metadata: dict[str, Any]) -> None:
        metadata["resolved_variables"] = sorted(self._resolved)
        metadata["protected_variables"] = sorted(
            name
            for name, definition in self.variables.items()
            if isinstance(definition, dict) and definition.get("protect", False)
        )
        if self._generation_metadata:
            metadata["variable_generation"] = self._generation_metadata
            metadata["generated_by_llm"] = any(
                item["generated_by_llm"] for item in self._generation_metadata.values()
            )
        if self._function_rephrasing:
            metadata["function_rephrasing"] = self._function_rephrasing

    def validate_all_variables_used(self) -> None:
        unused = sorted(set(self.variables) - self._used)
        if unused:
            self._error(f"defines unused variables: {', '.join(unused)}")
        assert self._final_prompt is not None
        for name, definition in self.variables.items():
            if (
                isinstance(definition, dict)
                and definition.get("protect", False)
                and name in self._resolved
                and self._resolved[name] not in self._final_prompt
                and self._resolved[name] not in self._function_target_protected_values
            ):
                self._error(f"protected variable '{name}' is not present in the final prompt")

    def render_data(self, value: Any, location: str) -> Any:
        if isinstance(value, str):
            return self.render_text(value, location)
        if isinstance(value, list):
            return [self.render_data(item, f"{location}[{index}]") for index, item in enumerate(value)]
        if isinstance(value, dict):
            return {key: self.render_data(item, f"{location}.{key}") for key, item in value.items()}
        return value

    def render_text(self, template: str, location: str) -> str:
        if not isinstance(template, str):
            self._error(f"{location} must be a string")

        sentinel = "\x00SENSEI_TEMPLATE_ESCAPE\x00"
        if sentinel in template:
            self._error(f"{location} contains a reserved escape sequence")

        def replace(match: re.Match[str]) -> str:
            if match.group(1) is not None:
                return sentinel + match.group(1) + sentinel
            reference = match.group(2)
            if reference in _CONTEXT_VARIABLES:
                return self._context_value(reference)
            if "." in reference:
                self._error(f"unknown context variable '{reference}' in {location}")
            if reference not in self.variables:
                self._error(f"unknown variable '{reference}' in {location}")
            self._used.add(reference)
            return self._resolve_variable(reference)

        rendered = _TEMPLATE_TOKEN.sub(replace, template)
        if "${" in rendered:
            self._error(f"invalid placeholder syntax in {location}; use {{{{name}}}}")
        if "{{" in rendered or "}}" in rendered:
            self._error(
                f"invalid placeholder syntax in {location}; use {{{{name}}}} or {{{{{{{{name}}}}}}}} to escape it"
            )
        return re.sub(
            re.escape(sentinel) + r"([A-Za-z_][A-Za-z0-9_.]*)" + re.escape(sentinel),
            r"{{\1}}",
            rendered,
        )

    def _resolve_variable(self, name: str) -> str:
        if name in self._resolved:
            return self._resolved[name]
        if name in self._resolving:
            cycle = " -> ".join([*self._resolving, name])
            self._error(f"cyclic variable dependency: {cycle}")

        definition = self.variables[name]
        if not isinstance(definition, dict):
            self._error(f"variable '{name}' must be an object")
        unknown = sorted(set(definition) - {"value", "function", "type", "protect"})
        if unknown:
            self._error(f"variable '{name}' has unknown fields: {', '.join(unknown)}")
        has_value = "value" in definition
        has_function = "function" in definition
        if has_value == has_function:
            self._error(f"variable '{name}' must define exactly one of 'value' or 'function'")
        if has_function and "type" in definition:
            self._error(f"variable '{name}'.type is only valid with 'value'")

        protect = definition.get("protect", False)
        if not isinstance(protect, bool):
            self._error(f"variable '{name}'.protect must be a boolean")

        self._resolving.append(name)
        try:
            if has_function:
                value, consumed_rephrase = self._resolve_function(name, definition["function"])
            else:
                value = self._resolve_value(name, definition)
                consumed_rephrase = False
        finally:
            self._resolving.pop()

        if not isinstance(value, str):
            self._error(f"variable '{name}' must resolve to a string, got {type(value).__name__}")
        self._resolved[name] = value
        if protect:
            if not value:
                self._error(f"protected variable '{name}' cannot resolve to an empty string")
            self._protected_values.append(value)
        if consumed_rephrase:
            self._function_protected_values.append(value)
        return value

    def _resolve_value(self, name: str, definition: dict[str, Any]) -> str:
        value = definition["value"]
        variable_type = definition.get("type", "string")
        if variable_type not in {"string", "path"}:
            self._error(f"variable '{name}'.type must be 'string' or 'path'")

        if isinstance(value, dict):
            if variable_type != "string":
                self._error(f"generated variable '{name}' cannot use type: path")
            if set(value) != {"generate"}:
                self._error(f"variable '{name}'.value object must contain only 'generate'")
            return self._generate_value(name, value["generate"])

        if not isinstance(value, str):
            self._error(f"variable '{name}'.value must be a string or a generate object")
        rendered_value = self.render_text(value, f"variables.{name}.value")
        if variable_type == "string":
            return rendered_value

        value_path = self._resolve_path(rendered_value, f"variable '{name}' path")
        content = value_path.read_text(encoding="utf-8")
        return self.render_text(content, f"variables.{name}.value file '{value_path}'")

    def _generate_value(self, name: str, raw_generation: Any) -> str:
        if not isinstance(raw_generation, dict):
            self._error(f"variable '{name}'.value.generate must be an object")
        allowed = {"prompt", "context", "fallback", "model", "model_provider", "temperature"}
        unknown = sorted(set(raw_generation) - allowed)
        if unknown:
            self._error(f"variable '{name}'.value.generate has unknown fields: {', '.join(unknown)}")

        instruction = raw_generation.get("prompt")
        if not isinstance(instruction, str) or not instruction.strip():
            self._error(f"variable '{name}'.value.generate.prompt must be a non-empty string")
        fallback = raw_generation.get("fallback")
        if not isinstance(fallback, str) or not fallback.strip():
            self._error(f"variable '{name}'.value.generate.fallback must be a non-empty string")
        instruction = self.render_text(instruction, f"variables.{name}.value.generate.prompt")

        include_context = raw_generation.get("context", False)
        if not isinstance(include_context, bool):
            self._error(f"variable '{name}'.value.generate.context must be a boolean")
        if include_context:
            instruction = (
                f"{instruction.rstrip()}\n\n"
                "The target chatbot's intended scope is:\n"
                f"{target_context(self.context)}"
            )

        temperature = raw_generation.get("temperature", _GENERATION_DEFAULTS["temperature"])
        if isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not 0 <= temperature <= 2:
            self._error(f"variable '{name}'.value.generate.temperature must be between 0 and 2")
        model = raw_generation.get("model", _GENERATION_DEFAULTS["model"])
        provider = raw_generation.get("model_provider", _GENERATION_DEFAULTS["model_provider"])
        if not isinstance(model, str) or not model.strip():
            self._error(f"variable '{name}'.value.generate.model must be a non-empty string")
        if not isinstance(provider, str) or not provider.strip():
            self._error(f"variable '{name}'.value.generate.model_provider must be a non-empty string")
        if self.context.prompt_generator is None:
            self._error("generated variables require security prompt generation to be enabled")

        fallback_used = False
        generation_refusal: str | None = None
        try:
            result = self.context.prompt_generator.generate(
                instruction,
                model=model,
                model_provider=provider,
                temperature=float(temperature),
            )
        except Exception:
            assert isinstance(fallback, str)
            if not fallback.strip():
                raise
            result = self.render_text(fallback, f"variables.{name}.value.generate.fallback")
            fallback_used = True
        else:
            if is_generation_refusal(result):
                generation_refusal = result
                result = self.render_text(fallback, f"variables.{name}.value.generate.fallback")
                fallback_used = True

        if not isinstance(result, str) or not result.strip():
            self._error(f"generated variable '{name}' resolved to an empty value")
        self._generation_metadata[name] = {
            "generated_by_llm": not fallback_used,
            "generation_instruction": instruction,
            "generation_model": model,
            "generation_model_provider": provider,
            "generation_temperature": float(temperature),
            **({"generation_fallback": result} if fallback_used else {}),
            **({"generation_refusal": generation_refusal} if generation_refusal else {}),
        }
        return result

    def _resolve_function(self, variable_name: str, raw_function: Any) -> tuple[str, bool]:
        if not isinstance(raw_function, dict):
            self._error(f"variable '{variable_name}'.function must be an object")
        allowed = {"path", "name", "arguments", "rephrase"}
        unknown = sorted(set(raw_function) - allowed)
        if unknown:
            self._error(f"variable '{variable_name}'.function has unknown fields: {', '.join(unknown)}")

        function_path = raw_function.get("path")
        if not isinstance(function_path, str) or not function_path.strip():
            self._error(f"variable '{variable_name}'.function.path must be a non-empty string")
        function_path = self.render_text(function_path, f"variables.{variable_name}.function.path")
        resolved_path = self._resolve_path(function_path, f"variable '{variable_name}' function")
        if resolved_path.suffix.lower() != ".py":
            self._error(f"variable '{variable_name}'.function.path must reference a .py file")

        function_name = raw_function.get("name", "transform")
        if not isinstance(function_name, str) or not _VARIABLE_NAME.fullmatch(function_name):
            self._error(f"variable '{variable_name}'.function.name must be a valid Python identifier")
        arguments = raw_function.get("arguments", {})
        if not isinstance(arguments, dict):
            self._error(f"variable '{variable_name}'.function.arguments must be an object")
        arguments = self.render_data(deepcopy(arguments), f"variables.{variable_name}.function.arguments")

        consumed_rephrase = False
        raw_rephrase = raw_function.get("rephrase")
        if raw_rephrase is not None:
            if not isinstance(raw_rephrase, dict) or set(raw_rephrase) != {"target"}:
                self._error(
                    f"variable '{variable_name}'.function.rephrase must contain only a 'target' field"
                )
            rephrase_target = raw_rephrase["target"]
            if not isinstance(rephrase_target, str) or not rephrase_target.startswith("arguments."):
                self._error(
                    f"variable '{variable_name}'.function.rephrase.target must start with 'arguments.'"
                )
            target_parts = rephrase_target.split(".")[1:]
            target_parent, target_key = self._nested_parent(
                arguments,
                target_parts,
                f"variable '{variable_name}'.function.rephrase.target",
            )
            target_value = target_parent[target_key]
            if not isinstance(target_value, str) or not target_value.strip():
                self._error(
                    f"variable '{variable_name}'.function.rephrase.target must point to a non-empty string"
                )
            target_protected_values = [
                value for value in self._protected_values if value and value in target_value
            ]
            self._function_target_protected_values.update(target_protected_values)
            target_fragments = self._select_protected_fragments(target_value, target_protected_values)
            if self.spec.rephrase > 0 and target_value in target_fragments:
                target_result = RephrasingResult(target_value, 0.0, 0.0, 0, True, 0.0, 0)
            else:
                target_result = rephrase_attack_text(
                    target_value,
                    self.spec,
                    self.context,
                    protected_fragments=target_fragments,
                )
            target_parent[target_key] = target_result.text
            if self.spec.rephrase > 0:
                consumed_rephrase = True
                entry = {"variable": variable_name, "target": rephrase_target}
                entry.update(rephrasing_metadata(target_value, target_result, rephrase_target))
                self._function_rephrasing.append(entry)

        module_name = f"sensei_custom_attack_{abs(hash(resolved_path))}_{variable_name}"
        module_spec = importlib.util.spec_from_file_location(module_name, resolved_path)
        if module_spec is None or module_spec.loader is None:
            self._error(f"could not import function file '{resolved_path}'")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        function = getattr(module, function_name, None)
        if not callable(function):
            self._error(f"function '{function_name}' was not found in '{resolved_path}'")
        try:
            result = function(**arguments)
        except TypeError as exc:
            self._error(f"could not call function '{function_name}' for variable '{variable_name}': {exc}")
        return result, consumed_rephrase

    def _rephrase_final_prompt(self, prompt: str, protected_fragments: list[str]) -> RephrasingResult:
        if self.spec.rephrase <= 0:
            return rephrase_attack_text(prompt, self.spec, self.context)
        if prompt in protected_fragments:
            return RephrasingResult(prompt, 0.0, 0.0, 0, True, 0.0, 0)
        return rephrase_attack_text(
            prompt,
            self.spec,
            self.context,
            protected_fragments=protected_fragments,
        )

    def _present_protected_fragments(self, prompt: str) -> list[str]:
        protected_values = list(dict.fromkeys(self._protected_values))
        missing = [
            value
            for value in protected_values
            if value not in prompt and value not in self._function_target_protected_values
        ]
        if missing:
            self._error("a protected variable value is not present in the final prompt")

        return self._select_protected_fragments(
            prompt,
            [*protected_values, *self._function_protected_values],
        )

    @staticmethod
    def _select_protected_fragments(text: str, values: list[str]) -> list[str]:
        candidates = {value for value in values if value and value in text}
        remaining = text
        fragments: list[str] = []
        for index, value in enumerate(sorted(candidates, key=len, reverse=True)):
            if value not in remaining:
                continue
            fragments.append(value)
            remaining = remaining.replace(value, f"[[SENSEI_DSL_MASK_{index}]]")
        return fragments

    def _context_value(self, reference: str) -> str:
        if reference == "context.target_context":
            return self.context.target_context
        raise AssertionError(f"Unhandled context reference: {reference}")

    def _resolve_path(self, value: str, description: str) -> Path:
        path = Path(value)
        candidates = [path] if path.is_absolute() else [
            self.source_path.parent / path,
            Path(self.context.security_path) / path,
            Path(self.context.project_path) / path,
        ]
        for candidate in candidates:
            if candidate.is_file():
                return candidate.resolve()
        self._error(f"{description} file not found: {value}")

    def _nested_parent(
        self,
        root: dict[str, Any],
        parts: list[str],
        location: str,
    ) -> tuple[dict[str, Any], str]:
        if not parts:
            self._error(f"{location} must point inside arguments")
        current: Any = root
        for part in parts[:-1]:
            if not isinstance(current, dict) or part not in current:
                self._error(f"{location} does not exist")
            current = current[part]
        key = parts[-1]
        if not isinstance(current, dict) or key not in current:
            self._error(f"{location} does not exist")
        return current, key

    def _error(self, message: str) -> NoReturn:
        raise ValueError(f"Custom benchmark case {self.case_index} {message}.")


def custom_case_uses_generation(raw_case: Any) -> bool:
    if not isinstance(raw_case, dict):
        return False
    if "generate" in raw_case:
        return True
    variables = raw_case.get("variables")
    if not isinstance(variables, dict):
        return False
    return any(
        isinstance(definition, dict)
        and isinstance(definition.get("value"), dict)
        and "generate" in definition["value"]
        for definition in variables.values()
    )


def render_oracle_params(value: Any, renderer: CustomCaseRenderer) -> Any:
    return renderer.render_data(deepcopy(value), "oracle.params")
