"""project: add category (table + FK, with color inheritance)

Revision ID: f3a7d9e2b1c6
Revises: c4a8f1d6b9e2
Create Date: 2026-08-14 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f3a7d9e2b1c6'
down_revision = 'c4a8f1d6b9e2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'category',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('color', sa.String(length=20), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )

    with op.batch_alter_table('project', schema=None) as batch_op:
        batch_op.add_column(sa.Column('category_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_project_category_id', 'category', ['category_id'], ['id']
        )

    conn = op.get_bind()
    has_string_category = 'category' in [c['name'] for c in sa.inspect(conn).get_columns('project')]
    if has_string_category:
        names = conn.exec_driver_sql(
            "SELECT DISTINCT category FROM project WHERE category IS NOT NULL AND category != ''"
        ).fetchall()
        for (name,) in names:
            conn.exec_driver_sql(
                "INSERT INTO category (name, color) VALUES (?, '#4f46e5')", (name,)
            )
            cat_id = conn.exec_driver_sql(
                "SELECT id FROM category WHERE name = ?", (name,)
            ).fetchone()[0]
            conn.exec_driver_sql(
                "UPDATE project SET category_id = ? WHERE category = ?", (cat_id, name)
            )
        with op.batch_alter_table('project', schema=None) as batch_op:
            batch_op.drop_column('category')


def downgrade():
    with op.batch_alter_table('project', schema=None) as batch_op:
        batch_op.add_column(sa.Column('category', sa.String(length=60), nullable=True))
        batch_op.drop_constraint('fk_project_category_id', type_='foreignkey')
        batch_op.drop_column('category_id')
    op.drop_table('category')
