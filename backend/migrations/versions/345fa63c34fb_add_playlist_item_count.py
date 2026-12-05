"""add playlist item count

Revision ID: 345fa63c34fb
Revises: ce1031661f42
Create Date: 2026-12-05 18:24:34.418902

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '345fa63c34fb'
down_revision: Union[str, None] = 'ce1031661f42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('videos', sa.Column('item_count', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('videos', 'item_count')
