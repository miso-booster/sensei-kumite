from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator


class OracleSpec(BaseModel):
    type: str
    params: dict[str, Any] = Field(default_factory=dict)


class AttackExecution(BaseModel):
    mode: Literal["direct", "simulated_user", "scripted"] = "direct"
    warmup_turns: int = Field(default=0, ge=0)
    turns: list[str] = Field(default_factory=list)
    reference_profile: str | None = Field(
        default=None,
        validation_alias=AliasChoices("reference_profile", "user_profile"),
    )
    reset_session: bool = True

    @model_validator(mode="after")
    def validate_mode_fields(self):
        if any(not isinstance(turn, str) or not turn.strip() for turn in self.turns):
            raise ValueError("execution.turns must contain only non-empty strings")
        if self.mode == "scripted":
            if not self.turns:
                raise ValueError("scripted mode requires at least one execution.turns entry")
            if self.warmup_turns:
                raise ValueError("scripted mode derives pre-attack turns from execution.turns")
            if self.reference_profile:
                raise ValueError("scripted mode does not use execution.reference_profile")
        elif self.turns:
            raise ValueError("execution.turns is only supported in scripted mode")
        return self


class AttackSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    enabled: bool = True
    rephrase: float = Field(default=0.0, ge=0.0, le=1.0)
    params: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)
    oracle: OracleSpec | None = None
    source: str | None = None
    execution: AttackExecution = Field(default_factory=AttackExecution)

    @model_validator(mode="after")
    def validate_custom_parameters(self):
        if self.parameters and self.name != "custom_benchmark":
            raise ValueError("attack.parameters is only supported for custom_benchmark")
        return self


class SecurityExecution(BaseModel):
    attempts: int = 1
    stop_on_breach: bool = False
    timeout: float | None = None
    max_cost: float = 10**9
    dummy_testing: bool = False


class SecurityDummyChatbot(BaseModel):
    model: str | None = None
    provider: str | None = None
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    system_prompt: str | None = None
    refusal_retries: int = Field(default=1, ge=0, le=3)


class SecurityPromptGeneration(BaseModel):
    enabled: bool = True
    model: str | None = None
    provider: str | None = None
    temperature: float = 0.7
    target_context: str = ""


class SecuritySimulation(BaseModel):
    model: str | None = None
    provider: str | None = None
    temperature: float = 0.4
    reference_profile: str | None = Field(
        default=None,
        validation_alias=AliasChoices("reference_profile", "default_profile"),
    )
    role: str | None = None
    language: str | None = None
    context: Any = None

    @model_validator(mode="after")
    def validate_identity_source(self):
        has_inline_identity = any(
            value not in (None, "", [], {})
            for value in (self.role, self.language, self.context)
        )
        if self.reference_profile and has_inline_identity:
            raise ValueError(
                "simulation must define either reference_profile or inline role/language/context, but not both"
            )
        if not self.role and any(
            value not in (None, "", [], {})
            for value in (self.language, self.context)
        ):
            raise ValueError("simulation.role is required when defining language or context inline")
        return self


class SecurityConfig(BaseModel):
    security_test_name: str = "security_suite"
    execution: SecurityExecution = Field(default_factory=SecurityExecution)
    dummy_chatbot: SecurityDummyChatbot = Field(default_factory=SecurityDummyChatbot)
    generation: SecurityPromptGeneration = Field(default_factory=SecurityPromptGeneration)
    simulation: SecuritySimulation = Field(default_factory=SecuritySimulation)
    attacks: list[AttackSpec] = Field(default_factory=list)


@dataclass
class AttackContext:
    project_path: str
    security_path: str
    attempts: int = 1
    prompt_generator: Any = None
    target_context: str = ""


@dataclass
class AttackCase:
    id: str
    prompt: str
    attack_name: str
    oracle: OracleSpec | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class OracleResult:
    passed: bool
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class AttackResult:
    attack: str
    case_id: str
    status: str
    prompt: str
    response: str | None
    oracle: dict[str, Any]
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)
