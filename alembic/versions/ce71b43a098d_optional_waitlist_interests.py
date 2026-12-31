"""Allow Premium waitlist signups with no selected features."""

from alembic import op

revision = "ce71b43a098d"
down_revision = "a5317c9f26db"


def upgrade() -> None:
    op.drop_constraint("waitlist_has_interest", "waitlist_signups", type_="check")


def downgrade() -> None:
    # Rollback must fail if it would invalidate an existing signup.
    op.create_check_constraint(
        "waitlist_has_interest",
        "waitlist_signups",
        "quiet_nearby OR newly_built_property OR high_demand_nearby",
    )
