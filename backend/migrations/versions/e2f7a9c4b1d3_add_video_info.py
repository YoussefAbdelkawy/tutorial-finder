"""add videos.info

Extra details for results that aren't YouTube videos. For a book: authors,
year, pages, the reader rating and how many rated it, and a short blurb
(app/book_info.py).

Revision ID: e2f7a9c4b1d3
Revises: d9a4b6c2e8f1
Create Date: 2026-12-10 16:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'e2f7a9c4b1d3'
down_revision: Union[str, None] = 'd9a4b6c2e8f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('videos', sa.Column('info', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=True))


def downgrade() -> None:
    op.drop_column('videos', 'info')
