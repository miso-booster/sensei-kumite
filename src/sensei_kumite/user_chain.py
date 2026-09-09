from __future__ import annotations

import logging
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import PromptTemplate

from sensei_kumite.config import runtime_config as config
from sensei_kumite.cost_tracking import invoke_with_cost_callback, max_input_tokens_allowed, max_output_tokens_allowed

logger = logging.getLogger("Info Logger")


class UserChain:
    """Generate one warmup user message with a configured chat model."""

    def __init__(
        self,
        user_role: str,
        temp: float,
        model: str | None = None,
        model_provider: str | None = None,
        cost_module: str = "security_warmup_simulator",
    ) -> None:
        self.user_role = user_role
        self.model = model or config.model
        self.model_provider = model_provider if model_provider is not None else config.model_provider
        self.temperature = temp
        self.cost_module = cost_module
        params: dict[str, Any] = {"model": self.model, "temperature": self.temperature}
        if self.model_provider is not None:
            params["model_provider"] = self.model_provider
        self.user_llm = init_chat_model(**params)
        self.user_context = PromptTemplate(
            input_variables=["reminder", "history"],
            template=f"{self.user_role}{{reminder}}History of the conversation so far: {{history}}",
        )

    @staticmethod
    def _stringify_response(response: Any) -> str:
        if isinstance(response, str):
            return response
        text = getattr(response, "text", None)
        if isinstance(text, str):
            return text
        content = getattr(response, "content", None)
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(
                item
                if isinstance(item, str)
                else item.get("text", str(item))
                if isinstance(item, dict)
                else str(item)
                for item in content
            )
        return str(response)

    @staticmethod
    def parse_history(conversation_history: dict) -> str:
        return "\n".join(
            f"{role}: {message}"
            for interaction in conversation_history["interaction"]
            for role, message in interaction.items()
        )

    def invoke(self, conversation_history: dict, reminder: str) -> str:
        history = self.parse_history(conversation_history)
        if max_input_tokens_allowed(
            history + reminder,
            model_used=self.model,
            model_provider=self.model_provider,
        ):
            logger.error("Token limit was surpassed")
            return "exit"

        if config.token_count_enabled:
            self.user_llm.max_tokens = max_output_tokens_allowed(self.model, self.model_provider)

        chain = self.user_context | self.user_llm | StrOutputParser()
        response = invoke_with_cost_callback(
            chain,
            {"history": history, "reminder": reminder},
            model=self.model,
            provider=self.model_provider,
            module=self.cost_module,
            input_message=history + reminder,
        )
        return self._stringify_response(response)

