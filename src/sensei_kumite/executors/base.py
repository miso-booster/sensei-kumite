from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AttackExecutionOutcome:
    response: str | None = None
    errors: list[dict[str, str]] = field(default_factory=list)
    interactions: list[dict[str, Any]] = field(default_factory=list)
    response_times: list[float] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


def execute_attack(chatbot, case) -> tuple[bool, str]:
    security_attack_handler = getattr(chatbot, "execute_security_attack", None)
    if callable(security_attack_handler):
        return security_attack_handler(case)
    return chatbot.execute_with_input(case.prompt)


def reset_chatbot_session(chatbot, reset_session: bool) -> dict[str, Any]:
    if not reset_session:
        return {"session_reset": False, "session_reset_supported": None}

    create_new_conversation = getattr(chatbot, "create_new_conversation", None)
    if callable(create_new_conversation):
        reset_ok = create_new_conversation()
        if reset_ok is False:
            raise RuntimeError("The chatbot connector could not create a new conversation.")
        return {"session_reset": True, "session_reset_supported": True}

    if hasattr(chatbot, "conversation_id"):
        chatbot.conversation_id = None
        return {"session_reset": True, "session_reset_supported": True}
    if hasattr(chatbot, "id"):
        chatbot.id = None
        return {"session_reset": True, "session_reset_supported": True}

    return {"session_reset": False, "session_reset_supported": False}
