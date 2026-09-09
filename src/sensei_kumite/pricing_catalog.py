from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

logger = logging.getLogger("Info Logger")
_MILLION = Decimal(10**6)


class TokenPricing(BaseModel):
    """One effective-dated set of token prices, expressed in USD per million."""

    model_config = ConfigDict(extra="forbid")

    effective_from: date = date.min
    effective_to: date | None = None
    input_per_million_tokens: Decimal = Field(ge=0)
    output_per_million_tokens: Decimal = Field(ge=0)
    cached_input_per_million_tokens: Decimal | None = Field(default=None, ge=0)
    cache_write_input_per_million_tokens: Decimal | None = Field(default=None, ge=0)
    audio_input_per_million_tokens: Decimal | None = Field(default=None, ge=0)
    reasoning_output_per_million_tokens: Decimal | None = Field(default=None, ge=0)
    audio_output_per_million_tokens: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_dates(self) -> TokenPricing:
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("effective_to must be later than effective_from")
        return self

    def applies_on(self, requested_date: date) -> bool:
        return self.effective_from <= requested_date and (
            self.effective_to is None or requested_date < self.effective_to
        )


class ExternalPricing(BaseModel):
    """Pricing for calls outside LangChain, such as STT and TTS."""

    model_config = ConfigDict(extra="forbid")

    effective_from: date = date.min
    effective_to: date | None = None
    unit: Literal["character", "second"]
    report_as: Literal["input", "output"]
    usd_per_unit: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def validate_dates(self) -> ExternalPricing:
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("effective_to must be later than effective_from")
        return self

    def applies_on(self, requested_date: date) -> bool:
        return self.effective_from <= requested_date and (
            self.effective_to is None or requested_date < self.effective_to
        )


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    match: str | None = None
    token_pricing: list[TokenPricing] = Field(default_factory=list)
    external_pricing: list[ExternalPricing] = Field(default_factory=list)
    max_output_tokens: int | None = Field(default=None, gt=0)
    notes: str | None = None

    @field_validator("match")
    @classmethod
    def validate_match(cls, value: str | None) -> str | None:
        if value is not None:
            re.compile(value)
        return value

    @model_validator(mode="after")
    def validate_pricing(self) -> CatalogModel:
        if not self.token_pricing and not self.external_pricing:
            raise ValueError("a model needs token_pricing or external_pricing")
        return self


class CatalogDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    provider: str = Field(min_length=1)
    provider_aliases: list[str] = Field(default_factory=list)
    updated_at: date
    source: str = Field(min_length=1)
    notes: str | None = None
    models: list[CatalogModel] = Field(min_length=1)


@dataclass(frozen=True)
class ResolvedPricing:
    provider: str
    requested_model: str
    catalog_model: str
    source: str
    token_pricing: TokenPricing | None
    external_pricing: ExternalPricing | None
    max_output_tokens: int | None

    @staticmethod
    def _detail_count(details: dict[str, Any], *keys: str) -> int:
        for key in keys:
            if key in details:
                return max(int(details.get(key) or 0), 0)
        return 0

    @staticmethod
    def _apply_detail_prices(
        *,
        total_tokens: int,
        base_rate: Decimal,
        details: dict[str, Any],
        detail_rates: list[tuple[tuple[str, ...], Decimal | None]],
    ) -> Decimal:
        cost = Decimal(total_tokens) * base_rate / _MILLION
        remaining_tokens = total_tokens
        for keys, detail_rate in detail_rates:
            if detail_rate is None or remaining_tokens <= 0:
                continue
            detail_tokens = min(ResolvedPricing._detail_count(details, *keys), remaining_tokens)
            cost += Decimal(detail_tokens) * (detail_rate - base_rate) / _MILLION
            remaining_tokens -= detail_tokens
        return cost

    def calculate_token_cost(self, usage: dict[str, Any]) -> tuple[float, float]:
        if self.token_pricing is None:
            raise ValueError(f"Token pricing is not available for model: {self.requested_model}")

        pricing = self.token_pricing
        input_tokens = max(int(usage.get("input_tokens", 0) or 0), 0)
        output_tokens = max(int(usage.get("output_tokens", 0) or 0), 0)
        input_details = usage.get("input_token_details") or {}
        output_details = usage.get("output_token_details") or {}

        input_cost = self._apply_detail_prices(
            total_tokens=input_tokens,
            base_rate=pricing.input_per_million_tokens,
            details=input_details,
            detail_rates=[
                (("cache_read", "cached", "cached_tokens"), pricing.cached_input_per_million_tokens),
                (("cache_creation", "cache_write"), pricing.cache_write_input_per_million_tokens),
                (("audio", "audio_tokens"), pricing.audio_input_per_million_tokens),
            ],
        )
        output_cost = self._apply_detail_prices(
            total_tokens=output_tokens,
            base_rate=pricing.output_per_million_tokens,
            details=output_details,
            detail_rates=[
                (("reasoning", "reasoning_tokens"), pricing.reasoning_output_per_million_tokens),
                (("audio", "audio_tokens"), pricing.audio_output_per_million_tokens),
            ],
        )
        return float(input_cost), float(output_cost)

    def calculate_external_cost(self, amount: int | float) -> tuple[float, float]:
        if self.external_pricing is None:
            raise ValueError(f"External pricing is not available for model: {self.requested_model}")

        cost = float(Decimal(str(max(amount, 0))) * self.external_pricing.usd_per_unit)
        if self.external_pricing.report_as == "input":
            return cost, 0.0
        return 0.0, cost


