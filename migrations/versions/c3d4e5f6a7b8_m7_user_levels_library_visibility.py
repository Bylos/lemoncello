"""M7: global user levels (guest/standard/admin) from is_admin + library visibility grants

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-20 10:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: replace the M1 per-library role model with global user
    levels and an explicit library visibility grant list."""
    # Explicit CREATE TYPE: op.add_column does not create a PG enum by itself.
    op.execute("CREATE TYPE user_level AS ENUM ('guest', 'standard', 'admin')")
    user_level = sa.Enum('guest', 'standard', 'admin', name='user_level', create_type=False)
    op.add_column(
        'users',
        sa.Column('level', user_level, server_default='standard', nullable=False),
    )
    # is_admin=true -> admin, everything else -> standard (then default for new rows: guest).
    op.execute("UPDATE users SET level = 'admin' WHERE is_admin")
    op.alter_column('users', 'level', server_default='guest')
    op.drop_column('users', 'is_admin')

    op.add_column(
        'libraries',
        sa.Column('is_restricted', sa.Boolean(), server_default='false', nullable=False),
    )
    op.create_table(
        'library_user_grants',
        sa.Column('library_id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('library_id', 'user_id'),
    )
    op.create_index(
        'ix_library_user_grants_user', 'library_user_grants', ['user_id'], unique=False
    )

    # The per-library guest/manager/owner roles are superseded by the global levels.
    op.drop_index('ix_library_roles_user', table_name='library_roles')
    op.drop_table('library_roles')
    # drop_table does not drop the PG enum type.
    sa.Enum(name='library_role').drop(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table(
        'library_roles',
        sa.Column('library_id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column(
            'role',
            sa.Enum('guest', 'manager', 'owner', name='library_role'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('library_id', 'user_id'),
    )
    op.create_index('ix_library_roles_user', 'library_roles', ['user_id'], unique=False)

    op.drop_index('ix_library_user_grants_user', table_name='library_user_grants')
    op.drop_table('library_user_grants')
    op.drop_column('libraries', 'is_restricted')

    op.add_column(
        'users', sa.Column('is_admin', sa.Boolean(), server_default='false', nullable=False)
    )
    op.execute("UPDATE users SET is_admin = true WHERE level = 'admin'")
    op.drop_column('users', 'level')
    sa.Enum(name='user_level').drop(op.get_bind(), checkfirst=True)
