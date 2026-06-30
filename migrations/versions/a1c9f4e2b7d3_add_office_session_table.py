"""add office_session table

Revision ID: a1c9f4e2b7d3
Revises: 6e3645ce4327
Create Date: 2026-06-30 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a1c9f4e2b7d3'
down_revision = '6e3645ce4327'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('office_session',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('start_at', sa.DateTime(), nullable=False),
    sa.Column('end_at', sa.DateTime(), nullable=True),
    sa.Column('note', sa.String(length=500), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade():
    op.drop_table('office_session')
