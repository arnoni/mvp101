"""Regression checks for repeat Premium waitlist signups."""

import asyncio
import sqlite3
from contextlib import asynccontextmanager

from app.services.waitlist import save_waitlist_signup


def test_repeat_signup_adds_interests_without_resetting_signup_time():
    database = sqlite3.connect(":memory:")
    database.execute("""
        CREATE TABLE waitlist_signups (
            email TEXT PRIMARY KEY,
            quiet_nearby BOOLEAN NOT NULL,
            newly_built_property BOOLEAN NOT NULL,
            high_demand_nearby BOOLEAN NOT NULL,
            created_at TEXT NOT NULL DEFAULT '2026-01-01 00:00:00'
        )
    """)

    class Connection:
        async def execute(self, statement, parameters):
            database.execute(str(statement), parameters)

    class Engine:
        @asynccontextmanager
        async def begin(self):
            yield Connection()

    engine = Engine()
    email = "visitor@example.com"

    async def signup(quiet, newly_built, high_demand):
        await save_waitlist_signup(
            engine,
            email=email,
            quiet_nearby=quiet,
            newly_built_property=newly_built,
            high_demand_nearby=high_demand,
        )
        return database.execute("""
            SELECT quiet_nearby, newly_built_property, high_demand_nearby, created_at
            FROM waitlist_signups WHERE email = ?
        """, (email,)).fetchone()

    first = asyncio.run(signup(False, False, False))
    assert first[:3] == (False, False, False)

    second = asyncio.run(signup(True, False, False))
    assert second[:3] == (True, False, False)
    assert second[3] == first[3]

    third = asyncio.run(signup(False, True, True))
    assert third[:3] == (True, True, True)
    assert third[3] == first[3]

    assert asyncio.run(signup(False, False, False)) == third
    assert database.execute("SELECT COUNT(*) FROM waitlist_signups").fetchone()[0] == 1
    database.close()
