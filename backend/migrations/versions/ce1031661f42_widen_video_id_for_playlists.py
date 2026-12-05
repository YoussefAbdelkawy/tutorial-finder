"""widen video_id for playlists

video_id now holds either an 11-character video ID or a playlist ID (up to 64).
Downgrading fails while playlist IDs are stored; delete those rows first.

Revision ID: ce1031661f42
Revises: db93d2257edf
Create Date: 2026-12-05 18:12:17.745437

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ce1031661f42'
down_revision: Union[str, None] = 'db93d2257edf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('mentions', 'video_id',
               existing_type=sa.VARCHAR(length=11),
               type_=sa.String(length=64),
               existing_nullable=False)
    op.alter_column('search_results', 'video_id',
               existing_type=sa.VARCHAR(length=11),
               type_=sa.String(length=64),
               existing_nullable=False)
    op.alter_column('videos', 'video_id',
               existing_type=sa.VARCHAR(length=11),
               type_=sa.String(length=64),
               existing_nullable=False)


def downgrade() -> None:
    op.alter_column('videos', 'video_id',
               existing_type=sa.String(length=64),
               type_=sa.VARCHAR(length=11),
               existing_nullable=False)
    op.alter_column('search_results', 'video_id',
               existing_type=sa.String(length=64),
               type_=sa.VARCHAR(length=11),
               existing_nullable=False)
    op.alter_column('mentions', 'video_id',
               existing_type=sa.String(length=64),
               type_=sa.VARCHAR(length=11),
               existing_nullable=False)
