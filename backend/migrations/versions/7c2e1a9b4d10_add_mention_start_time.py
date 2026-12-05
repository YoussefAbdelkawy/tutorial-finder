"""add mention start time

Revision ID: 7c2e1a9b4d10
Revises: 345fa63c34fb
Create Date: 2026-12-05 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7c2e1a9b4d10'
down_revision: Union[str, None] = '345fa63c34fb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('mentions', sa.Column('start_s', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('mentions', 'start_s')
