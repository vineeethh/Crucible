"""Allow the challenge and revision steps in agent attempts.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-24

The agent graph records `challenge` (metamorphic re-execution), `revise_plan`
and `revise_code` attempts, but the check constraint still listed only the
Phase 8 kinds, so Postgres rejected the insert and the run crashed.
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

OLD_ATTEMPT_KINDS = ("plan", "code", "execute", "repair", "verify", "route", "cache")
ADDED_ATTEMPT_KINDS = ("challenge", "revise_plan", "revise_code")
_CONSTRAINT = "ck_agent_attempts_kind_valid"


def _in_list(kinds: tuple[str, ...]) -> str:
    return "kind IN (" + ", ".join(f"'{k}'" for k in kinds) + ")"


def _replace_constraint(kinds: tuple[str, ...]) -> None:
    # Raw SQL: the naming convention would double-prefix the constraint name.
    op.execute(f"ALTER TABLE agent_attempts DROP CONSTRAINT IF EXISTS {_CONSTRAINT}")
    op.execute(f"ALTER TABLE agent_attempts ADD CONSTRAINT {_CONSTRAINT} CHECK ({_in_list(kinds)})")


def upgrade() -> None:
    _replace_constraint((*OLD_ATTEMPT_KINDS, *ADDED_ATTEMPT_KINDS))


def downgrade() -> None:
    # Rows of the added kinds cannot satisfy the older constraint.
    op.execute(f"DELETE FROM agent_attempts WHERE {_in_list(ADDED_ATTEMPT_KINDS)}")
    _replace_constraint(OLD_ATTEMPT_KINDS)
