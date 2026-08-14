"""task: add last_auto_start_at (server-side auto-start dedup)

Revision ID: a1c5e8f2d4b7
Revises: f3a7d9e2b1c6
Create Date: 2026-08-14 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a1c5e8f2d4b7'
down_revision = 'f3a7d9e2b1c6'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(sa.Column('last_auto_start_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.drop_column('last_auto_start_at')
