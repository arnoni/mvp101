from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import get_waitlist_engine
from app.services.waitlist import save_waitlist_signup
from app.utils.rate_limits import normalize_email
from app.utils.security import get_client_ip, protect_mutation, verify_turnstile

router = APIRouter()
logger = structlog.get_logger(__name__)


class WaitlistRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: Annotated[EmailStr, Field(max_length=254)]
    interests: Annotated[
        set[Literal["quiet_nearby", "newly_built_property", "high_demand_nearby"]],
        Field(max_length=3),
    ] = Field(default_factory=set)
    consent: Literal[True]
    turnstile_token: Annotated[str, Field(min_length=1, max_length=2048)]


class WaitlistResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    joined: Literal[True] = True


@router.post("/waitlist", dependencies=[Depends(protect_mutation)])
async def join_waitlist(
    payload: WaitlistRequest,
    request: Request,
    engine: Annotated[AsyncEngine, Depends(get_waitlist_engine)],
) -> WaitlistResponse:
    verified = await verify_turnstile(
        payload.turnstile_token,
        client_ip=get_client_ip(request),
        source="premium_waitlist",
        origin=request.headers.get("origin"),
        hostname=request.url.hostname,
        use_cache=False,
    )
    if not verified:
        raise HTTPException(403, "Please complete a fresh security check.")

    try:
        await save_waitlist_signup(
            engine,
            email=normalize_email(payload.email),
            quiet_nearby="quiet_nearby" in payload.interests,
            newly_built_property="newly_built_property" in payload.interests,
            high_demand_nearby="high_demand_nearby" in payload.interests,
        )
    except SQLAlchemyError as exc:
        logger.error("waitlist_write_failed", error_class=type(exc).__name__)
        raise HTTPException(503, "Waitlist is temporarily unavailable.") from None
    return WaitlistResponse()
