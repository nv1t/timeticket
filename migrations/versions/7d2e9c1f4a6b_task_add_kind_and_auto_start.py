"""task: add kind and auto_start

Revision ID: 7d2e9c1f4a6b
Revises: a1c9f4e2b7d3
Create Date: 2026-08-13 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7d2e9c1f4a6b'
down_revision = 'a1c9f4e2b7d3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('auto_start', sa.Boolean(), nullable=True))

    op.execute("UPDATE task SET kind = 'task' WHERE kind IS NULL")


def downgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.drop_column('auto_start')
        batch_op.drop_column('kind')
