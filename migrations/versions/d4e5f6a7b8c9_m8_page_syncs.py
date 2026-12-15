"""M8: page_syncs - audio <-> PDF page sync markers (composite PK, cascades on score/track delete)

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-15 21:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "page_syncs",
        sa.Column("score_id", sa.UUID(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("audio_track_id", sa.UUID(), nullable=False),
        sa.Column("time_seconds", sa.Float(), nullable=False),
        sa.Column("set_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["audio_track_id"], ["audio_tracks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["score_id"], ["scores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["set_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("score_id", "page_number", "audio_track_id"),
    )
    op.create_index("ix_page_syncs_track", "page_syncs", ["audio_track_id"])


def downgrade() -> None:
    op.drop_index("ix_page_syncs_track", table_name="page_syncs")
    op.drop_table("page_syncs")