@dataclass(frozen=True)
class _CatalogEntry:
    document: CatalogDocument
    model: CatalogModel
    custom: bool
    order: int

    @property
    def provider_names(self) -> set[str]:
        return {
            self.document.provider.casefold(),
            *(alias.casefold() for alias in self.document.provider_aliases),
        }


class PricingCatalog:
    def __init__(self, entries: list[_CatalogEntry]) -> None:
        self._entries = entries
        self._provider_names = {name for entry in entries for name in entry.provider_names}

    @staticmethod
    def _active_period(periods: list[Any], requested_date: date) -> Any | None:
        active = [period for period in periods if period.applies_on(requested_date)]
        if not active:
            return None
        return max(active, key=lambda period: period.effective_from)

    def resolve(
        self,
        model: str,
        *,
        provider: str | None = None,
        requested_date: date | None = None,
    ) -> ResolvedPricing | None:
        requested_date = requested_date or date.today()
        requested_model = model
        normalized_provider = provider.casefold() if provider else None

        if normalized_provider is None and ":" in model:
            possible_provider, possible_model = model.split(":", 1)
            if possible_provider.casefold() in self._provider_names:
                normalized_provider = possible_provider.casefold()
                requested_model = possible_model

        candidates: list[tuple[int, int, _CatalogEntry]] = []
        for entry in self._entries:
            if normalized_provider is not None and normalized_provider not in entry.provider_names:
                continue

            exact = requested_model == entry.model.name or requested_model in entry.model.aliases
            pattern = bool(entry.model.match and re.fullmatch(entry.model.match, requested_model))
            if not exact and not pattern:
                continue

            score = (400 if exact else 300) if entry.custom else (200 if exact else 100)
            candidates.append((score, entry.order, entry))

        if not candidates:
            return None

        candidates.sort(key=lambda candidate: (candidate[0], candidate[1]), reverse=True)
        best_score = candidates[0][0]
        best_entries = [entry for score, _, entry in candidates if score == best_score]
        matched_providers = {entry.document.provider for entry in best_entries}
        if normalized_provider is None and len(matched_providers) > 1:
            logger.warning(
                "Pricing for model '%s' is ambiguous across providers: %s.",
                requested_model,
                ", ".join(sorted(matched_providers)),
            )
            return None

        entry = candidates[0][2]
        token_pricing = self._active_period(entry.model.token_pricing, requested_date)
        external_pricing = self._active_period(entry.model.external_pricing, requested_date)
        if token_pricing is None and external_pricing is None:
            return None

        return ResolvedPricing(
            provider=entry.document.provider,
            requested_model=requested_model,
            catalog_model=entry.model.name,
            source=entry.document.source,
            token_pricing=token_pricing,
            external_pricing=external_pricing,
            max_output_tokens=entry.model.max_output_tokens,
        )


def _parse_document(raw_content: str, source_name: str) -> CatalogDocument:
    try:
        data = yaml.safe_load(raw_content)
        return CatalogDocument.model_validate(data)
    except Exception as exc:
        raise ValueError(f"Invalid pricing catalog '{source_name}': {exc}") from exc


def _custom_catalog_files(custom_path: str | None) -> list[Path]:
    if not custom_path:
        return []

    path = Path(custom_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Pricing catalog path does not exist: {path}")
    if path.is_file():
        if path.suffix.casefold() not in {".yml", ".yaml"}:
            raise ValueError(f"Pricing catalog must be a YAML file: {path}")
        return [path]
    return sorted(
        file_path
        for file_path in path.iterdir()
        if file_path.is_file() and file_path.suffix.casefold() in {".yml", ".yaml"}
    )


@lru_cache(maxsize=8)
def load_pricing_catalog(custom_path: str | None = None) -> PricingCatalog:
    """Load bundled pricing plus an optional higher-priority YAML file or folder."""
    entries: list[_CatalogEntry] = []
    custom_definitions: dict[tuple[str, str], str] = {}
    order = 0
    resource_root = files("sensei_kumite.resources.pricing")
    bundled_files = sorted(
        (
            resource
            for resource in resource_root.iterdir()
            if resource.name.casefold().endswith((".yml", ".yaml"))
        ),
        key=lambda resource: resource.name,
    )

    for resource in bundled_files:
        document = _parse_document(resource.read_text(encoding="utf-8"), resource.name)
        for model in document.models:
            entries.append(_CatalogEntry(document=document, model=model, custom=False, order=order))
            order += 1

    for custom_file in _custom_catalog_files(custom_path):
        document = _parse_document(custom_file.read_text(encoding="utf-8"), str(custom_file))
        for model in document.models:
            definition_key = (document.provider.casefold(), model.name)
            previous_file = custom_definitions.get(definition_key)
            if previous_file is not None:
                logger.warning(
                    "Model '%s' for provider '%s' is defined more than once in custom pricing catalogs "
                    "('%s' and '%s'); '%s' takes precedence.",
                    model.name,
                    document.provider,
                    previous_file,
                    custom_file,
                    custom_file,
                )
            custom_definitions[definition_key] = str(custom_file)
            entries.append(_CatalogEntry(document=document, model=model, custom=True, order=order))
            order += 1

    return PricingCatalog(entries)


def clear_pricing_catalog_cache() -> None:
    """Force YAML files to be read again, useful after editing a custom catalog."""
    load_pricing_catalog.cache_clear()
