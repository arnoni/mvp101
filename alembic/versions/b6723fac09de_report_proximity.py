"""Optional client-reported proximity. NULL means no comparison."""

import sqlalchemy as sa

from alembic import op

revision = "b6723fac09de"
down_revision = "d2e8f1a3b5c7"


def upgrade() -> None:
    op.add_column("ugc_reports", sa.Column("device_within_100m", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("ugc_reports", "device_within_100m")
