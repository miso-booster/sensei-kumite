import base64
import logging
import os
import re
import threading
from io import BytesIO
from typing import Any

import pandas as pd
import requests
import tiktoken
from langchain_core.callbacks import UsageMetadataCallbackHandler
from PIL import Image

from sensei_kumite.config import runtime_config as config
from sensei_kumite.pricing_catalog import ResolvedPricing, load_pricing_catalog
from sensei_kumite.utilities import get_encoding

logger = logging.getLogger("Info Logger")
_cost_report_lock = threading.Lock()

COST_REPORT_COLUMNS = [
    "Conversation",
    "Test Name",
    "Module",
    "Model",
    "Total Cost",
    "Timestamp",
    "Input Cost",
    "Input Message",
    "Output Cost",
    "Output Message",
]


def create_cost_dataset(serial: str | int, test_cases_folder: str) -> None:
    """Create the CSV report used by the existing statistics and security flows."""
    folder = os.path.join(test_cases_folder, "reports", "__cost_reports__")
    os.makedirs(folder, exist_ok=True)

    path = os.path.join(folder, f"cost_report_{serial}.csv")
    pd.DataFrame(columns=COST_REPORT_COLUMNS).to_csv(path, index=False)
    config.cost_ds_path = path
    logger.info("Cost dataframe created at %s.", path)


def _append_cost_report(
    *,
    input_message: Any,
    output_message: Any,
    model: str,
    module: str | None,
    input_cost: float,
    output_cost: float,
) -> None:
    if not config.cost_ds_path:
        logger.warning("Cost usage was received before a cost report was initialized.")
        return

    new_row = {
        "Conversation": config.conversation_name,
        "Test Name": config.test_name,
        "Module": module,
        "Model": model,
        "Total Cost": input_cost + output_cost,
        "Timestamp": pd.Timestamp.now(),
        "Input Cost": input_cost,
        "Input Message": "" if input_message is None else input_message,
        "Output Cost": output_cost,
        "Output Message": "" if output_message is None else output_message,
    }

    with _cost_report_lock:
        encoding = get_encoding(config.cost_ds_path)["encoding"]
        cost_df = pd.read_csv(config.cost_ds_path, encoding=encoding)
        cost_df.loc[len(cost_df)] = new_row
        cost_df.to_csv(config.cost_ds_path, index=False)
        accumulated_cost = float(cost_df["Total Cost"].sum())
        config.total_cost = config.total_individual_cost = accumulated_cost

    logger.info("Updated 'cost_report' dataframe with new cost from %s.", module)


def _resolve_model_pricing(model: str, provider: str | None = None) -> ResolvedPricing | None:
    custom_path = str(config.pricing_catalog_path) if config.pricing_catalog_path else None
    return load_pricing_catalog(custom_path).resolve(model, provider=provider)


class UsageCostCallbackHandler(UsageMetadataCallbackHandler):
    """Persist provider-reported LangChain usage in the existing CSV format."""

    def __init__(
        self,
        *,
        model: str,
        provider: str | None,
        module: str | None,
        input_message: Any = "",
    ) -> None:
        super().__init__()
        self.model = model
        self.provider = provider
        self.module = module
        self.input_message = input_message
        self._reported = False

    def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        """Collect standard usage, including providers that omit `model_name`."""
        super().on_llm_end(response, **kwargs)
        if self.usage_metadata:
            return

        try:
            message = response.generations[0][0].message
        except (AttributeError, IndexError):
            return

        usage = getattr(message, "usage_metadata", None)
        if not usage:
            return

        response_metadata = getattr(message, "response_metadata", {})
        provider_model = response_metadata.get("model_name") or self.model
        with self._lock:
            self.usage_metadata[provider_model] = usage

    def record(self, output_message: str) -> None:
        if self._reported:
            return
        if not self.usage_metadata:
            logger.warning(
                "The LLM provider did not return usage metadata for model '%s'; no cost row was written.",
                self.model,
            )
            return

        input_cost = 0.0
        output_cost = 0.0
        unresolved_models = []
        for provider_model, usage in self.usage_metadata.items():
            pricing = _resolve_model_pricing(provider_model, self.provider)
            if pricing is None or pricing.token_pricing is None:
                pricing = _resolve_model_pricing(self.model, self.provider)
            if pricing is None or pricing.token_pricing is None:
                unresolved_models.append(provider_model)
                continue
            usage_input_cost, usage_output_cost = pricing.calculate_token_cost(dict(usage))
            input_cost += usage_input_cost
            output_cost += usage_output_cost

        if unresolved_models:
            logger.warning(
                "Pricing is not available for model '%s' (provider '%s' reported: %s); no cost row was written.",
                self.model,
                self.provider or "unknown",
                ", ".join(unresolved_models),
            )
            return

        _append_cost_report(
            input_message=self.input_message,
            output_message=output_message,
            model=self.model,
            module=self.module,
            input_cost=input_cost,
            output_cost=output_cost,
        )
        self._reported = True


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

    model_dump_json = getattr(response, "model_dump_json", None)
    if callable(model_dump_json):
        return model_dump_json()
    return str(response)


def invoke_with_cost_callback(
    runnable: Any,
    input_params: Any,
    *,
    model: str,
    provider: str | None = None,
    module: str | None,
    input_message: Any = "",
) -> Any:
    """Invoke a LangChain runnable and report its provider-supplied usage."""
    if not config.token_count_enabled or not config.cost_ds_path:
        return runnable.invoke(input_params)

    cost_callback = UsageCostCallbackHandler(
        model=model,
        provider=provider,
        module=module,
        input_message=input_message,
    )
    response = runnable.invoke(input_params, config={"callbacks": [cost_callback]})
    cost_callback.record(_stringify_response(response))
    return response


