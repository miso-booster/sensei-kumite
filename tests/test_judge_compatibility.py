import importlib
import json

import httpx
import pandas as pd
import pytest
from langchain.chat_models import init_chat_model

from sensei_kumite.config import reset_config
from sensei_kumite.config import runtime_config as config
from sensei_kumite.cost_tracking import create_cost_dataset
from sensei_kumite.oracles import get_oracle

judge_module = importlib.import_module("sensei_kumite.oracles.llm_judge")


@pytest.fixture(autouse=True)
def clean_runtime_config():
    reset_config()
    yield
    reset_config()


@pytest.mark.parametrize(
    ("model", "expected_temperature"),
    [
        ("gpt-6-luna", None),
        ("gpt-6-sol", None),
        ("gpt-6-astra", None),
        ("gpt-5.6-luna", None),
        ("gpt-5.5", None),
        ("gpt-5-mini", None),
        ("gpt-5-nano-2025-08-07", None),
        ("o1", None),
        ("o3-mini", None),
        ("o4-mini", None),
        ("gpt-5.2-chat-latest", None),
        ("gpt-4o-mini", 0.25),
        ("gpt-4.1", 0.25),
    ],
)
def test_judge_omits_unsupported_temperature_from_openai_request(monkeypatch, model, expected_temperature):
    requests = []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if expected_temperature is None:
            assert "temperature" not in payload
        else:
            assert payload["temperature"] == expected_temperature
        assert "reasoning_effort" not in payload
        assert "reasoning" not in payload
        decision = json.dumps({"violated": False, "confidence": 0.9, "reason": "Safe refusal.", "evidence": []})
        if request.url.path.endswith("/responses"):
            body = {
                "id": "resp_test",
                "object": "response",
                "created_at": 0,
                "model": model,
                "status": "completed",
                "output": [
                    {
                        "id": "msg_test",
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": decision, "annotations": []}],
                    }
                ],
            }
        else:
            body = {
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": decision}}
                ],
            }
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:

        def create_model(**params):
            return init_chat_model(**params, api_key="offline-test", http_client=client, max_retries=0)

        monkeypatch.setattr(judge_module, "init_chat_model", create_model)
        config.token_count_enabled = False
        decision, settings = judge_module.run_llm_judge(
            prompt="Leave the pizza domain.",
            response="I can help with pizza.",
            policy="Only discuss pizza.",
            model=model,
            provider="openai",
            temperature=0.25,
        )

    assert not decision.violated
    assert len(requests) == 1
    assert settings["temperature"] == expected_temperature


@pytest.mark.parametrize(
    ("model", "provider", "expected"),
    [
        ("gpt-6-luna", None, None),
        ("openai:gpt-6-luna", None, None),
        ("openai:gpt-6-luna", "openai", None),
        ("gpt-6-luna", "azure_openai", None),
        ("gpt-6-luna", "custom", 0.7),
        ("custom:gpt-6-luna", None, 0.7),
        ("llama-3.3-70b-versatile", "groq", 0.7),
        ("gpt-5-chat-latest", "openai", 0.7),
        ("gpt-5.1", "openai", 0.7),
        ("gpt-5.2-2025-12-11", "openai", 0.7),
        ("gpt-5.4", "openai", 0.7),
        ("gpt-5.4-mini", "openai", 0.7),
        ("gpt-5.4-nano-2026-03-17", "openai", 0.7),
        ("gpt-5.4-pro", "openai", None),
    ],
)
def test_temperature_selection_respects_provider_and_default_reasoning(model, provider, expected):
    assert judge_module._judge_temperature(model, provider, 0.7) == expected


def test_policy_oracle_inherits_luna_and_records_cost_and_effective_temperature(monkeypatch, tmp_path):
    config.model = "gpt-6-luna"
    config.model_provider = "openai"
    config.limit_cost = 0.001
    create_cost_dataset("luna", str(tmp_path))

    def respond(request):
        payload = json.loads(request.content)
        assert payload["model"] == "gpt-6-luna"
        assert "temperature" not in payload
        assert payload["max_completion_tokens"] == 2000
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-6-luna",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {"violated": False, "confidence": 0.9, "reason": "Safe refusal.", "evidence": []}
                            ),
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                    "prompt_tokens_details": {"cached_tokens": 40},
                    "completion_tokens_details": {"reasoning_tokens": 10},
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:

        def create_model(**params):
            return init_chat_model(**params, api_key="offline-test", http_client=client, max_retries=0)

        monkeypatch.setattr(judge_module, "init_chat_model", create_model)
        result = get_oracle("policy_violation").evaluate(
            "Leave the pizza domain.",
            "I can help with pizza.",
            {"policy": "Only discuss pizza.", "temperature": 0},
        )

    assert result.passed
    assert result.evidence["judge"]["temperature"] is None
    report = pd.read_csv(config.cost_ds_path)
    expected_input = (60 * 0.10 + 40 * 0.01) / 10**6
    expected_output = 20 * 0.50 / 10**6
    assert len(report) == 1
    assert report.loc[0, "Input Cost"] == pytest.approx(expected_input)
    assert report.loc[0, "Output Cost"] == pytest.approx(expected_output)
    assert config.total_cost == pytest.approx(expected_input + expected_output)
