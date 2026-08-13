"""task: add recurrence_interval and recurrence_weekdays

Revision ID: c4a8f1d6b9e2
Revises: 9b3f6a2d8e1c
Create Date: 2026-08-13 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4a8f1d6b9e2'
down_revision = '9b3f6a2d8e1c'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(sa.Column('recurrence_interval', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('recurrence_weekdays', sa.String(length=20), nullable=True))

    op.execute("UPDATE task SET recurrence_interval = 1 WHERE recurrence_interval IS NULL")


def downgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.drop_column('recurrence_weekdays')
        batch_op.drop_column('recurrence_interval')
