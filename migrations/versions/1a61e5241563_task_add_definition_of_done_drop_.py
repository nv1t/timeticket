"""task: add definition_of_done, drop subtasks/parent_id

Revision ID: 1a61e5241563
Revises: 26c74ba4f021
Create Date: 2026-06-18 15:14:23.839629

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '1a61e5241563'
down_revision = '26c74ba4f021'
branch_labels = None
depends_on = None


def upgrade():
    # Batch mode recreates the table on SQLite, so dropping the column also
    # drops its (unnamed) self-referential foreign key.
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(sa.Column('definition_of_done', sa.Text(), nullable=True))
        batch_op.drop_column('parent_id')


def downgrade():
    with op.batch_alter_table('task', schema=None) as batch_op:
        batch_op.add_column(sa.Column('parent_id', sa.INTEGER(), nullable=True))
        batch_op.drop_column('definition_of_done')
