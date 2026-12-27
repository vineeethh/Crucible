"""AGENT_MODE and its options reach a run started by the worker."""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import json
import re

import httpx
import pytest
from pydantic import ValidationError

from crucible.agent import (
    AgentOptions,
    ColumnView,
    FakeModel,
    OpenAICompatModel,
    RouterPolicy,
    TieredModelGateway,
    free_form,
    nodes,
    resolve_review,
    run_agent,
)
from crucible.agent.nodes import AgentContext, AgentNodes
from crucible.agent.ports import DatasetView
from crucible.db import models as db
from crucible.execution import ExecutionLimits, ExecutionRequest
from crucible_worker.agent_runtime import build_model, build_options
from crucible_worker.settings import WorkerAppSettings
from tests.support.agent_fakes import InMemoryPersistence, exec_result

DATASET = DatasetView(
    "v", "k", "s", "text/csv", "v.csv", [ColumnView(name="fee", dtype="Int64")], row_count=2
)


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> WorkerAppSettings:
    for name in ("LLM_PROVIDER", "MODEL_BACKEND", "ROUTER_POLICY", "AGENT_MODE"):
        monkeypatch.delenv(name, raising=False)
    for name in ("AGENT_DATA_SHOWN", "AGENT_SOLVE_TWICE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return WorkerAppSettings(_env_file=None)  # type: ignore[call-arg]


OPENROUTER = {"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "k", "OPENROUTER_MODEL": "m"}


def test_the_default_is_the_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(monkeypatch, **OPENROUTER, AGENT_DATA_SHOWN="samples", AGENT_SOLVE_TWICE="true")
    model = build_model(s)
    assert isinstance(model, OpenAICompatModel) and not model.free_form
    assert build_options(s) == AgentOptions()


@pytest.mark.parametrize(
    ("shown", "words", "rows"), [(None, False, 0), ("words", True, 0), ("samples", True, 5)]
)
def test_free_mode_shows_no_cell_values_unless_told_to(
    monkeypatch: pytest.MonkeyPatch, shown: str | None, words: bool, rows: int
) -> None:
    env = {"AGENT_DATA_SHOWN": shown} if shown else {}
    s = _settings(monkeypatch, **OPENROUTER, AGENT_MODE="free", **env)
    model = build_model(s)
    assert isinstance(model, OpenAICompatModel) and model.free_form
    assert build_options(s) == AgentOptions(rows, words, solve_twice=False)


def test_bad_settings_are_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="needs a real model"):
        build_model(_settings(monkeypatch, AGENT_MODE="free"))
    with pytest.raises(ValidationError):
        _settings(monkeypatch, AGENT_DATA_SHOWN="everything")


def test_free_mode_survives_the_routers(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(
        monkeypatch,
        **OPENROUTER,
        AGENT_MODE="free",
        ROUTER_POLICY="two-tier",
        OPENAI_MODEL_LITE="l",
    )
    model = build_model(s)
    assert isinstance(model, TieredModelGateway) and model.free_form
    mixed = TieredModelGateway(primary=model, secondary=FakeModel(), policy=RouterPolicy())
    assert not mixed.free_form


def test_options_separate_the_answer_cache() -> None:
    def signature(**options: object) -> str:
        ctx = AgentContext(
            persistence=InMemoryPersistence(),
            model=FakeModel(),
            executor=_Values(),  # type: ignore[arg-type]
            dataset=DATASET,
            dataset_bytes=b"fee\n1\n",
            limits=ExecutionLimits(),
            **options,  # type: ignore[arg-type]
        )
        return AgentNodes(ctx)._config_signature()

    assert len({signature(), signature(solve_twice=True), signature(profile_words=True)}) == 3


class _Values:
    """Gives the value written in the program."""

    backend = "fake"

    async def execute(self, request: ExecutionRequest):  # type: ignore[no-untyped-def]
        value = json.loads(request.program.source.removeprefix(free_form.TOOLKIT))
        result = {
            "operation": "custom",
            "columns_used": ["fee", "made up"],
            "data_loss": [],
            "value": value,
        }
        return dataclasses.replace(exec_result(value=0), result=result)


def _run(second: int, options: AgentOptions):  # type: ignore[no-untyped-def]
    """A run whose two programs give 5 and `second`, as the worker starts it."""
    replies = iter(
        [{"steps": ["add"], "columns": ["fee"]}]
        + [{"source": json.dumps(v), "explanation": "x"} for v in (5, second)]
    )
    prompts: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(request.content)["messages"][0]["content"])
        body = json.dumps(next(replies))
        return httpx.Response(200, json={"choices": [{"message": {"content": body}}]})

    store = InMemoryPersistence()
    store.add_run(
        "r",
        question="total fee?",
        profile=[ColumnView(name="fee", dtype="String")],
        content="fee,city\n₹8.5,Goa\n₹9.5,Goa\n₹7.5,Goa\n₹1.5,Pune\n₹2.5,Pune\n₹3.5,Pune\n".encode(),
    )
    common = {
        "model": OpenAICompatModel(
            base_url="http://t", model="m", free_form=True, transport=httpx.MockTransport(reply)
        ),
        "executor": _Values(),
        "limits": ExecutionLimits(),
        "options": options,
    }
    outcome = asyncio.run(run_agent(store, run_id="r", **common))  # type: ignore[arg-type]
    return store, common, outcome, prompts


def test_a_run_shows_the_model_only_what_the_options_allow() -> None:
    _, _, outcome, hidden = _run(5, AgentOptions())
    assert outcome == "answered" and len(hidden) == 2
    assert not any("goa" in p.lower() for p in hidden)
    _, _, _, shown = _run(5, AgentOptions(profile_words=True))
    assert "goa" in shown[0].lower()


def test_a_reviewer_sees_both_answers_and_can_approve() -> None:
    store, common, outcome, _ = _run(6, AgentOptions(solve_twice=True))
    assert outcome == "interrupted" and store.status_of("r") == "waiting_review"
    answer, verification = store.results["r"]
    assert answer is None and verification is not None
    assert "approving gives this answer: 5" in verification["reasons"]
    assert "the second program gave: 6" in verification["reasons"]

    done = asyncio.run(resolve_review(store, run_id="r", decision="approve", **common))
    assert done == "answered"
    answer, _ = store.results["r"]
    assert answer is not None and answer["value"] == 5
    assert answer["provenance"]["columns_used"] == ["fee"]  # not "made up"


def test_the_database_accepts_every_step_the_agent_records() -> None:
    recorded = set(re.findall(r'kind="(\w+)"', inspect.getsource(nodes)))
    [rule] = [
        str(c.sqltext)
        for c in db.AgentAttempt.__table__.constraints  # type: ignore[attr-defined]
        if "kind_valid" in str(c.name)
    ]
    assert "second_solution" in recorded
    assert recorded <= set(re.findall(r"'(\w+)'", rule))
