"""Serializable agent state and the graph node identifiers.

The state is a Pydantic model so the runner can checkpoint it to Postgres after
every node (`model_dump_json`) and resume from it after a worker restart. It
holds only what is needed to resume — not the dataset bytes, which are re-read
from immutable storage.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from crucible.agent.schemas import AnalysisPlan, Answer, ChallengeOutcome, VerificationVector
from crucible.execution import ArtifactRef


class Node(StrEnum):
    VALIDATE = "validate"
    PROFILE = "profile"
    EXACT_CACHE = "exact_cache"
    ROUTE = "route"
    PLAN = "plan"
    CODE = "code"
    EXECUTE = "execute"
    OBSERVE = "observe"
    REFLECT = "reflect"
    CHALLENGE = "challenge"
    VERIFY = "verify"
    REVISE = "revise"
    HUMAN_REVIEW = "human_review"
    SYNTHESIZE = "synthesize"
    OUTPUT_GUARD = "output_guard"
    DONE = "done"


class TerminalReason(StrEnum):
    ANSWERED = "answered"
    ABSTAINED = "abstained"
    NEEDS_REVIEW = "needs_review"  # waiting for a reviewer (an interrupt, not final)
    POLICY_DENIED = "policy_denied"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CANCELLED = "cancelled"


class ColumnView(BaseModel):
    name: str
    dtype: str
    # Column-level statistic from the storage-layer profiler (never a cell
    # value). Optional: populated on the real dataset-load path
    # (apps/worker/agent_runtime.py); left None on eval-harness/fake paths.
    # Never rendered into a prompt — prompts._schema_block prints name+dtype
    # only — it exists solely for host-side checks (policy.py's
    # anti-fabrication guard and check_plausibility).
    distinct_count: int | None = None
    null_count: int | None = None
    min_value: str | None = None  # a clipped repr, per storage.profiler._clip
    max_value: str | None = None
    # Set only when a run has several files (see manifest.py), so one-file
    # prompts and checks are exactly what they were.
    file: str | None = None
    file_row_count: int | None = None
    null_ratio: float | None = None
    # Leading cell values, aligned by row within a file. Raw untrusted data:
    # empty unless the caller opted in to sample rows.
    samples: list[str] = Field(default_factory=list)
    # How the values are written, with their content masked (value_notes.py), and
    # the same kind of note about the whole file. Shown to free-form models only.
    note: str = ""
    file_note: str = ""


class FileManifest(BaseModel):
    """What one file of a bundle contains, with no interpretation."""

    file: str
    row_count: int
    columns: list[ColumnView]


class ExecutionEvidence(BaseModel):
    """A compact record of one Execute attempt (never the full result payload if
    it is large — the artifact store holds that)."""

    exit_class: str
    ok: bool
    failure_category: str | None = None
    result: dict[str, object] | None = None
    stderr_excerpt: str = ""
    error_detail: str | None = None
    # The exception and failing line with cell values removed (repair_errors.py): the
    # only part of stderr that may reach a model.
    error_summary: str = ""
    image_ref: str = ""
    backend: str = ""
    code_sha256: str = ""
    # Non-result files the sandboxed program wrote (e.g. a TABLE plan's
    # table.csv), already host-validated by execution.parser.collect_results.
    artifacts: list[ArtifactRef] = Field(default_factory=list)


class AgentState(BaseModel):
    run_id: str
    organization_id: str
    dataset_version_id: str
    question: str

    # Populated as the graph runs.
    profile: list[ColumnView] = Field(default_factory=list)
    manifest: list[FileManifest] = Field(default_factory=list)  # one entry per file
    dataset_sha256: str | None = None
    dataset_ready: bool = True
    cache_key: str | None = None
    config_signature: str | None = None  # gateway config digest bound into the cache key

    plan: AnalysisPlan | None = None
    plan_retry_used: bool = False  # the one structured-output retry for the planner
    code_source: str | None = None
    code_sha256: str | None = None
    code_retry_used: bool = False  # the one structured-output retry for the coder

    last_execution: ExecutionEvidence | None = None
    repair_count: int = 0
    fingerprints: list[str] = Field(default_factory=list)  # code+error signatures seen

    # Metamorphic re-executions of the SAME program against transformed
    # datasets (Node.CHALLENGE), gathered before verify() decides.
    challenge_results: list[ChallengeOutcome] = Field(default_factory=list)

    # The result of each separately written solution, in the order written, when
    # they were compared; a reviewer needs to see what the choice is between.
    solutions: list[dict[str, object] | None] = Field(default_factory=list)

    verification: VerificationVector | None = None
    review_decision: str | None = None  # "approve" | "reject" | "revise" once a reviewer acts
    review_feedback: str | None = None  # free text a reviewer supplies with "revise"

    # Verify()-driven revision loop (Node.REVISE): bounded separately from
    # repair_count/fingerprints above, which are for the execute-crash loop —
    # a different failure mode (the code CRASHED) from this one (the code RAN
    # and produced an answer that failed a semantic or computational check).
    revision_count: int = 0
    revision_fingerprints: list[str] = Field(default_factory=list)
    critique_history: list[str] = Field(default_factory=list)  # fed back into PLAN/CODE
    pending_revision_target: Node | None = None  # PLAN or CODE, set by verify()/human_review()
    # How many times a human's "revise" has resumed this run — bounded
    # independently so a human can't be asked to revise forever either.
    human_revision_count: int = 0

    answer: Answer | None = None
    terminal_reason: TerminalReason | None = None
    detail: str = ""
