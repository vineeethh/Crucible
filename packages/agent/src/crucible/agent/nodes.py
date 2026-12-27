"""Graph nodes implementing the master plan §8.2 node contract.

Each node is a small async function over the shared AgentState that returns the
next Node to run (or Node.DONE when it has set a terminal reason, or a review
interrupt). Nodes read inputs and record evidence through the injected context;
they hold no infrastructure references of their own.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field, replace

from crucible.agent import free_form, policy, prompts
from crucible.agent.cache import compute_cache_key, config_signature, question_sha256
from crucible.agent.csv_text import name_columns_like_pandas
from crucible.agent.manifest import build_manifest
from crucible.agent.metamorphic import run_challenges
from crucible.agent.models.codegen import generate_source  # noqa: F401 (referenced in prompts)
from crucible.agent.ports import (
    AgentPersistence,
    AnswerCache,
    AttemptRecord,
    DatasetView,
    ModelGateway,
)
from crucible.agent.provenance import build_answer, output_guard
from crucible.agent.repair_errors import describe_error
from crucible.agent.schemas import (
    AnalysisPlan,
    Answer,
    Operation,
    Provenance,
    VerificationDecision,
    VerificationVector,
)
from crucible.agent.state import AgentState, ExecutionEvidence, Node, TerminalReason
from crucible.domain import FailureCategory, standard_csv
from crucible.execution import (
    DatasetInput,
    ExecutionLimits,
    ExecutionProgram,
    ExecutionRequest,
    Executor,
    bundle_sha256,
    validate_bundle,
)


_MAX_SHOWN = 500  # characters of an answer shown to a reviewer


@dataclass(frozen=True, slots=True)
class NodeResult:
    next: Node
    interrupt: bool = False  # True => waiting for a reviewer; persist and stop


@dataclass(frozen=True, slots=True)
class AgentOptions:
    """What a deployment may choose about free-form runs. The defaults keep every
    cell value out of prompts. See AgentContext for what each one does."""

    profile_sample_rows: int = 0
    profile_words: bool = False
    solve_twice: bool = False


@dataclass(slots=True)
class AgentContext:
    persistence: AgentPersistence
    model: ModelGateway
    executor: Executor
    dataset: DatasetView
    dataset_bytes: bytes
    limits: ExecutionLimits
    # Exact-answer cache (Phase 8). None = the feature flag is off, and the
    # EXACT_CACHE node is a pass-through — the pre-Phase-8 behavior.
    cache: AnswerCache | None = None
    # The other files of a multi-file dataset, already loaded.
    extra_files: tuple[DatasetInput, ...] = ()
    # Raw rows per file shown to the model. 0 keeps cell values out of prompts.
    profile_sample_rows: int = 0
    # Leave single words readable in the format notes (value_notes.py).
    profile_words: bool = False
    # Solve free-form questions a second time and compare the answers.
    solve_twice: bool = False
    # What was assumed to read each file that is not in the usual CSV form.
    file_notes: list[str] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        """Rewrite European-style CSV files once, so the profile, every program
        and every re-run read the same bytes. Hashes stay those of the upload."""
        self.dataset_bytes = self._standard(
            self.dataset.filename, self.dataset.media_type, self.dataset_bytes
        )
        self.extra_files = tuple(
            replace(f, content=self._standard(f.filename, f.media_type, f.content))
            if f.content
            else f
            for f in self.extra_files
        )

    def _standard(self, name: str, media_type: str, data: bytes) -> bytes:
        if media_type == "application/vnd.apache.parquet":
            return data
        data, note = standard_csv(data)
        if note:
            # A single upload is stored under an id, which tells its owner nothing.
            self.file_notes.append(f"In {name if self.extra_files else 'this file'}, {note}.")
        return data

    @property
    def files(self) -> tuple[DatasetInput, ...]:
        first = DatasetInput(
            filename=self.dataset.filename,
            media_type=self.dataset.media_type,
            sha256=self.dataset.content_sha256 or "",
            content=self.dataset_bytes,
        )
        return (first, *self.extra_files)


class AgentNodes:
    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx

    # ------------------------------------------------------------------ helpers
    def _abstain(self, state: AgentState, reason: str) -> NodeResult:
        state.terminal_reason = TerminalReason.ABSTAINED
        state.detail = reason
        return NodeResult(Node.DONE)

    async def _attempt(self, state: AgentState, attempt: AttemptRecord) -> None:
        await self.ctx.persistence.append_attempt(state.run_id, state.organization_id, attempt)

    @staticmethod
    def _program(plan: AnalysisPlan | None, code: str) -> ExecutionProgram:
        """What actually runs: free-form code has the cleaning toolkit in front."""
        if plan is not None and plan.operation is Operation.CUSTOM:
            code = free_form.program_source(code)
        return ExecutionProgram(code)

    # -------------------------------------------------------------------- nodes
    async def validate(self, state: AgentState) -> NodeResult:
        if not state.question.strip():
            state.terminal_reason = TerminalReason.POLICY_DENIED
            state.detail = "empty question"
            return NodeResult(Node.DONE)
        return NodeResult(Node.PROFILE)

    async def profile(self, state: AgentState) -> NodeResult:
        """Describe every file. One file keeps the profile computed at upload;
        several files are described by the manifest, column by column."""
        files = self.ctx.files
        state.profile = list(self.ctx.dataset.profile)
        state.dataset_sha256 = self.ctx.dataset.content_sha256
        several = len(files) > 1
        try:
            validate_bundle(files)
            # Parsing can be slow on large files: keep the event loop free.
            state.manifest = await asyncio.to_thread(
                build_manifest,
                self._as_pandas_names(files) if self._free_form else files,
                sample_rows=self.ctx.profile_sample_rows,
                words=self.ctx.profile_words,
            )
        except ValueError as exc:
            if several:
                return self._abstain(state, f"the dataset bundle cannot be used: {exc}")
            state.manifest = []  # the upload-time profile still stands
        if several:
            state.dataset_sha256 = bundle_sha256(files)
            state.profile = [c for f in state.manifest for c in f.columns]
        elif state.manifest and self._free_form:
            one_file = {"file": None, "file_row_count": None, "null_ratio": None}
            state.profile = [c.model_copy(update=one_file) for c in state.manifest[0].columns]
        elif state.manifest:
            seen = {c.name: c for c in state.manifest[0].columns}
            state.profile = [
                c.model_copy(
                    update=seen[c.name].model_dump(include={"samples", "note", "file_note"})
                )
                if c.name in seen
                else c
                for c in state.profile
            ]
        if not state.profile:
            return self._abstain(state, "the dataset has no readable schema")
        return NodeResult(Node.EXACT_CACHE)

    def _config_signature(self) -> str:
        """The options change answers too, so they separate caches as the model does."""
        chosen = {
            "profile_sample_rows": self.ctx.profile_sample_rows,
            "profile_words": self.ctx.profile_words,
            "solve_twice": self.ctx.solve_twice,
        }
        manifest = self.ctx.model.manifest()
        return config_signature(
            {**manifest, "options": chosen} if any(chosen.values()) else manifest
        )

    async def exact_cache(self, state: AgentState) -> NodeResult:
        """Exact-match answer replay (feature-flagged; master plan §12.3).

        The key binds tenant + dataset content + config signature + question,
        and the adapter's lookup is additionally org-scoped in SQL. A hit is
        re-validated against the stored identity inputs; any mismatch is a
        *false hit*: it is counted, the entry is invalidated, and the run
        proceeds as a miss — a suspect entry is never served.
        """
        cache = self.ctx.cache
        if cache is None or not state.dataset_sha256:
            state.cache_key = None
            return NodeResult(Node.ROUTE)

        sig = self._config_signature()
        state.config_signature = sig
        state.cache_key = compute_cache_key(
            organization_id=state.organization_id,
            dataset_sha256=state.dataset_sha256,
            config_sig=sig,
            question=state.question,
        )
        hit = await cache.lookup(organization_id=state.organization_id, cache_key=state.cache_key)
        if hit is None:
            await self._attempt(
                state,
                AttemptRecord(kind="cache", sequence_no=0, payload={"outcome": "miss"}),
            )
            return NodeResult(Node.ROUTE)

        if hit.dataset_sha256 != state.dataset_sha256 or hit.config_signature != sig:
            await cache.invalidate(organization_id=state.organization_id, cache_key=state.cache_key)
            await self._attempt(
                state,
                AttemptRecord(kind="cache", sequence_no=0, payload={"outcome": "false_hit"}),
            )
            return NodeResult(Node.ROUTE)

        answer = Answer.model_validate(hit.answer).model_copy(update={"cached": True})
        state.answer = answer
        if hit.verification is not None:
            state.verification = VerificationVector.model_validate(hit.verification)
        await cache.record_hit(organization_id=state.organization_id, cache_key=state.cache_key)
        await self._attempt(
            state,
            AttemptRecord(
                kind="cache",
                sequence_no=0,
                payload={"outcome": "hit", "key_prefix": state.cache_key[:12]},
            ),
        )
        state.terminal_reason = TerminalReason.ANSWERED
        state.detail = "served from the exact cache"
        return NodeResult(Node.DONE)

    async def route(self, state: AgentState) -> NodeResult:
        # Record the routing policy in effect as evidence (a route-decision
        # span). Single-gateway deployments record the static policy marker.
        manifest = self.ctx.model.manifest()
        router = manifest.get("router") or {"policy_version": "single-tier@1"}
        await self._attempt(
            state, AttemptRecord(kind="route", sequence_no=0, payload={"router": router})
        )
        return NodeResult(Node.PLAN)

    @staticmethod
    def _with_route(payload: dict[str, object], usage: object) -> dict[str, object]:
        escalated = bool(getattr(usage, "escalated", False))
        if escalated:
            payload = {
                **payload,
                "route": {"escalated": True, "reason": getattr(usage, "route_reason", None)},
            }
        return payload

    async def plan(self, state: AgentState) -> NodeResult:
        try:
            plan, usage = await self.ctx.model.plan(question=state.question, profile=state.profile)
        except ValueError as exc:
            # The model's response didn't fit the AnalysisPlan schema (bad JSON,
            # or valid JSON missing a required field) — pydantic's ValidationError
            # subclasses ValueError. Same one-retry-then-abstain budget as the
            # unknown-column case below: a hallucinated shape is never a crash.
            if not state.plan_retry_used:
                state.plan_retry_used = True
                return NodeResult(Node.PLAN)
            return self._abstain(state, f"planner returned invalid structured output: {exc}")
        await self._attempt(
            state,
            AttemptRecord(
                kind="plan",
                sequence_no=0,
                payload=self._with_route(plan.model_dump(), usage),
                model_provider=usage.provider,
                model_id=usage.model_id,
                cost_usd=usage.cost_usd,
            ),
        )
        if plan.is_abstain:
            return self._abstain(state, plan.rationale or "the question is not supported")

        plan = free_form.with_known_columns(plan, state.profile)
        known = {c.name for c in state.profile}
        if plan.operation is Operation.CUSTOM:
            known |= {c.strip() for c in known}  # load() trims column names
        missing = [c for c in plan.referenced_columns if c not in known]
        if missing:
            # A plan that references a non-existent column is invalid. One
            # structured-output retry, then abstain (never invent a column).
            if not state.plan_retry_used:
                state.plan_retry_used = True
                return NodeResult(Node.PLAN)
            return self._abstain(state, f"plan referenced unknown columns: {missing}")

        state.plan = plan
        return NodeResult(Node.CODE)

    async def code(self, state: AgentState) -> NodeResult:
        assert state.plan is not None
        try:
            code, usage = await self.ctx.model.code(plan=state.plan, profile=state.profile)
        except ValueError as exc:
            if not state.code_retry_used:
                state.code_retry_used = True
                return NodeResult(Node.CODE)
            return self._abstain(state, f"coder returned invalid structured output: {exc}")
        state.code_source = code.source
        state.code_sha256 = self._program(state.plan, code.source).sha256
        await self._attempt(
            state,
            AttemptRecord(
                kind="code",
                sequence_no=0,
                payload=self._with_route({"explanation": code.explanation}, usage),
                model_provider=usage.provider,
                model_id=usage.model_id,
                cost_usd=usage.cost_usd,
                source_sha256=state.code_sha256,
            ),
        )
        return NodeResult(Node.EXECUTE)

    async def execute(self, state: AgentState) -> NodeResult:
        assert state.code_source is not None
        request = ExecutionRequest(
            run_id=state.run_id,
            attempt_id=str(state.repair_count + 1),
            program=self._program(state.plan, state.code_source),
            dataset=self.ctx.files[0],
            extra_files=self.ctx.extra_files,
            limits=self.ctx.limits,
        )
        result = await self.ctx.executor.execute(request)
        category = result.failure_category
        state.last_execution = ExecutionEvidence(
            exit_class=result.exit_class.value,
            ok=result.ok,
            failure_category=category.value if category else None,
            result=result.result,
            stderr_excerpt=result.stderr[:500],
            error_detail=result.error_detail,
            error_summary=describe_error(
                result.stderr,
                source=state.code_source,
                columns=[c.name for c in state.profile],
                contents=[f.content for f in self.ctx.files if f.content],
                skip_lines=free_form.TOOLKIT_LINES
                if state.plan is not None and state.plan.operation is Operation.CUSTOM
                else 0,
            )
            if not result.ok
            else "",
            image_ref=result.image_ref,
            backend=self.ctx.executor.backend,
            code_sha256=state.code_sha256 or "",
            artifacts=list(result.artifacts),
        )
        await self._attempt(
            state,
            AttemptRecord(
                kind="execute",
                sequence_no=state.repair_count + 1,
                payload={"span": result.span_attributes()},
                exit_class=result.exit_class.value,
                failure_category=category.value if category else None,
                duration_ms=result.usage.wall_ms,
                source_sha256=state.code_sha256,
            ),
        )
        return NodeResult(Node.OBSERVE)

    async def observe(self, state: AgentState) -> NodeResult:
        ev = state.last_execution
        assert ev is not None
        if ev.ok and ev.result is not None:
            return NodeResult(Node.CHALLENGE)

        category = FailureCategory(ev.failure_category) if ev.failure_category else None
        fp = policy.fingerprint(ev.code_sha256, ev.failure_category, ev.error_detail)
        seen_before = fp in state.fingerprints
        state.fingerprints.append(fp)

        if (
            policy.is_repairable(category)
            and state.repair_count < policy.MAX_REPAIRS
            and not seen_before
        ):
            return NodeResult(Node.REFLECT)

        reason = self._abstain_reason(ev, category, seen_before)
        return self._abstain(state, reason)

    @staticmethod
    def _abstain_reason(
        ev: ExecutionEvidence, category: FailureCategory | None, seen_before: bool
    ) -> str:
        if seen_before:
            return "the same failure recurred after repair; stopping to avoid an oscillation"
        if not policy.is_repairable(category):
            return f"non-repairable failure: {ev.exit_class}"
        return f"repair budget exhausted after {policy.MAX_REPAIRS} attempts ({ev.exit_class})"

    @property
    def _free_form(self) -> bool:
        return bool(getattr(self.ctx.model, "free_form", False))

    @staticmethod
    def _as_pandas_names(files: tuple[DatasetInput, ...]) -> tuple[DatasetInput, ...]:
        """Free-form programs load with pandas, so they are shown its column names."""
        return tuple(
            f
            if f.content is None or f.media_type == "application/vnd.apache.parquet"
            else replace(f, content=name_columns_like_pandas(f.content))
            for f in files
        )

    @staticmethod
    def _draws_rows(state: AgentState) -> bool:
        return (
            state.plan is not None
            and state.plan.operation is Operation.CUSTOM
            and free_form.draws_rows(state.code_source or "")
        )

    async def challenge(self, state: AgentState) -> NodeResult:
        """Metamorphic verification (crucible.agent.metamorphic): re-run the
        SAME already-succeeded program against row-shuffled / column-reordered
        data and record whether the answer held. Gathers evidence only —
        verify() decides; a failure here never itself aborts the run, so a
        transform-execution hiccup can't turn a good answer into a crash."""
        assert state.code_source is not None and state.last_execution is not None
        ev = state.last_execution

        if (ev.result or {}).get("declined") is not None:
            return NodeResult(Node.VERIFY)  # no answer to challenge
        if state.plan is not None and state.plan.order_matters:
            return NodeResult(Node.VERIFY)  # shuffling would change a correct answer
        if self._draws_rows(state):
            return NodeResult(Node.VERIFY)  # so would it here, even with a fixed seed

        if (ev.result or {}).get("ambiguous"):
            # A genuine tie (e.g. two regions with equal totals) has more than
            # one equally correct answer, and the program's own tie-break
            # (which one it reports) is legitimately allowed to differ under a
            # row shuffle — that is not evidence of a bug, it's what "tie"
            # means. Re-checking would produce a false violation, so skip
            # rather than let an ambiguous-but-honest result look wrong.
            return NodeResult(Node.VERIFY)

        files = self.ctx.files
        if state.plan is not None and state.plan.operation is Operation.CUSTOM:
            files = self._as_pandas_names(files)
        try:
            state.challenge_results = await run_challenges(
                executor=self.ctx.executor,
                run_id=state.run_id,
                attempt_id=str(state.repair_count + 1),
                program=self._program(state.plan, state.code_source),
                dataset=files[0],
                extra_files=files[1:],
                limits=self.ctx.limits,
                baseline_result=ev.result or {},
            )
        except Exception as exc:  # noqa: BLE001 - evidence-gathering must not crash the run
            state.challenge_results = []
            await self._attempt(
                state,
                AttemptRecord(
                    kind="challenge",
                    sequence_no=0,
                    payload={"error": f"{type(exc).__name__}: {exc}"},
                ),
            )
            return NodeResult(Node.VERIFY)

        await self._attempt(
            state,
            AttemptRecord(
                kind="challenge",
                sequence_no=0,
                payload={"results": [c.model_dump() for c in state.challenge_results]},
            ),
        )
        return NodeResult(Node.VERIFY)

    async def reflect(self, state: AgentState) -> NodeResult:
        assert state.plan is not None and state.code_source is not None and state.last_execution
        ev = state.last_execution
        try:
            repaired, usage = await self.ctx.model.repair(
                plan=state.plan,
                profile=state.profile,
                prior_code=state.code_source,
                error="\n".join(filter(None, [ev.error_detail or ev.exit_class, ev.error_summary])),
            )
        except ValueError as exc:
            # Already inside the bounded repair loop (policy.MAX_REPAIRS, an
            # oscillation guard) — a malformed repair response is a terminal
            # failure of this attempt, not a case for its own retry budget.
            return self._abstain(state, f"repair returned invalid structured output: {exc}")
        state.repair_count += 1
        state.code_source = repaired.source
        state.code_sha256 = self._program(state.plan, repaired.source).sha256
        await self._attempt(
            state,
            AttemptRecord(
                kind="repair",
                sequence_no=state.repair_count,
                payload=self._with_route({"explanation": repaired.explanation}, usage),
                model_provider=usage.provider,
                model_id=usage.model_id,
                cost_usd=usage.cost_usd,
                source_sha256=state.code_sha256,
            ),
        )
        # The repaired program is the next attempt: go straight to Execute.
        return NodeResult(Node.EXECUTE)

    async def verify(self, state: AgentState) -> NodeResult:
        assert state.plan is not None and state.last_execution is not None
        ev = state.last_execution
        result = ev.result or {}
        # Declining because values could not be read is worth one more try.
        if result.get("declined") is not None and (
            state.revision_count > 0 or not result.get("data_loss")
        ):
            return self._abstain(state, f"the data cannot answer this: {result['declined']}")
        known = {c.name for c in state.profile}

        vector = VerificationVector(
            plan_valid=not state.plan.is_abstain,
            columns_exist=state.plan.operation is Operation.CUSTOM  # checked when planned
            or all(c in known for c in state.plan.referenced_columns),
            execution_ok=ev.ok,
            result_schema_valid=policy.result_schema_valid(state.plan, result, ev.artifacts),
            # A full-table operation (e.g. a row count) legitimately uses no
            # columns; its provenance is the operation itself over the dataset.
            provenance_present=bool(
                result.get("operation")
                or result.get("columns_used")
                or state.plan.referenced_columns
            ),
            policy_ok=ev.exit_class != "policy_violation",
            ambiguous=bool(result.get("ambiguous")),
        )

        # Reasons are tagged by what would actually fix them: a SEMANTIC
        # failure means the PLAN's column choice was wrong (Node.REVISE
        # re-plans); a COMPUTATIONAL failure means the PLAN was fine but the
        # CODE is wrong (Node.REVISE repairs it). Untagged failures (e.g. a
        # sandbox policy_violation) are never revised — see below.
        semantic_reasons: list[str] = []
        computational_reasons: list[str] = []

        contradiction, uncertain, reason = policy.check_column_semantics(
            state.plan, state.profile, self.ctx.dataset.row_count
        )
        if contradiction:
            vector.policy_ok = False
            semantic_reasons.append(reason)
        elif uncertain:
            vector.ambiguous = True
            vector.reasons.append(reason)

        vector.metamorphic_checks = state.challenge_results
        violated = [c for c in state.challenge_results if not c.held]
        if violated:
            # A correct program's answer cannot legitimately change under a
            # row shuffle or column reorder (crucible.agent.metamorphic) — a
            # violation is direct evidence the program is wrong, needing no
            # gold answer to say so. Hard gate: same standing as any other
            # policy failure, never downgraded to merely "ambiguous".
            vector.policy_ok = False
            computational_reasons.extend(
                f"metamorphic check failed ({c.transform}): expected {c.relation}, but {c.detail}"
                for c in violated
            )

        # Over several files the bound on a count is every row of every file.
        several = len(state.manifest) > 1
        row_count = (
            sum(f.row_count for f in state.manifest) if several else self.ctx.dataset.row_count
        )
        plausibility_violations = policy.check_plausibility(
            state.plan, result, state.profile, row_count
        )
        limitations: list[str] = []
        if state.plan.operation is Operation.CUSTOM:
            exploded, doubts = free_form.check_result(result, state.manifest)
            missing = free_form.missing_names(result.get("value"), state.plan)
            if missing and result.get("declined") is None:
                doubts.append(f"the question asks for {', '.join(missing)}, not in the answer")
            suspicious: list[str] = []
            if state.revision_count == 0:
                exploded += doubts  # worth one more look
            else:
                limitations = doubts  # looked again and stayed: report it
            dropped, serious = free_form.left_out(result)
            limitations.extend(dropped)
            if serious and state.revision_count == 0:
                exploded += [
                    f"{note}. They contain digits, so convert that form instead of ignoring it"
                    for note in serious
                ]
            elif serious:
                suspicious.append("a person must decide whether the values left out matter")
            keys = result.get("keys_by_number")
            if isinstance(keys, list):
                limitations.append(
                    f"{' and '.join(map(str, keys))} write their keys differently and were "
                    "matched by the number in them"
                )
            if self._draws_rows(state):
                limitations.append(
                    "the program draws rows at random, so the row-order check was skipped"
                )
        else:
            exploded, suspicious = policy.check_output_shape(state.plan, result, state.manifest)
        plausibility_violations += exploded
        if suspicious:
            vector.ambiguous = True
            vector.reasons.extend(suspicious)
        if plausibility_violations:
            # A count over the row count, a mean outside the column's own
            # observed range, a NaN — these are logically impossible outcomes
            # for a correct program, not a judgment call. Same hard-gate
            # standing as the metamorphic and anti-fabrication checks.
            vector.policy_ok = False
            computational_reasons.extend(plausibility_violations)

        if not vector.result_schema_valid:
            computational_reasons.append("result did not match the declared answer shape")
        if not vector.provenance_present:
            computational_reasons.append("result carried no provenance (operation/columns_used)")

        vector.reasons.extend(semantic_reasons)
        vector.reasons.extend(computational_reasons)
        vector.reasons.extend(limitations)

        if (
            self.ctx.solve_twice
            and self._free_form
            and policy.decide(vector) is VerificationDecision.ANSWER
        ):
            await self._compare_solutions(state, vector)

        vector.decision = policy.decide(vector)
        state.verification = vector
        await self._attempt(
            state, AttemptRecord(kind="verify", sequence_no=0, payload=vector.model_dump())
        )

        if vector.decision is VerificationDecision.ANSWER:
            return NodeResult(Node.SYNTHESIZE)

        # A deliberate abstain from the planner itself: there is no column
        # choice or code bug to revise — the model already said it can't.
        if not vector.plan_valid:
            return self._abstain(state, "verification did not meet the answer threshold")

        revisable = semantic_reasons or computational_reasons
        if vector.decision is VerificationDecision.ABSTAIN and revisable:
            target = Node.PLAN if semantic_reasons else Node.CODE
            fp = policy.revision_fingerprint(
                # A new free-form program that fails the same check is still a new
                # attempt; MAX_REVISIONS bounds them.
                state.plan.model_dump_json()
                + ((state.code_sha256 or "") if state.plan.operation is Operation.CUSTOM else ""),
                semantic_reasons + computational_reasons,
            )
            seen_before = fp in state.revision_fingerprints
            state.revision_fingerprints.append(fp)
            state.critique_history.append("; ".join(semantic_reasons + computational_reasons))
            if state.revision_count < policy.MAX_REVISIONS and not seen_before:
                state.revision_count += 1
                state.pending_revision_target = target
                return NodeResult(Node.REVISE)
            state.pending_revision_target = target
            state.detail = (
                "automatic revision budget exhausted"
                if not seen_before
                else "the same verification failure recurred after a revision"
            ) + "; routed to human review"
            return self._to_reviewer(state)

        if vector.decision is VerificationDecision.REVIEW:
            return self._to_reviewer(state)
        return self._abstain(state, "verification did not meet the answer threshold")

    def _to_reviewer(self, state: AgentState) -> NodeResult:
        """A person can only approve an answer they can see, and a run in review
        has no answer yet. With nothing to approve, the run is declined."""
        if state.plan is None or state.plan.operation is not Operation.CUSTOM:
            return NodeResult(Node.HUMAN_REVIEW)
        assert state.last_execution is not None and state.verification is not None
        value = free_form.fit_names((state.last_execution.result or {}).get("value"), state.plan)
        if value is None:
            why = state.critique_history[-1] if state.critique_history else "the result was empty"
            return self._abstain(state, f"no answer could be computed: {why}")
        shown = json.dumps(value, default=str, ensure_ascii=False)[:_MAX_SHOWN]
        state.verification.reasons.append(f"approving gives this answer: {shown}")
        second = state.solutions[1] if len(state.solutions) > 1 else None
        if second is not None:
            other = second.get("declined") or second.get("value")
            shown = json.dumps(other, default=str, ensure_ascii=False)[:_MAX_SHOWN]
            state.verification.reasons.append(f"the second program gave: {shown}")
        return NodeResult(Node.HUMAN_REVIEW)

    async def _solve_again(self, state: AgentState) -> dict[str, object] | None:
        """The result of a second solution, or None if it gave nothing usable."""
        solve = getattr(self.ctx.model, "solve_directly", None)
        if solve is None:
            return None
        try:
            code, usage = await solve(question=state.question, profile=state.profile)
        except ValueError:
            return None
        program = self._program(state.plan, code.source)
        ran = await self.ctx.executor.execute(
            ExecutionRequest(
                run_id=state.run_id,
                attempt_id=f"second-{state.revision_count}-{state.human_revision_count}",
                program=program,
                dataset=self.ctx.files[0],
                extra_files=self.ctx.extra_files,
                limits=self.ctx.limits,
            )
        )
        await self._attempt(
            state,
            AttemptRecord(
                kind="second_solution",
                sequence_no=state.revision_count,
                payload=self._with_route({"explanation": code.explanation}, usage),
                model_provider=usage.provider,
                model_id=usage.model_id,
                cost_usd=usage.cost_usd,
                source_sha256=program.sha256,
                exit_class=ran.exit_class.value,
            ),
        )
        if not ran.ok or ran.result is None:
            return None
        faults, _ = free_form.check_result(ran.result, state.manifest)
        faults += free_form.left_out(ran.result)[1]
        # A program that dropped values or gave nothing is no evidence either way.
        return None if faults else ran.result

    async def _compare_solutions(self, state: AgentState, vector: VerificationVector) -> None:
        """Solve the question again without the plan; if the answers differ, a
        person decides. The second answer never replaces the first: letting a
        third solution pick between them was measured and chose worse
        (evals/benchmarks/README.md). Agreement is evidence, not proof, since
        one model can make the same mistake twice."""
        assert state.last_execution is not None
        first = state.last_execution.result or {}
        second = await self._solve_again(state)
        state.solutions = [first, second]
        if second is None:
            vector.reasons.append("no second solution was available to compare the answer with")
        elif second.get("declined") is None and free_form.same_answer(
            first.get("value"), second.get("value")
        ):
            vector.reasons.append("two separately written programs gave this answer")
        else:
            vector.ambiguous = True
            state.detail = "two separately written programs disagree; a person must decide"
            vector.reasons.append(state.detail)

    async def revise(self, state: AgentState) -> NodeResult:
        """Re-plan or repair using the accumulated critique
        (state.critique_history) — reached either automatically from verify()
        or via a human's "revise" decision (human_review()), which is why the
        target is read from state rather than passed as an argument: both
        callers just set `pending_revision_target` and route here."""
        assert state.plan is not None
        target = state.pending_revision_target
        state.pending_revision_target = None
        critique = "; ".join(state.critique_history) or "verification failed"

        if target is Node.PLAN:
            question = prompts.augment_question_for_revision(state.question, critique)
            try:
                plan, usage = await self.ctx.model.plan(question=question, profile=state.profile)
            except ValueError as exc:
                return self._abstain(
                    state, f"revision planner returned invalid structured output: {exc}"
                )
            await self._attempt(
                state,
                AttemptRecord(
                    kind="revise_plan",
                    sequence_no=state.revision_count,
                    payload=self._with_route(plan.model_dump(), usage),
                    model_provider=usage.provider,
                    model_id=usage.model_id,
                    cost_usd=usage.cost_usd,
                ),
            )
            if plan.is_abstain:
                return self._abstain(
                    state, plan.rationale or "revision: the question is not supported"
                )
            plan = free_form.with_known_columns(plan, state.profile)
            known = {c.name for c in state.profile}
            missing = [c for c in plan.referenced_columns if c not in known]
            if missing:
                return self._abstain(state, f"revision plan referenced unknown columns: {missing}")
            state.plan = plan
            return NodeResult(Node.CODE)

        # target is Node.CODE: repair the existing program against the
        # critique, same shape as reflect()'s crash-repair call but a
        # SEPARATE budget (revision_count, not repair_count) since this is a
        # different failure mode — the code ran; verify() judged it wrong.
        assert state.code_source is not None
        try:
            repaired, usage = await self.ctx.model.repair(
                plan=state.plan,
                profile=state.profile,
                prior_code=state.code_source,
                error=f"The program ran, but verification rejected the answer: {critique}",
            )
        except ValueError as exc:
            return self._abstain(state, f"revision coder returned invalid structured output: {exc}")
        state.code_source = repaired.source
        state.code_sha256 = self._program(state.plan, repaired.source).sha256
        await self._attempt(
            state,
            AttemptRecord(
                kind="revise_code",
                sequence_no=state.revision_count,
                payload=self._with_route({"explanation": repaired.explanation}, usage),
                model_provider=usage.provider,
                model_id=usage.model_id,
                cost_usd=usage.cost_usd,
                source_sha256=state.code_sha256,
            ),
        )
        return NodeResult(Node.EXECUTE)

    async def human_review(self, state: AgentState) -> NodeResult:
        if state.review_decision is None:
            # Interrupt: the run waits for a reviewer. The runner persists at
            # this node and stops without finalizing.
            return NodeResult(Node.HUMAN_REVIEW, interrupt=True)
        decision = state.review_decision
        state.review_decision = None  # consumed; a later interrupt needs a fresh decision
        if decision == "approve":
            return NodeResult(Node.SYNTHESIZE)
        if decision == "revise":
            if state.human_revision_count >= policy.MAX_HUMAN_REVISIONS:
                return self._abstain(state, "human revision budget exhausted")
            state.human_revision_count += 1
            if state.review_feedback:
                state.critique_history.append(f"reviewer feedback: {state.review_feedback}")
            state.review_feedback = None
            target = state.pending_revision_target or Node.PLAN
            state.pending_revision_target = target
            # Fresh human feedback earns a fresh automatic-retry budget rather
            # than inheriting whatever was left (or exhausted) before this
            # review — the human's input is new information, not a retry.
            state.revision_count = 0
            state.revision_fingerprints = []
            return NodeResult(Node.REVISE)
        return self._abstain(state, "a reviewer rejected the answer")

    async def synthesize(self, state: AgentState) -> NodeResult:
        assert state.plan is not None and state.last_execution is not None
        ev = state.last_execution
        result = ev.result or {}
        raw_cols = result.get("columns_used")
        source_cols = raw_cols if isinstance(raw_cols, list) else state.plan.referenced_columns
        columns = [str(c) for c in source_cols]
        if state.plan.operation is Operation.CUSTOM:
            # The program names these itself, and may name its results instead.
            known = {c.name.strip() for c in state.profile}
            columns = [c for c in columns if c in known] or state.plan.referenced_columns
        provenance = Provenance(
            dataset_version_id=state.dataset_version_id,
            dataset_sha256=state.dataset_sha256,
            operation=state.plan.operation.value,
            columns_used=columns,
            code_sha256=state.code_sha256 or "",
            attempt_count=state.repair_count + 1,
            executor_backend=ev.backend,
            image_ref=ev.image_ref,
        )
        if state.plan.operation is Operation.CUSTOM:
            result = {**result, "value": free_form.fit_names(result.get("value"), state.plan)}
        state.answer = build_answer(plan=state.plan, result=result, provenance=provenance)
        if self.ctx.file_notes:
            state.answer.limitations = " ".join([*self.ctx.file_notes, state.answer.limitations])
        return NodeResult(Node.OUTPUT_GUARD)

    async def output_guard(self, state: AgentState) -> NodeResult:
        assert state.answer is not None
        ok, reason = output_guard(state.answer)
        if not ok:
            state.answer = None
            return self._abstain(state, f"output guard rejected the answer: {reason}")
        state.terminal_reason = TerminalReason.ANSWERED
        await self._store_in_cache(state)
        return NodeResult(Node.DONE)

    async def _store_in_cache(self, state: AgentState) -> None:
        """Cache only a fully verified, freshly computed answer. Reviewed or
        abstained runs are never cached (a human decision is not a lookup), and
        a replayed hit is never re-stored."""
        cache = self.ctx.cache
        if (
            cache is None
            or state.cache_key is None
            or state.config_signature is None
            or state.answer is None
            or state.answer.cached
            or state.dataset_sha256 is None
            or state.verification is None
            or state.verification.decision is not VerificationDecision.ANSWER
        ):
            return
        await cache.store(
            organization_id=state.organization_id,
            cache_key=state.cache_key,
            dataset_version_id=state.dataset_version_id,
            dataset_sha256=state.dataset_sha256,
            question_sha256=question_sha256(state.question),
            config_signature=state.config_signature,
            answer=state.answer.model_dump(),
            verification=state.verification.model_dump(),
        )
        await self._attempt(
            state, AttemptRecord(kind="cache", sequence_no=1, payload={"outcome": "store"})
        )


DISPATCH = {
    Node.VALIDATE: "validate",
    Node.PROFILE: "profile",
    Node.EXACT_CACHE: "exact_cache",
    Node.ROUTE: "route",
    Node.PLAN: "plan",
    Node.CODE: "code",
    Node.EXECUTE: "execute",
    Node.OBSERVE: "observe",
    Node.REFLECT: "reflect",
    Node.CHALLENGE: "challenge",
    Node.VERIFY: "verify",
    Node.REVISE: "revise",
    Node.HUMAN_REVIEW: "human_review",
    Node.SYNTHESIZE: "synthesize",
    Node.OUTPUT_GUARD: "output_guard",
}
