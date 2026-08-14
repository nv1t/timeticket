"""task: add auto_stop_meeting

Revision ID: b6d3f9a1c8e5
Revises: a1c5e8f2d4b7
Create Date: 2026-08-14 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b6d3f9a1c8e5'
down_revision = 'a1c5e8f2d4b7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('auto_stop_meeting', sa.Boolean(), nullable=True, server_default=sa.true())
        )


def downgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.drop_column('auto_stop_meeting')
