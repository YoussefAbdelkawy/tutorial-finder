"""widen video_id for books, courses, articles and repos

video_id now also holds resource IDs such as "course:coursera.org/learn/machine-learning"
(app/resources.py), which can be longer than 64 characters.
Downgrading fails while longer IDs are stored; delete those rows first.

Revision ID: b5f0c3a7d921
Revises: 4e8a2c1d9f05
Create Date: 2026-12-07 11:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b5f0c3a7d921'
down_revision: Union[str, None] = '4e8a2c1d9f05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ('mentions', 'search_results', 'videos')


def upgrade() -> None:
    for table in TABLES:
        op.alter_column(table, 'video_id', existing_type=sa.String(length=64), type_=sa.String(length=255),
                        existing_nullable=False)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.alter_column(table, 'video_id', existing_type=sa.String(length=255), type_=sa.String(length=64),
                        existing_nullable=False)
