"""recompute video summaries

Summaries now skip disclaimers, keyword lists and title repeats. Clearing them
makes each video's metadata (and summary) be fetched again the next time it
shows up in a search (see youtube_meta._is_fresh).

Revision ID: 4e8a2c1d9f05
Revises: 9b1d4e7f2a63
Create Date: 2026-12-06 14:15:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '4e8a2c1d9f05'
down_revision: Union[str, None] = '9b1d4e7f2a63'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE videos SET summary = NULL")


def downgrade() -> None:
    pass  # summaries are rebuilt on the next fetch either way
