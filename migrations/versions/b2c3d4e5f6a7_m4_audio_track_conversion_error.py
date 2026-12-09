"""M4: audio_tracks.conversion_error — readable error when the MIDI -> MP3 rendering fails

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-09 17:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'audio_tracks',
        sa.Column('conversion_error', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('audio_tracks', 'conversion_error')