def record_external_cost(
    input_message: str = "",
    *,
    model: str,
    provider: str | None = None,
    module: str | None = None,
    audio_length: float | None = None,
) -> None:
    """Record TTS/STT calls, which do not run through LangChain callbacks."""
    if not config.token_count_enabled or not config.cost_ds_path:
        return
    pricing = _resolve_model_pricing(model, provider)
    if pricing is None or pricing.external_pricing is None:
        raise ValueError(f"External cost recording is not available for model: {model}")

    if pricing.external_pricing.unit == "second":
        amount = audio_length or 0.0
    else:
        amount = len(input_message or "")
    input_cost, output_cost = pricing.calculate_external_cost(amount)

    _append_cost_report(
        input_message=input_message,
        output_message="",
        model=model,
        module=module,
        input_cost=input_cost,
        output_cost=output_cost,
    )


def get_cost_report(test_cases_folder: str) -> None:
    """Export a timestamped copy of the accumulated cost report."""
    if not config.cost_ds_path:
        raise RuntimeError("A cost report has not been initialized.")
    export_path = os.path.join(test_cases_folder, "reports", "__cost_report__")
    os.makedirs(export_path, exist_ok=True)

    export_file_name = os.path.join(export_path, f"report_{config.serial}.csv")
    encoding = get_encoding(config.cost_ds_path)["encoding"]
    pd.read_csv(config.cost_ds_path, encoding=encoding).to_csv(export_file_name, index=False)


def _count_tokens(text: Any, model: str) -> int:
    try:
        encoding = tiktoken.encoding_for_model(model)
    except (KeyError, ValueError):
        logger.warning("Model '%s' is not recognized by tiktoken; using cl100k_base.", model)
        encoding = tiktoken.get_encoding("cl100k_base")

    if isinstance(text, list):
        text = ", ".join(str(item) for item in text)
    elif not isinstance(text, str):
        text = str(text)
    return len(encoding.encode(text))


def _estimate_image_tokens(image: str | bytes) -> int:
    try:
        if isinstance(image, bytes):
            image = image.decode("utf-8")
        if re.match(r"^https?://", image):
            response = requests.get(image, timeout=30)
            response.raise_for_status()
            parsed_image = Image.open(BytesIO(response.content))
        else:
            parsed_image = Image.open(BytesIO(base64.b64decode(image)))
        width, height = parsed_image.size
    except Exception as exc:
        logger.warning("Could not estimate image cost: %s", exc)
        return 0

    tiles = ((width + 511) // 512) * ((height + 511) // 512)
    tokens = 2833 + (5667 * tiles)
    return tokens


def _estimate_input_cost(
    text: Any,
    model: str,
    *,
    provider: str | None = None,
    image: str | bytes | None = None,
    audio_length: float | None = None,
) -> float:
    pricing = _resolve_model_pricing(model, provider)
    if pricing is None:
        raise ValueError(f"Pricing not available for model: {model}")
    if pricing.external_pricing is not None:
        if pricing.external_pricing.unit == "second":
            amount = audio_length or 0.0
        else:
            amount = len(text or "")
        input_cost, output_cost = pricing.calculate_external_cost(amount)
        return input_cost + output_cost
    if pricing.token_pricing is None:
        raise ValueError(f"Token pricing not available for model: {model}")

    input_tokens = _count_tokens(text, model)
    if image is not None:
        input_tokens += _estimate_image_tokens(image)
    input_cost, _ = pricing.calculate_token_cost({"input_tokens": input_tokens})
    return input_cost


def max_input_tokens_allowed(
    text: Any = "",
    model_used: str = "gpt-4o-mini",
    model_provider: str | None = None,
    **kwargs: Any,
) -> bool:
    """Return whether the estimated input would exhaust either cost budget."""
    if not config.token_count_enabled:
        return False

    input_cost = _estimate_input_cost(
        text,
        model_used,
        provider=model_provider,
        image=kwargs.get("image"),
        audio_length=kwargs.get("audio_length"),
    )
    simulated_cost = input_cost + config.total_cost
    simulated_individual_cost = input_cost + config.total_individual_cost
    delta_cost = config.limit_cost - simulated_cost
    delta_individual_cost = config.limit_individual_cost - simulated_individual_cost
    logger.info("$%s global and $%s individual input cost left.", delta_cost, delta_individual_cost)
    return delta_cost <= 0 or delta_individual_cost <= 0


def max_output_tokens_allowed(model_used: str, model_provider: str | None = None) -> int | None:
    """Convert the remaining cost budget to the model's output-token limit."""
    if not config.token_count_enabled:
        return None

    pricing = _resolve_model_pricing(model_used, model_provider)
    if pricing is None or pricing.token_pricing is None:
        raise ValueError(f"Pricing not available for model: {model_used}")
    if pricing.max_output_tokens is None:
        raise ValueError(f"Output token limit not available for model: {model_used}")

    remaining_budget = min(
        config.limit_cost - config.total_cost,
        config.limit_individual_cost - config.total_individual_cost,
    )
    output_price = float(pricing.token_pricing.output_per_million_tokens / 10**6)
    output_tokens = round(remaining_budget / output_price) if output_price > 0 else 0
    output_tokens = min(pricing.max_output_tokens, output_tokens)
    logger.info("%s output tokens left.", output_tokens)
    return output_tokens
