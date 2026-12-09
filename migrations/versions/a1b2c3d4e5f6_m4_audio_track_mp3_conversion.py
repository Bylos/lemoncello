"""M4: audio_tracks.converted_storage_path — MIDI tracks rendered to MP3 by the worker

alphaTab (npm bundle) has no MIDI file importer, so a MIDI audio track attached to a
PDF is converted to MP3 by the conversion worker (MuseScore headless subprocess, GPL
containment unchanged) and played through the native <audio> element.

Revision ID: a1b2c3d4e5f6
Revises: f8d2444dd313
Create Date: 2026-12-08 22:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = 'f8d2444dd313'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'audio_tracks',
        sa.Column('converted_storage_path', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('audio_tracks', 'converted_storage_path')
