"""M3 playback_settings: per-user per-score playback settings (mixer, tempo, zoom)

Revision ID: f8d2444dd313
Revises: bdc7337ccc0c
Create Date: 2026-12-20 10:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f8d2444dd313'
down_revision: Union[str, Sequence[str], None] = 'bdc7337ccc0c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('playback_settings',
    sa.Column('score_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['score_id'], ['scores.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('score_id', 'user_id')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('playback_settings')
