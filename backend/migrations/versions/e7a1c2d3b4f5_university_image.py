"""University cover image.

Revision ID: e7a1c2d3b4f5
Revises: d9e2710c5f86
"""
from alembic import op
import sqlalchemy as sa

revision = 'e7a1c2d3b4f5'
down_revision = 'd9e2710c5f86'
branch_labels = None
depends_on = None


def _columns():
    return {column['name'] for column in sa.inspect(op.get_bind()).get_columns('universities')}


def upgrade():
    # Идемпотентно, как и соседние миграции: db-sync и create_all могли уже создать колонку.
    if 'image_url' not in _columns():
        with op.batch_alter_table('universities') as batch:
            batch.add_column(sa.Column('image_url', sa.String(length=300), nullable=True))


def downgrade():
    if 'image_url' in _columns():
        with op.batch_alter_table('universities') as batch:
            batch.drop_column('image_url')
