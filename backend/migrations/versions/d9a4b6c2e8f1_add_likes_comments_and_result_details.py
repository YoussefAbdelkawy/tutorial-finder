"""add likes, comment totals and result details

videos.like_count and videos.comment_count come from YouTube's statistics.
search_results.details holds the viewer comment counts behind a card's
"why" line (how many said it worked, had problems, and how many were read)
and the quotes past the first few.

Revision ID: d9a4b6c2e8f1
Revises: c3d8e1f4a7b2
Create Date: 2026-12-08 13:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd9a4b6c2e8f1'
down_revision: Union[str, None] = 'c3d8e1f4a7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('videos', sa.Column('like_count', sa.BigInteger(), nullable=True))
    op.add_column('videos', sa.Column('comment_count', sa.BigInteger(), nullable=True))
    op.add_column('search_results', sa.Column('details', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'),
                                              nullable=True))


def downgrade() -> None:
    op.drop_column('search_results', 'details')
    op.drop_column('videos', 'comment_count')
    op.drop_column('videos', 'like_count')
