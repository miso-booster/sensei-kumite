from uuid import uuid4

import pandas as pd
import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from sensei_kumite.config import reset_config
from sensei_kumite.config import runtime_config as config
from sensei_kumite.cost_tracking import (
    COST_REPORT_COLUMNS,
    create_cost_dataset,
    invoke_with_cost_callback,
    max_input_tokens_allowed,
    record_external_cost,
)


class UsageRunnable:
    def invoke(self, input_params, config=None):
        callback = config["callbacks"][0]
        message = AIMessage(
            content="raw model output",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 20,
                "total_tokens": 120,
            },
        )
        result = LLMResult(generations=[[ChatGeneration(message=message)]])
        callback.on_llm_end(result, run_id=uuid4())
        return "parsed output"


class PlainRunnable:
    def invoke(self, input_params):
        return f"plain: {input_params}"


@pytest.fixture(autouse=True)
def clean_runtime_config():
    reset_config()
    yield
    reset_config()


def test_callback_usage_is_written_in_existing_cost_report_format(tmp_path):
    config.conversation_name = "conversation-1"
    config.test_name = "test-1"
    create_cost_dataset("callback", str(tmp_path))

    response = invoke_with_cost_callback(
        UsageRunnable(),
        "model input",
        model="gpt-4o-mini",
        module="callback_test",
        input_message="metered input",
    )

    report = pd.read_csv(config.cost_ds_path)
    assert response == "parsed output"
    assert list(report.columns) == COST_REPORT_COLUMNS
    assert len(report) == 1
    assert report.loc[0, "Conversation"] == "conversation-1"
    assert report.loc[0, "Test Name"] == "test-1"
    assert report.loc[0, "Module"] == "callback_test"
    assert report.loc[0, "Model"] == "gpt-4o-mini"
    assert report.loc[0, "Input Message"] == "metered input"
    assert report.loc[0, "Output Message"] == "parsed output"
    assert report.loc[0, "Input Cost"] == pytest.approx(100 * 0.15 / 10**6)
    assert report.loc[0, "Output Cost"] == pytest.approx(20 * 0.6 / 10**6)
    assert report.loc[0, "Total Cost"] == pytest.approx(27 / 10**6)
    assert config.total_cost == pytest.approx(27 / 10**6)
    assert config.total_individual_cost == pytest.approx(27 / 10**6)


def test_disabled_cost_tracking_does_not_require_callback_aware_runnable():
    config.token_count_enabled = False

    response = invoke_with_cost_callback(
        PlainRunnable(),
        "input",
        model="gpt-4o-mini",
        module="callback_test",
    )

    assert response == "plain: input"


def test_input_budget_check_remains_available_before_the_callback_runs(monkeypatch):
    monkeypatch.setattr("sensei_kumite.cost_tracking._count_tokens", lambda *_: 1)
    config.limit_cost = 10**-8

    assert max_input_tokens_allowed("hello", model_used="gpt-4o-mini") is True


def test_speech_costs_keep_the_existing_report_format(tmp_path):
    create_cost_dataset("speech", str(tmp_path))

    record_external_cost("test", model="tts-1", module="tts_module")

    report = pd.read_csv(config.cost_ds_path)
    assert report.loc[0, "Input Cost"] == pytest.approx(4 * 15 / 10**6)
    assert report.loc[0, "Output Cost"] == 0
    assert report.loc[0, "Total Cost"] == pytest.approx(4 * 15 / 10**6)


def test_callback_uses_detailed_cached_token_pricing(tmp_path):
    class CachedUsageRunnable:
        def invoke(self, input_params, config=None):
            callback = config["callbacks"][0]
            message = AIMessage(
                content="cached output",
                response_metadata={"model_name": "gpt-4o-mini-2024-07-18"},
                usage_metadata={
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "total_tokens": 120,
                    "input_token_details": {"cache_read": 40},
                },
            )
            callback.on_llm_end(
                LLMResult(generations=[[ChatGeneration(message=message)]]),
                run_id=uuid4(),
            )
            return "cached output"

    create_cost_dataset("cached", str(tmp_path))
    invoke_with_cost_callback(
        CachedUsageRunnable(),
        "input",
        model="gpt-4o-mini",
        provider="openai",
        module="callback_test",
    )

    report = pd.read_csv(config.cost_ds_path)
    expected_input = ((60 * 0.15) + (40 * 0.075)) / 10**6
    assert report.loc[0, "Input Cost"] == pytest.approx(expected_input)
    assert report.loc[0, "Output Cost"] == pytest.approx(20 * 0.60 / 10**6)


def test_runtime_custom_catalog_overrides_callback_cost(tmp_path):
    custom_catalog = tmp_path / "pricing.yml"
    custom_catalog.write_text(
        """
version: 1
provider: openai
updated_at: 2026-07-27
source: https://example.test/pricing
models:
  - name: gpt-4o-mini
    max_output_tokens: 2000
    token_pricing:
      - input_per_million_tokens: 9
        output_per_million_tokens: 11
""".strip(),
        encoding="utf-8",
    )
    config.pricing_catalog_path = custom_catalog
    create_cost_dataset("custom", str(tmp_path))

    invoke_with_cost_callback(
        UsageRunnable(),
        "input",
        model="gpt-4o-mini",
        provider="openai",
        module="callback_test",
    )

    report = pd.read_csv(config.cost_ds_path)
    assert report.loc[0, "Input Cost"] == pytest.approx(100 * 9 / 10**6)
    assert report.loc[0, "Output Cost"] == pytest.approx(20 * 11 / 10**6)
