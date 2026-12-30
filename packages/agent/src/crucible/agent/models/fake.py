"""Deterministic template model gateway.

The `fake` backend never calls a network provider. Its planner is a small intent
parser over the question and dataset profile; its coder is the deterministic
polars generator. This makes the entire agent pipeline — plan, code, execute,
verify, synthesize — runnable and testable offline, and produces genuinely
correct answers for the bounded operation set (real execution still happens in
the sandbox).

For tests that need to drive specific graph branches (a repair that fixes a
bug, a forced abstention), pass `scripts`: a per-role queue of canned responses
that are popped in order before falling back to the template behavior.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable
from typing import Any, Protocol

from crucible.agent.models import registry  # module import: safe during pkg init
from crucible.agent.models.codegen import generate_source
from crucible.agent.ports import ModelRole, ModelUsage
from crucible.agent.schemas import (
    AnalysisPlan,
    AnswerKind,
    Filter,
    GeneratedCode,
    Operation,
    PlanStep,
)
from crucible.agent.state import ColumnView

_NUMERIC_PREFIXES = ("int", "float", "uint", "decimal")

PROMPT_VERSION = "fake-templates@2"
POLICY_VERSION = "static@1"


def _one_step(
    *,
    operation: Operation,
    answer_kind: AnswerKind,
    rationale: str,
    confidence: float = 1.0,
    target_column: str | None = None,
    group_column: str | None = None,
    group_reducer: str = "sum",
    top_n: int | None = None,
    referenced_columns: list[str] | None = None,
) -> AnalysisPlan:
    step = PlanStep(
        operation=operation,
        target_column=target_column,
        group_column=group_column,
        group_reducer=group_reducer,
        top_n=top_n,
        referenced_columns=referenced_columns or [],
    )
    return AnalysisPlan(
        steps=[step], answer_kind=answer_kind, rationale=rationale, confidence=confidence
    )


def _is_numeric(dtype: str) -> bool:
    return dtype.lower().startswith(_NUMERIC_PREFIXES)


def _tokens(text: str) -> set[str]:
    raw = re.split(r"[^a-z0-9]+", text.lower())
    # Singularize crudely so "customers"/"reps"/"rows" match "customer_id"/"rep"/
    # "row" columns. Threshold >3 so 4-letter plurals like "reps" collapse too.
    return {t[:-1] if len(t) > 3 and t.endswith("s") else t for t in raw if t}


def _fuzzy_hit(col_tokens: set[str], q_tokens: set[str]) -> bool:
    if col_tokens & q_tokens:
        return True
    # Prefix overlap for tokens of reasonable length (region ~ regional).
    return any(
        len(a) >= 4 and len(b) >= 4 and (a.startswith(b) or b.startswith(a))
        for a in col_tokens
        for b in q_tokens
    )


# CamelCase/underscore-aware, unlike `_tokens` above (which treats "OrderID"
# as one blob "orderid") — needed specifically to recognize an identifier
# column by its LAST component, e.g. "OrderID" -> "Order"+"ID".
_ID_TOKEN_SPLIT = re.compile(r"[_\s]+|(?<=[a-z0-9])(?=[A-Z])")


def _is_identifier_shaped(name: str) -> bool:
    tokens = [t for t in _ID_TOKEN_SPLIT.split(name) if t]
    return bool(tokens) and tokens[-1].lower() == "id"


def _match_column(
    columns: list[ColumnView], q_tokens: set[str], *, numeric: bool | None = None
) -> ColumnView | None:
    for col in columns:
        if numeric is True and not _is_numeric(col.dtype):
            continue
        if numeric is False and _is_numeric(col.dtype):
            continue
        if _fuzzy_hit(_tokens(col.name), q_tokens):
            return col
    return None


class _Matcher(Protocol):
    def __call__(
        self, columns: list[ColumnView], *, numeric: bool | None = None
    ) -> ColumnView | None: ...


def _match_group_column(columns: list[ColumnView], q_tokens: set[str]) -> ColumnView | None:
    """A grouping key is usually a category/label column, so prefer a
    non-numeric match first, and prefer an EXACT token hit over a prefix-fuzzy
    one — in that order of precedence:

      1. non-numeric column, exact token hit
      2. numeric column,     exact token hit   (a region/category CODE)
      3. non-numeric column, fuzzy (prefix) hit
      4. numeric column,     fuzzy (prefix) hit

    Without the exact-first precedence, a plural like "orders" prefix-matches
    "OrderID" (order⊂orderid) and can beat an exact "RegionCode" hit sitting
    later in column order — grouping "how many orders by RegionCode" by
    OrderID (600 near-unique groups) instead of RegionCode. Without the
    non-numeric-first precedence, a numeric metric column mentioned in the
    same question (e.g. "price" in "highest total price ... by rep") can win
    the group slot away from the intended non-numeric grouping key.
    """
    for numeric_pref in (False, True):
        for col in columns:
            if _is_numeric(col.dtype) != numeric_pref:
                continue
            if _tokens(col.name) & q_tokens:
                return col
    for numeric_pref in (False, True):
        for col in columns:
            if _is_numeric(col.dtype) != numeric_pref:
                continue
            if _fuzzy_hit(_tokens(col.name), q_tokens):
                return col
    return None


# One-condition filter parsing. A filter is "<intro> <column> <comparison> <value>".
_INTRO = re.compile(r"\b(where|whose|with|for|have|has|having)\b", re.I)
# These two always introduce a condition: if it cannot be parsed, abstain.
_STRICT_INTROS = frozenset({"where", "whose"})
_WORD_COMPARISONS = {
    "more than": ">",
    "greater than": ">",
    "over": ">",
    "above": ">",
    "at least": ">=",
    "less than": "<",
    "under": "<",
    "below": "<",
    "at most": "<=",
}
_SYMBOL_COMPARISONS = {
    ">=": ">=",
    "<=": "<=",
    "==": "==",
    "!=": "!=",
    ">": ">",
    "<": "<",
    "=": "==",
}
# Alternation order matters: longer comparisons must be tried first. "of" covers
# "a quantity of more than 9" and "a status of Delivered".
_COMPARISON = re.compile(
    r"(?:\b(?:is|of)\s*)?(?:(?P<symbol>>=|<=|==|!=|>|<|=)"
    rf"|\b(?P<word>{'|'.join(_WORD_COMPARISONS)})\b)"
    r"|\b(?P<verb>(?:is\s+)?(?:not\s+)?equal\s+to|is\s+not|is|equals|of)\b",
    re.I,
)
_QUOTED = re.compile(
    "\\s*(?:\"([^\"]*)\"|'([^']*)'|\u201c([^\u201d]*)\u201d|\u2018([^\u2019]*)\u2019)"
)
# Punctuation ends a clause unless it is inside a number ("4.5", "1,000").
_CLAUSE_END = re.compile(r"[?!;]|[.,](?!\d)")
_TRAILER = re.compile(r"\s+(?:are there|is there|in total|overall|in (?:the|this) dataset)$", re.I)
_NUMBER = re.compile(r"-?(?:\d+(?:\.\d+)?|\.\d+)")
# An unquoted value containing one of these is probably a second condition or a
# phrase we do not understand, not a value.
_NOT_IN_VALUE = re.compile(
    r"\b(?:and|or|but|nor|where|whose|with|for|have|has|having|is|are|was|were|than"
    r"|between|except|excluding|unless|in|on|by|during|since|before|after|only|also"
    r"|not|from|that|which|who|when|while|if|via)\b|&|[<>=]",
    re.I,
)
# Lower-case only: "In Transit" is a value, "in East, West" is not.
_NOT_A_VALUE_START = re.compile(
    r"(?:in|on|between|not|and|or|equal|either|neither|one|no|any|none|null|missing"
    r"|empty|blank|greater|less|more|fewer|at)\b"
)
_EXTRA_CONDITION = re.compile(r"\s*(?:and|or|but|nor|not|except|excluding|only|also)\b", re.I)


_ASKING = frozenset({"which", "what"})
_POLITENESS = re.compile(r"(?:[\s,]+(?:please|thanks|thank you))+(?=[\s?.!]*$)", re.I)
# Words that are never part of a multi-word value, even when capitalised.
_NOT_A_VALUE_WORD = frozenset(
    "please thanks today yesterday tomorrow tonight now currently so far yet last next "  # noqa: SIM905
    "this month week year quarter to shipment row record order".split()
)


def _plausible_value(value: str, profile: list[ColumnView]) -> bool:
    """An unquoted value of several words must look like a name ("Office
    Supplies", "In Transit"): every word capitalised or a number, none of them a
    column word or a time/filler word. Anything else needs quoting."""
    words = value.split()
    if len(words) < 2:
        return True
    column_words = {w for c in profile for w in _words(c.name)}
    return all(
        (w[0].isupper() or w[0].isdigit())
        and not set(_words(w)) & (column_words | _NOT_A_VALUE_WORD)
        for w in words
    )


# Signs that a question restricts the rows. When one is present, every word
# outside the parsed filter clause must be understood, or the planner abstains.
_CONDITION_SIGNAL = re.compile(
    r"\b(?:where|whose|with|without|have|has|having|for|when|while|if|unless|except"
    r"|excluding|exclude|not|no|never|only|but|besides|that|those|who|in|from|to|on"
    r"|before|after|since|during|dont|doesnt|isnt|arent|wasnt|werent)\b"
    r"|n['\u2019]t\b|\d",
    re.I,
)
# "Which region has the highest ..." and "top 5" restrict nothing, and neither
# does a reference tag after the end of the question ("... amount? #3").
_NOT_A_SIGNAL = re.compile(
    r"\b(?:has|have)\s+the\s+(?=(?:highest|lowest|largest|smallest|most|least|fewest|greatest"
    r"|maximum|minimum)\b)|\btop\s+\d+\b|\b\d+\s+(?=(?:largest|smallest|highest|lowest)\b)"
    r"|(?<=[?.!])\s*#\d+\s*$",
    re.I,
)
# A comparison left over after the filter was cut out is a condition we missed.
_LEFTOVER_COMPARISON = re.compile(
    r"[<>=]|\b(?:more|greater|less|fewer|higher|lower|larger|smaller)\s+than\b"
    r"|\bat\s+(?:least|most)\b|\b(?:over|above|under|below|between|equals?|exceed\w*)\b",
    re.I,
)
# Everything a question may say besides column names and the filter clause.
_KNOWN_WORDS = frozenset(
    # operations
    "total sum average mean avg count number how many much distinct unique different "  # noqa: SIM905
    "missing null empty blank duplicate duplicated dedupe dedup exact top bottom highest "
    "lowest largest smallest most least maximum minimum max min greatest fewest "
    # filler
    "please thanks thank you the a an is are was were there what which whats show me give "
    "what's you tell get find list calculate compute identify rank report return of in by "
    "per for each all across overall every "
    "entire whole do does did i we can could would its their this these with have has "
    "having value values "
    # dataset nouns
    "row rows record records shipment shipments order orders entry entries item items "
    "data dataset table".split()
)


def _unexplained_condition(
    original: str, remainder: str, filtered: bool, profile: list[ColumnView]
) -> bool:
    """True if the question has, or looks like it has, a condition that the
    plan would not apply."""
    if _LEFTOVER_COMPARISON.search(remainder):
        return True
    signal = _CONDITION_SIGNAL.search(_NOT_A_SIGNAL.sub(" ", original))
    if not (filtered or signal or _has_condition(original, profile)):
        return False
    text = _NOT_A_SIGNAL.sub(" ", remainder)
    known = set(_KNOWN_WORDS)
    for col in profile:
        known.add(col.name.lower())
        known.update(_words(col.name))
        known.update(re.split(r"\W+", col.name.lower()))
    return any(
        word not in known and not set(_words(word)) <= known
        for word in re.findall(r"[\w'\u2019]+", text.lower())
    )


def _text_after_clause_ok(before: str, rest: str, profile: list[ColumnView]) -> bool:
    """Whether what follows the filter value can be safely read as not part of
    the condition. `before` is the question text preceding the clause."""
    if not rest.strip(" ,.;?!"):
        return True
    if _starts_group_by(rest, profile):
        return True
    # A leading clause ("Where region is East, what is ...?") is followed by the
    # question after a comma. Anything else trailing ("St. Louis", ", in 2024")
    # would be silently lost.
    return not before.strip() and rest.startswith(",")


def _words(name: str) -> list[str]:
    """`_tokens`, but ordered and also split on CamelCase."""
    parts = re.split(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])", name)
    lowered = [p.lower() for p in parts if p]
    return [t[:-1] if len(t) > 3 and t.endswith("s") else t for t in lowered]


def _columns_named(phrase: str, profile: list[ColumnView]) -> list[ColumnView]:
    """Columns a phrase refers to. Exact name matches win over partial ones."""
    phrase = re.sub(r"^(?:the|a|an|their|its)\s+", "", phrase.strip(), flags=re.I)
    exact = [c for c in profile if c.name.lower() == phrase.lower()]
    if exact:
        return exact
    words = _words(phrase)
    if not words:
        return []
    exact = [c for c in profile if words in (_words(c.name), [c.name.lower()])]
    if exact:
        return exact
    # Partial: every word of the phrase must belong to the column name.
    return [c for c in profile if all(_fuzzy_hit({w}, set(_words(c.name))) for w in words)]


def _literal_column(
    columns: list[ColumnView], text: str, *, numeric: bool | None = None
) -> ColumnView | None:
    """A column whose full name is written in the text."""
    for col in columns:
        if numeric is not None and _is_numeric(col.dtype) != numeric:
            continue
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(col.name)}(?![A-Za-z0-9_])", text, re.I):
            return col
    return None


def _starts_group_by(text: str, profile: list[ColumnView]) -> bool:
    """True if the text begins with "by <column>"."""
    m = re.match(r"by\s+(?:the\s+)?(\w+)(?:\s+(\w+))?", text, re.I)
    if not m:
        return False
    first, second = m.group(1), m.group(2)
    phrases = [first] + ([f"{first} {second}"] if second else [])
    return any(_columns_named(p, profile) for p in phrases)


def _read_value(text: str, profile: list[ColumnView]) -> tuple[str, str] | None:
    """Split the text after a comparison into (value, rest of the question).
    None means the value cannot be read safely."""
    quoted = _QUOTED.match(text)
    if quoted:
        value = next(g for g in quoted.groups() if g is not None)
        rest = text[quoted.end() :].strip()
        if rest and not (_CLAUSE_END.match(rest) or _starts_group_by(rest, profile)):
            return None
        return value, rest

    end = _CLAUSE_END.search(text)
    stop = end.start() if end else len(text)
    for by in re.finditer(r"\bby\b", text[:stop], re.I):
        if _starts_group_by(text[by.start() :], profile):
            stop = by.start()
            break
    value = _TRAILER.sub("", text[:stop].strip())
    value = re.sub(r"^the\s+(?=\S)", "", value, flags=re.I)
    if not value or value[0] in "<>=!\"'" or _NOT_A_VALUE_START.match(value):
        return None
    # The first word may be one of these ("In Transit"); later words may not.
    first, _, others = value.partition(" ")
    if (
        _NOT_IN_VALUE.search(others)
        or (not others and first in {"and", "or"})
        or not _plausible_value(value, profile)
    ):
        return None
    return value, text[stop:].strip()


def _has_condition(text: str, profile: list[ColumnView]) -> bool:
    """True if "<column> <comparison>" or a comparison symbol appears."""
    if re.search(r"[<>=]", text):
        return True
    for m in _COMPARISON.finditer(text):
        if (m.group("verb") or "").lower() == "of":
            continue  # "total quantity of shipments" is not a condition
        before = re.findall(r"\w+", text[: m.start()])
        for n in range(1, min(3, len(before)) + 1):
            # "Which region is ..." asks a question; it is not a condition.
            asks = m.group("verb") and len(before) > n and before[-n - 1].lower() in _ASKING
            if not asks and _columns_named(" ".join(before[-n:]), profile):
                return True
    return False


class FakeModel:
    MODEL_ID = registry.FAKE_TEMPLATE_ID

    def __init__(self, scripts: dict[ModelRole, list[Any]] | None = None) -> None:
        self._scripts: dict[ModelRole, deque[Any]] = {
            role: deque(items) for role, items in (scripts or {}).items()
        }

    # ---------------------------------------------------------------- manifest
    def manifest(self) -> dict[str, dict[str, Any]]:
        return {
            role.value: {
                "provider": "fake",
                "model_id": self.MODEL_ID,
                "prompt_version": PROMPT_VERSION,
                "policy_version": POLICY_VERSION,
                "params": {},
            }
            for role in (ModelRole.PLANNER, ModelRole.CODER, ModelRole.REPAIR)
        }

    def _scripted(self, role: ModelRole) -> Any | None:
        queue = self._scripts.get(role)
        return queue.popleft() if queue else None

    def _usage(self, prompt: str, completion: str) -> ModelUsage:
        # Deterministic token estimates x the registry's declared (synthetic)
        # price, so cost attribution flows through the same pipeline as a real
        # provider's reported usage.
        tokens_in = registry.estimate_tokens(prompt)
        tokens_out = registry.estimate_tokens(completion)
        return ModelUsage(
            provider="fake",
            model_id=self.MODEL_ID,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=registry.compute_cost(
                self.MODEL_ID, tokens_in=tokens_in, tokens_out=tokens_out
            ),
        )

    @staticmethod
    def _prompt_text(question: str, profile: list[ColumnView]) -> str:
        return question + " " + " ".join(f"{c.name}:{c.dtype}" for c in profile)

    # -------------------------------------------------------------------- plan
    async def plan(
        self, *, question: str, profile: list[ColumnView]
    ) -> tuple[AnalysisPlan, ModelUsage]:
        prompt = self._prompt_text(question, profile)
        scripted = self._scripted(ModelRole.PLANNER)
        if isinstance(scripted, AnalysisPlan):
            return scripted, self._usage(prompt, scripted.model_dump_json())
        plan = self._plan_from_question(question, profile)
        return plan, self._usage(prompt, plan.model_dump_json())

    def _plan_from_question(self, question: str, profile: list[ColumnView]) -> AnalysisPlan:
        # The filter is parsed first and cut out of the question, so its words
        # cannot pick the operation, target or group.
        original = question
        filt, question, problem = self._parse_filter(question, profile)
        q = question.lower()
        qt = _tokens(question)

        def match(columns: list[ColumnView], *, numeric: bool | None = None) -> ColumnView | None:
            # With a filter, a column written out in full beats a token overlap
            # ("customer_id" must not resolve to "shipment_id").
            literal = _literal_column(columns, question, numeric=numeric) if filt else None
            return literal or _match_column(columns, qt, numeric=numeric)

        def match_group(columns: list[ColumnView]) -> ColumnView | None:
            literal = _literal_column(columns, question, numeric=False) if filt else None
            return literal or _match_group_column(columns, qt)

        def abstain(reason: str) -> AnalysisPlan:
            return _one_step(
                operation=Operation.ABSTAIN,
                answer_kind=AnswerKind.ABSTAIN,
                rationale=reason,
                confidence=0.0,
            )

        if len({c.file for c in profile}) > 1:
            return abstain("the rule-based planner reads one file at a time")
        if problem:
            return abstain(problem)
        plan = self._plan_operation(q, qt, profile, match, match_group, abstain)
        if plan.is_abstain:
            return plan
        if _unexplained_condition(original, question, filt is not None, profile):
            return abstain("part of the question looks like a condition that cannot be applied")
        if filt is None:
            return plan
        step = plan.steps[0].model_copy(update={"filter": filt})
        rationale = f"{plan.rationale}, filtered on {filt.column}"
        return plan.model_copy(update={"steps": [step], "rationale": rationale})

    def _plan_operation(
        self,
        q: str,
        qt: set[str],
        profile: list[ColumnView],
        match: _Matcher,
        match_group: Callable[[list[ColumnView]], ColumnView | None],
        abstain: Callable[[str], AnalysisPlan],
    ) -> AnalysisPlan:
        # Exact-duplicate-row count. Checked early: "duplicate"/"dedupe" should
        # never fall through to another branch's looser keyword match. But a
        # COMPOUND request ("drop duplicates AND fill missing values") asks for
        # more than a count — answering only the duplicate half and silently
        # dropping the rest is not honest, so that still falls through to abstain.
        if any(w in q for w in ("duplicate", "dedupe", "dedup")) and not any(
            w in q for w in ("fill", "impute")
        ):
            return _one_step(
                operation=Operation.DEDUPE,
                answer_kind=AnswerKind.INTEGER_SCALAR,
                rationale="count of exact duplicate rows",
            )

        # "top N" / "N largest" is a RANKED LIST (RANK_TOP_N -> TABLE), never
        # max_by_group (which answers a narrower question: the single
        # most-frequent/-summed group, not a ranking).
        top_n_match = re.search(r"\btop\s+(\d+)\b", q) or re.search(
            r"\b(\d+)\s+(?:largest|smallest|highest|lowest)\b", q
        )
        if top_n_match:
            n = int(top_n_match.group(1))
            group = match_group(profile)
            target_pool = [
                c
                for c in profile
                if (group is None or c.name != group.name) and not _is_identifier_shaped(c.name)
            ]
            target = match(target_pool, numeric=True)
            if group is not None and target is not None and 1 <= n <= 50:
                reducer = "mean" if any(w in q for w in ("average", "mean", "avg")) else "sum"
                return _one_step(
                    operation=Operation.RANK_TOP_N,
                    answer_kind=AnswerKind.TABLE,
                    group_column=group.name,
                    target_column=target.name,
                    group_reducer=reducer,
                    top_n=n,
                    referenced_columns=[group.name, target.name],
                    rationale=f"top {n} {group.name} by {reducer} of {target.name}",
                    confidence=1.0,
                )
            return abstain(
                "a ranked top-N list needs a grouping column and a numeric metric to rank by"
            )

        # Missing / null values.
        if any(w in q for w in ("missing", "null", "empty", "blank")):
            col = match(profile)
            if col is None:
                return abstain("no column in the question matches the dataset schema")
            return _one_step(
                operation=Operation.MISSING_COUNT,
                answer_kind=AnswerKind.INTEGER_SCALAR,
                target_column=col.name,
                referenced_columns=[col.name],
                rationale=f"count missing values in {col.name}",
            )

        # Distinct / unique count.
        if any(w in q for w in ("distinct", "unique")):
            col = match(profile)
            if col is None:
                return abstain("no column matches for a distinct count")
            return _one_step(
                operation=Operation.COUNT_DISTINCT,
                answer_kind=AnswerKind.INTEGER_SCALAR,
                target_column=col.name,
                referenced_columns=[col.name],
                rationale=f"distinct values of {col.name}",
            )

        # Superlative over groups: which <group> has the highest/most <metric>.
        superlative_hi = any(
            w in q for w in ("highest", "largest", "most", "maximum", "top", "greatest")
        )
        superlative_lo = any(w in q for w in ("lowest", "smallest", "least", "minimum", "fewest"))
        if superlative_hi or superlative_lo:
            group = match_group(profile)
            # Exclude the group column itself from the target search: a
            # numeric-coded group (e.g. RegionCode) would otherwise be picked
            # as its own aggregation target when it appears earlier in the
            # dataset's column order than the intended metric.
            target_pool = [
                c
                for c in profile
                if (group is None or c.name != group.name) and not _is_identifier_shaped(c.name)
            ]
            target = match(target_pool, numeric=True)
            if group is not None:
                op = Operation.MAX_BY_GROUP if superlative_hi else Operation.MIN_BY_GROUP
                refs = [group.name] + ([target.name] if target else [])
                return _one_step(
                    operation=op,
                    answer_kind=AnswerKind.CATEGORICAL_SCALAR,
                    group_column=group.name,
                    target_column=target.name if target else None,
                    referenced_columns=refs,
                    rationale=f"{op.value} over {group.name}",
                    confidence=1.0 if target else 0.8,
                )
            return abstain("a superlative question needs a grouping column")

        # Full per-group breakdown ("<metric> by <group>", no superlative word)
        # -> a TABLE answer, one row per group, not one picked winner.
        if " by " in f" {q} ":
            group = match_group(profile)
            # Exclude the group column itself from the target search: a
            # numeric-coded group (e.g. RegionCode) would otherwise be picked
            # as its own aggregation target when it appears earlier in the
            # dataset's column order than the intended metric.
            target_pool = [
                c
                for c in profile
                if (group is None or c.name != group.name) and not _is_identifier_shaped(c.name)
            ]
            target = match(target_pool, numeric=True)
            if group is not None and target is not None:
                reducer = "mean" if any(w in q for w in ("average", "mean", "avg")) else "sum"
                return _one_step(
                    operation=Operation.GROUP_AGGREGATE,
                    answer_kind=AnswerKind.TABLE,
                    group_column=group.name,
                    target_column=target.name,
                    group_reducer=reducer,
                    referenced_columns=[group.name, target.name],
                    rationale=f"{reducer} of {target.name} by {group.name}",
                    confidence=1.0,
                )
            if group is not None:
                return abstain("a group breakdown needs a numeric column to aggregate")

        # Average / mean.
        if any(w in q for w in ("average", "mean", "avg")):
            col = match(profile, numeric=True)
            if col is None:
                return abstain("no numeric column matches for an average")
            return _one_step(
                operation=Operation.MEAN,
                answer_kind=AnswerKind.NUMERIC_SCALAR,
                target_column=col.name,
                referenced_columns=[col.name],
                rationale=f"mean of {col.name}",
            )

        # Total / sum.
        if any(w in q for w in ("total", "sum")):
            col = match(profile, numeric=True)
            if col is None:
                return abstain("no numeric column matches for a total")
            return _one_step(
                operation=Operation.SUM,
                answer_kind=AnswerKind.NUMERIC_SCALAR,
                target_column=col.name,
                referenced_columns=[col.name],
                rationale=f"sum of {col.name}",
            )

        # Plain count: how many / number of.
        if any(w in q for w in ("how many", "number of", "count")):
            return _one_step(
                operation=Operation.COUNT,
                answer_kind=AnswerKind.INTEGER_SCALAR,
                rationale="row count",
            )

        return abstain("the question does not map to a supported analysis")

    @staticmethod
    def _parse_filter(question: str, profile: list[ColumnView]) -> tuple[Filter | None, str, str]:
        """Return (filter, question without the filter clause, abstain reason).

        A condition is never dropped: an unparsed `where`, or a second
        condition, gives a reason to abstain.
        """
        question = _POLITENESS.sub("", question)
        filters: list[Filter] = []
        kept: list[str] = []
        consumed = 0
        for intro in _INTRO.finditer(question):
            if intro.start() < consumed:
                continue
            strict = intro.group(1).lower() in _STRICT_INTROS
            tail = question[intro.end() :]
            columns: list[ColumnView] = []
            for comparison in _COMPARISON.finditer(tail):
                phrase = tail[: comparison.start()].strip()
                if len(phrase.split()) <= 4 and re.fullmatch(r"[\w ]+", phrase):
                    columns = _columns_named(phrase, profile)
                if columns:
                    break
            if not columns:
                if strict:
                    return None, question, "a condition in the question could not be parsed"
                continue
            if len(columns) > 1:
                return None, question, "the filter column is ambiguous"
            column = columns[0]
            parsed = _read_value(tail[comparison.end() :], profile)
            if parsed is None:
                return None, question, "the filter value is missing or has several conditions"
            value, rest = parsed
            if not _text_after_clause_ok(question[: intro.start()], rest, profile):
                return None, question, "text after the filter condition could not be parsed"
            if _is_numeric(column.dtype) and not _NUMBER.fullmatch(value):
                return None, question, f"{column.name} is numeric but the filter value is not"
            if comparison.group("symbol"):
                op = _SYMBOL_COMPARISONS[comparison.group("symbol")]
            elif comparison.group("word"):
                op = _WORD_COMPARISONS[comparison.group("word").lower()]
            else:
                op = "!=" if "not" in comparison.group("verb").lower().split() else "=="
            filters.append(Filter(column=column.name, op=op, value=value))
            kept.append(question[consumed : intro.start()])
            consumed = len(question) - len(rest)

        kept.append(question[consumed:])
        remainder = " ".join(part.strip() for part in kept if part.strip())
        if not filters:
            # A bare symbol ("quantity > 9") is a condition we would otherwise drop.
            if re.search(r"[<>=]", question):
                return None, question, "a condition in the question could not be parsed"
            return None, question, ""
        after = kept[-1].lstrip(" ,.;?!")
        if len(filters) > 1 or _EXTRA_CONDITION.match(after) or _has_condition(remainder, profile):
            return None, question, "only one filter condition is supported"
        return filters[0], remainder, ""

    # -------------------------------------------------------------------- code
    async def code(
        self, *, plan: AnalysisPlan, profile: list[ColumnView]
    ) -> tuple[GeneratedCode, ModelUsage]:
        prompt = plan.model_dump_json()
        scripted = self._scripted(ModelRole.CODER)
        if isinstance(scripted, (GeneratedCode, str)):
            src = scripted.source if isinstance(scripted, GeneratedCode) else scripted
            return GeneratedCode(source=src, explanation="scripted"), self._usage(prompt, src)
        source = generate_source(plan)
        return GeneratedCode(source=source, explanation=plan.rationale), self._usage(prompt, source)

    # ------------------------------------------------------------------ repair
    async def repair(
        self, *, plan: AnalysisPlan, profile: list[ColumnView], prior_code: str, error: str
    ) -> tuple[GeneratedCode, ModelUsage]:
        prompt = plan.model_dump_json() + prior_code + error
        scripted = self._scripted(ModelRole.REPAIR)
        if isinstance(scripted, (GeneratedCode, str)):
            src = scripted.source if isinstance(scripted, GeneratedCode) else scripted
            return GeneratedCode(source=src, explanation="scripted repair"), self._usage(
                prompt, src
            )
        # The template coder is deterministic, so regenerating the same plan
        # yields the same code. That is intentional: a deterministic error will
        # reproduce, the oscillation guard will fire, and the run abstains rather
        # than looping. (A real model would attempt an actual fix here.)
        source = generate_source(plan)
        return GeneratedCode(source=source, explanation="regenerated"), self._usage(prompt, source)


class FakeLiteModel(FakeModel):
    """The tier-1 "cheap" gateway for the two-tier router.

    Deliberately narrower than the reference template model: it plans only the
    simple aggregate shapes (sum / count / mean). Anything else abstains with a
    rationale, which the router's declared policy escalates to tier 2 — so the
    routed pipeline trades extra cost on hard questions for a much cheaper
    happy path, without inventing answers at the cheap tier.
    """

    MODEL_ID = registry.FAKE_LITE_ID

    _LITE_OPS = frozenset({Operation.SUM, Operation.COUNT, Operation.MEAN})

    def _plan_from_question(self, question: str, profile: list[ColumnView]) -> AnalysisPlan:
        plan = super()._plan_from_question(question, profile)
        if plan.operation in self._LITE_OPS or plan.is_abstain:
            return plan
        return _one_step(
            operation=Operation.ABSTAIN,
            answer_kind=AnswerKind.ABSTAIN,
            rationale=f"beyond tier-1 scope ({plan.operation.value})",
            confidence=0.0,
        )
