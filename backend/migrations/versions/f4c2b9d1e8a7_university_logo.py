"""University logo.

Revision ID: f4c2b9d1e8a7
Revises: e7a1c2d3b4f5
"""
from alembic import op
import sqlalchemy as sa

revision = 'f4c2b9d1e8a7'
down_revision = 'e7a1c2d3b4f5'
branch_labels = None
depends_on = None


def _columns():
    return {column['name'] for column in sa.inspect(op.get_bind()).get_columns('universities')}


def upgrade():
    # Идемпотентно: db-sync и create_all могли уже создать колонку.
    if 'logo_url' not in _columns():
        with op.batch_alter_table('universities') as batch:
            batch.add_column(sa.Column('logo_url', sa.String(length=300), nullable=True))


def downgrade():
    if 'logo_url' in _columns():
        with op.batch_alter_table('universities') as batch:
            batch.drop_column('logo_url')
