"""task: add external_uid

Revision ID: e1f5b7a3c9d4
Revises: c4a8f1d6b9e2
Create Date: 2026-08-13 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e1f5b7a3c9d4'
down_revision = 'c4a8f1d6b9e2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(sa.Column('external_uid', sa.String(length=255), nullable=True))
        batch_op.create_index('ix_task_external_uid', ['external_uid'], unique=False)


def downgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.drop_index('ix_task_external_uid')
        batch_op.drop_column('external_uid')
