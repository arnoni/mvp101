from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


async def save_waitlist_signup(
    engine: AsyncEngine,
    *,
    email: str,
    quiet_nearby: bool,
    newly_built_property: bool,
    high_demand_nearby: bool,
) -> None:
    async with engine.begin() as connection:
        await connection.execute(
            text("""
                INSERT INTO waitlist_signups
                    (email, quiet_nearby, newly_built_property, high_demand_nearby)
                VALUES (:email, :quiet_nearby, :newly_built_property, :high_demand_nearby)
                ON CONFLICT (email) DO UPDATE SET
                    quiet_nearby = waitlist_signups.quiet_nearby OR EXCLUDED.quiet_nearby,
                    newly_built_property = (
                        waitlist_signups.newly_built_property OR EXCLUDED.newly_built_property
                    ),
                    high_demand_nearby = (
                        waitlist_signups.high_demand_nearby OR EXCLUDED.high_demand_nearby
                    )
                WHERE (EXCLUDED.quiet_nearby AND NOT waitlist_signups.quiet_nearby)
                   OR (EXCLUDED.newly_built_property AND NOT waitlist_signups.newly_built_property)
                   OR (EXCLUDED.high_demand_nearby AND NOT waitlist_signups.high_demand_nearby)
            """),
            {
                "email": email,
                "quiet_nearby": quiet_nearby,
                "newly_built_property": newly_built_property,
                "high_demand_nearby": high_demand_nearby,
            },
        )
