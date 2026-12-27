"""Allow the second solution in agent attempts.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-27

With AGENT_SOLVE_TWICE the agent records a `second_solution` attempt.
"""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD_ATTEMPT_KINDS = (
    "plan",
    "code",
    "execute",
    "repair",
    "verify",
    "route",
    "cache",
    "challenge",
    "revise_plan",
    "revise_code",
)
_CONSTRAINT = "ck_agent_attempts_kind_valid"


def _replace_constraint(kinds: tuple[str, ...]) -> None:
    # Raw SQL: the naming convention would double-prefix the constraint name.
    allowed = ", ".join(f"'{k}'" for k in kinds)
    op.execute(f"ALTER TABLE agent_attempts DROP CONSTRAINT IF EXISTS {_CONSTRAINT}")
    op.execute(
        f"ALTER TABLE agent_attempts ADD CONSTRAINT {_CONSTRAINT} CHECK (kind IN ({allowed}))"
    )


def upgrade() -> None:
    _replace_constraint((*OLD_ATTEMPT_KINDS, "second_solution"))


def downgrade() -> None:
    # Rows of the added kind cannot satisfy the older constraint.
    op.execute("DELETE FROM agent_attempts WHERE kind = 'second_solution'")
    _replace_constraint(OLD_ATTEMPT_KINDS)
