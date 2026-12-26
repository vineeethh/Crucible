"""The LLM_PROVIDER=openrouter short form selects and configures the model."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from crucible.agent import FakeModel, OpenAICompatModel
from crucible_worker.agent_runtime import build_model
from crucible_worker.settings import WorkerAppSettings

MODEL = "anthropic/claude-haiku-5.5"


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> WorkerAppSettings:
    for name in ("LLM_PROVIDER", "MODEL_BACKEND", "ROUTER_POLICY"):
        monkeypatch.delenv(name, raising=False)
    for name in ("API_KEY", "MODEL", "REASONING"):
        monkeypatch.delenv(f"OPENROUTER_{name}", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return WorkerAppSettings(_env_file=None)  # type: ignore[call-arg]


def test_openrouter_is_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(
        monkeypatch,
        LLM_PROVIDER="openrouter",
        OPENROUTER_API_KEY="k",
        OPENROUTER_MODEL=MODEL,
        OPENROUTER_REASONING="false",
    )
    assert s.openai_base_url == "https://openrouter.ai/api/v1"
    model = build_model(s)
    assert isinstance(model, OpenAICompatModel)
    planner = model.manifest()["planner"]
    assert planner["model_id"] == MODEL
    assert planner["params"]["reasoning"] is False


def test_a_missing_key_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(
        monkeypatch, LLM_PROVIDER="openrouter", OPENROUTER_API_KEY="", OPENROUTER_MODEL=MODEL
    )
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        build_model(s)


def test_default_is_still_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(build_model(_settings(monkeypatch)), FakeModel)


@pytest.mark.parametrize(
    ("reasoning", "sent"), [(None, None), (False, {"effort": "none"}), (True, {"enabled": True})]
)
def test_reasoning_is_sent_only_when_set(
    reasoning: bool | None, sent: dict[str, object] | None
) -> None:
    bodies = []

    def reply(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    model = OpenAICompatModel(
        base_url="http://test", model="m", reasoning=reasoning, transport=httpx.MockTransport(reply)
    )
    asyncio.run(model._complete("hi"))
    assert bodies[0].get("reasoning") == sent
