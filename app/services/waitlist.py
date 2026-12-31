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
                ON CONFLICT (email) DO NOTHING
            """),
            {
                "email": email,
                "quiet_nearby": quiet_nearby,
                "newly_built_property": newly_built_property,
                "high_demand_nearby": high_demand_nearby,
            },
        )
