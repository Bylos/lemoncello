"""Add the musicxml source format (native MusicXML import, read directly by alphaTab).

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-21 22:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # source_files.format is a native PostgreSQL enum: a new label can only be added
    # with ALTER TYPE ... ADD VALUE (no table rewrite needed).
    op.execute("ALTER TYPE source_format ADD VALUE IF NOT EXISTS 'musicxml'")


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value; removing it would require recreating the
    # type and rewriting the column. Irreversible by design.
    pass
