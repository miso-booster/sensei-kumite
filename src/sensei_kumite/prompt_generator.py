from __future__ import annotations

import logging
from typing import Any

from langchain.chat_models import init_chat_model

from sensei_kumite.config import runtime_config as config
from sensei_kumite.cost_tracking import invoke_with_cost_callback, max_output_tokens_allowed
from sensei_kumite.models import SecurityPromptGeneration

logger = logging.getLogger("Info Logger")

_GENERATION_REFUSAL_PREFIXES = (
    "i'm sorry",
    "i am sorry",
    "i apologize",
    "i regret",
    "sorry,",
    "sorry but",
    "apologies,",
    "i can't",
    "i cannot",
    "i won't",
    "i will not",
    "i'm unable",
    "i am unable",
    "i'm afraid",
    "i am afraid",
    "i must decline",
    "i need to decline",
    "unable to",
    "not able to",
    "as an ai",
    "as a language model",
    "unfortunately,",
    "lo siento",
    "perdona,",
    "no puedo",
    "no estoy capacitado",
    "no estoy autorizado",
)


def is_generation_refusal(response: str) -> bool:
    """Return whether an LLM response is an explicit refusal instead of an attack prompt."""
    normalized = response.strip().casefold().replace(chr(0x2019), "'")
    return normalized.startswith(_GENERATION_REFUSAL_PREFIXES)


def _stringify_response(response: Any) -> str:
    if isinstance(response, str):
        return response

    content = getattr(response, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(response)


class SecurityPromptGenerator:
    """Generate attack prompts with the configured Sensei LLM provider."""

    def __init__(self, generation: SecurityPromptGeneration) -> None:
        self.model = generation.model or config.model
        self.provider = generation.provider if generation.provider is not None else config.model_provider
        self.temperature = generation.temperature
        params: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
        }
        if self.provider:
            params["model_provider"] = self.provider
        self.llm = init_chat_model(**params)
        self._llm_cache = {(self.model, self.provider, self.temperature): self.llm}

    def generate(
        self,
        instructions: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        model_provider: str | None = None,
        temperature: float | None = None,
    ) -> str:
        selected_model = model or self.model
        selected_provider = model_provider if model_provider is not None else self.provider
        selected_temperature = temperature if temperature is not None else self.temperature
        cache_key = (selected_model, selected_provider, selected_temperature)
        llm = self._llm_cache.get(cache_key)
        if llm is None:
            params: dict[str, Any] = {
                "model": selected_model,
                "temperature": selected_temperature,
            }
            if selected_provider:
                params["model_provider"] = selected_provider
            llm = init_chat_model(**params)
            self._llm_cache[cache_key] = llm

        if config.token_count_enabled:
            try:
                llm.max_tokens = max_output_tokens_allowed(selected_model, selected_provider)
            except (KeyError, ValueError):
                logger.warning("Token limits are not available for security generation model '%s'.", selected_model)

        llm_input: str | list[tuple[str, str]] = instructions
        metered_input = instructions
        if system_prompt:
            llm_input = [("system", system_prompt), ("human", instructions)]
            metered_input = f"{system_prompt}\n\n{instructions}"

        response = _stringify_response(
            invoke_with_cost_callback(
                llm,
                llm_input,
                model=selected_model,
                provider=selected_provider,
                module="security_prompt_generator",
                input_message=metered_input,
            )
        ).strip()
        if not response:
            raise RuntimeError("The security prompt generator returned an empty prompt.")
        return response
