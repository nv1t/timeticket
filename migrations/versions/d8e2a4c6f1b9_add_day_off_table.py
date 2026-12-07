"""add day_off table (holidays / sick days excluded from the work quota)

Revision ID: d8e2a4c6f1b9
Revises: b6d3f9a1c8e5
Create Date: 2026-12-07 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd8e2a4c6f1b9'
down_revision = 'b6d3f9a1c8e5'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('day_off',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('day_off', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_day_off_day'), ['day'], unique=True)


def downgrade():
    with op.batch_alter_table('day_off', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_day_off_day'))
    op.drop_table('day_off')
