"""Answer a messy question with the real Crucible agent graph: it plans, writes
code, runs it in the product's own sandbox image, then checks the answer.

The other solver in harness.py is one prompt with crash repair. Comparing the
two shows what the agent's planning and checks add, or cost.
"""

from __future__ import annotations

import asyncio
import json
import time

import httpx
from evals.benchmarks.harness import ABSTAIN, IMAGE, LIMITS, Record, Task, make_executor

from crucible.agent import DatasetView, OpenAICompatModel, build_manifest, run_to_completion
from crucible.agent.ports import ModelUsage
from crucible.execution import DEFAULT_IMAGE, ExecutionLimits


class _WithReasoningEffort(httpx.AsyncHTTPTransport):
    """Adds the one request field the product's model client has no setting for."""

    def __init__(self, effort: str) -> None:
        super().__init__()
        self._effort = effort

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = {**json.loads(request.content), "reasoning_effort": self._effort}
        return await super().handle_async_request(
            httpx.Request(
                request.method,
                request.url,
                headers={k: v for k, v in request.headers.items() if k != "content-length"},
                json=body,
                extensions=request.extensions,
            )
        )


class _CountingModel(OpenAICompatModel):
    """The product's model client, which also adds up the tokens it used."""

    tokens_in = tokens_out = 0

    async def _complete(self, prompt: str) -> tuple[str, ModelUsage]:
        content, usage = await super()._complete(prompt)
        self.tokens_in += usage.tokens_in
        self.tokens_out += usage.tokens_out
        return content, usage


def solve_with_agent(
    task: Task,
    base_url: str,
    model_name: str,
    api_key: str | None,
    reasoning_effort: str | None,
    *,
    free_form: bool,
    show: str = "masked",
    solve_twice: bool = False,
) -> Record:
    first, *rest = task.files
    try:
        manifest = build_manifest([first])[0]
    except ValueError as exc:  # the product refuses such an upload
        return Record(task.id, "abstained", tags=list(task.tags), detail=str(exc))
    # As after an upload: one file, so no per-file fields on its columns.
    profile = [
        c.model_copy(update={"file": None, "file_row_count": None, "null_ratio": None})
        for c in manifest.columns
    ]
    model = _CountingModel(
        base_url=base_url,
        api_key=api_key,
        model=model_name,
        timeout_seconds=300,
        free_form=free_form,
        transport=_WithReasoningEffort(reasoning_effort) if reasoning_effort else None,
    )
    record = Record(id=task.id, outcome="model_error", tags=list(task.tags))
    started = time.monotonic()
    try:
        trace = asyncio.run(
            run_to_completion(
                model=model,
                # DABench needs scipy and scikit-learn, which the product image lacks.
                executor=make_executor(IMAGE if task.id.startswith("dabench") else DEFAULT_IMAGE),
                limits=LIMITS
                if task.id.startswith("dabench")
                else ExecutionLimits(wall_seconds=25),
                question=task.question,
                dataset=DatasetView(
                    version_id="bench",
                    object_key="bench",
                    content_sha256=first.sha256,
                    media_type=first.media_type,
                    filename=first.filename,
                    profile=profile,
                    row_count=manifest.row_count,
                ),
                dataset_bytes=first.content or b"",
                extra_files=tuple(rest),
                profile_words=show != "masked",
                solve_twice=solve_twice,
                profile_sample_rows=5 if show == "samples" else 0,
            )
        )
    except Exception as exc:
        record.detail = f"{type(exc).__name__}: {exc}"[:300]
        return record
    finally:
        record.seconds = round(time.monotonic() - started, 2)
        record.tokens_in, record.tokens_out = model.tokens_in, model.tokens_out

    state = trace.state
    programs = 1 + state.repair_count + state.revision_count
    record.attempts = programs if state.code_source else 0
    record.programs = [state.code_source] if state.code_source else []
    record.detail = state.detail
    for s in state.solutions:
        declined = s is None or s.get("declined") is not None
        record.solutions.append({ABSTAIN: True} if declined else {"answer": (s or {}).get("value")})
    if solve_twice and state.answer is not None and state.verification is not None:
        record.detail = "; ".join(state.verification.reasons)
    if state.answer is None:
        # Declined, or stopped for a person: either way no answer was given.
        result: dict[str, object] = {ABSTAIN: state.detail or "sent to human review"}
    else:
        result = {"answer": state.answer.value}
    record.result = result
    verdict = task.grade(result)
    if verdict == ABSTAIN:
        record.outcome = "abstained"
    elif verdict:
        record.outcome = "passed_first" if programs == 1 else "self_healed"
    else:
        record.outcome = "wrong"
    return record
