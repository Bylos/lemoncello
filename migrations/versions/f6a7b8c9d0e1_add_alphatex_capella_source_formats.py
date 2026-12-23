"""Add the alphatex and capella source formats (native alphaTab import, no conversion).

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-21 23:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # source_files.format is a native PostgreSQL enum: new labels can only be added
    # with ALTER TYPE ... ADD VALUE (no table rewrite needed).
    op.execute("ALTER TYPE source_format ADD VALUE IF NOT EXISTS 'alphatex'")
    op.execute("ALTER TYPE source_format ADD VALUE IF NOT EXISTS 'capella'")


def downgrade() -> None:
    # PostgreSQL cannot drop enum values; removing them would require recreating the
    # type and rewriting the column. Irreversible by design.
    pass
