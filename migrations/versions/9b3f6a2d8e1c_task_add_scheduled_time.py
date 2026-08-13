"""task: add scheduled_time

Revision ID: 9b3f6a2d8e1c
Revises: 7d2e9c1f4a6b
Create Date: 2026-08-13 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '9b3f6a2d8e1c'
down_revision = '7d2e9c1f4a6b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(sa.Column('scheduled_time', sa.Time(), nullable=True))


def downgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.drop_column('scheduled_time')
