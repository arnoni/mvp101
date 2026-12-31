"""Create the Premium waitlist."""

import sqlalchemy as sa

from alembic import op

revision = "f61d9e24ab30"
down_revision = "d2e8f1a3b5c7"
branch_labels = ("premium_waitlist",)


def upgrade() -> None:
    op.create_table(
        "waitlist_signups",
        sa.Column("email", sa.String(254), primary_key=True),
        sa.Column("quiet_nearby", sa.Boolean(), nullable=False),
        sa.Column("newly_built_property", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quiet_nearby OR newly_built_property", name="waitlist_has_interest"),
    )


def downgrade() -> None:
    op.drop_table("waitlist_signups")
