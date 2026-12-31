"""Add high-demand areas to the Premium waitlist survey."""

import sqlalchemy as sa

from alembic import op

revision = "a5317c9f26db"
down_revision = "f61d9e24ab30"


def upgrade() -> None:
    op.add_column(
        "waitlist_signups",
        sa.Column("high_demand_nearby", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.drop_constraint("waitlist_has_interest", "waitlist_signups", type_="check")
    op.create_check_constraint(
        "waitlist_has_interest",
        "waitlist_signups",
        "quiet_nearby OR newly_built_property OR high_demand_nearby",
    )


def downgrade() -> None:
    # Restore the two-option constraint before dropping the column so a
    # high-demand-only signup prevents rollback instead of being discarded.
    op.drop_constraint("waitlist_has_interest", "waitlist_signups", type_="check")
    op.create_check_constraint(
        "waitlist_has_interest", "waitlist_signups", "quiet_nearby OR newly_built_property"
    )
    op.drop_column("waitlist_signups", "high_demand_nearby")
