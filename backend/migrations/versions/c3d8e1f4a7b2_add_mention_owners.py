"""add mention owners

Who a recommending page says it belongs to (author, site name, its own YouTube
channels), so a page linking its owner's own video counts as promotion
(app/ownership.py).

Revision ID: c3d8e1f4a7b2
Revises: b5f0c3a7d921
Create Date: 2026-12-08 12:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c3d8e1f4a7b2'
down_revision: Union[str, None] = 'b5f0c3a7d921'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('mentions', sa.Column('owners', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=True))


def downgrade() -> None:
    op.drop_column('mentions', 'owners')
