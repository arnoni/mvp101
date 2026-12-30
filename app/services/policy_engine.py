from enum import Enum
from typing import Optional, Protocol
from dataclasses import dataclass
from fastapi import Request, HTTPException, status
from app.core.config import settings
from app.utils.security import verify_turnstile, get_client_ip, is_turnstile_verified
from app.models.dto import ErrorResponse
from app.services.quota_repository import QuotaRepository
from pydantic import BaseModel, validate_call, ConfigDict
from app.services.entitlement_service import TierStatus
import structlog

logger = structlog.get_logger(__name__)
MONITORED_QUOTA_EMAIL = "dilldrillteam@gmail.com"

# --- Contracts ---

class PolicyVerdict(str, Enum):
    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    CHALLENGE_REQUIRED = "CHALLENGE_REQUIRED"

class FrictionType(str, Enum):
    TURNSTILE = "TURNSTILE"

class RequestContext(BaseModel):
    anon_id: str
    paid_tier: TierStatus
    area_code: str
    client_ip: str | None
    turnstile_token: Optional[str] = None
    user_id: Optional[str] = None
    entitlement_stale: bool = False
    daily_limit: int = 3
    user_agent: Optional[str] = None

class PolicyDecision(BaseModel):
    verdict: PolicyVerdict
    quota_remaining: int
    max_results: int
    friction_type: Optional[FrictionType] = None
    retry_after: Optional[int] = None # Seconds

class QuotaInterface(Protocol):
    """Abstract interface for checking usage."""
    async def get_usage(self, key: str, redis_op: Optional[str] = None) -> int: ...
    async def check_available(self, key: str, max_limit: int, redis_op: Optional[str] = None) -> bool: ...
    async def check_and_consume(
        self,
        key: str,
        daily_limit: int,
        ttl: int = 86400,
        idempotency_key: Optional[str] = None,
        redis_op: Optional[str] = None,
    ) -> tuple[bool, int]: ...


# --- Policy Engine ---

class PolicyEngine:
    """
    Centralize all 'can I proceed?' logic.
    """
    
    # Policy Constants
    FREE_TIER_RESULTS = 1
    PAID_TIER_RESULTS = 5
    
    def __init__(self, quota_repo: QuotaInterface):
        self.quota_repo = quota_repo

    @staticmethod
    @validate_call
    def get_quota_key(user_id: Optional[str], anon_id: str, tier: TierStatus, entitlement_stale: bool) -> str:
        from app.core.keys import KeyBuilder
        
        # STRICT RULE: If tier is PAID and entitlement is not stale -> user_id
        if tier in {TierStatus.SIMULATED_PAID, TierStatus.PASS_1_DAY, TierStatus.PASS_3_DAY} and not entitlement_stale and user_id:
             return KeyBuilder.quota_rolling24h("paid", user_id)
        
        # Fallback to anon_id
        return KeyBuilder.quota_rolling24h("anon", anon_id)


    @validate_call
    async def evaluate(self, context: RequestContext) -> PolicyDecision:
        """
        Evaluates the request context against policy rules.
        """
        
        # 1. Determine Limits based on Tier
        limit = max(1, int(context.daily_limit))
        max_results = self.FREE_TIER_RESULTS
        
        if context.paid_tier in {TierStatus.SIMULATED_PAID, TierStatus.PASS_1_DAY, TierStatus.PASS_3_DAY}:
            max_results = self.PAID_TIER_RESULTS
            
        # Keep the legacy numeric fields at their unused balance while quotas are off.
        quota_remaining = limit
        if settings.DAILY_QUOTAS_ENABLED:
            quota_key = self.get_quota_key(
                context.user_id, context.anon_id, context.paid_tier, context.entitlement_stale
            )
            try:
                current_usage = await self.quota_repo.get_usage(quota_key, redis_op="quota_check")
            except RuntimeError:
                # Status evaluation is advisory. The quota write still fails closed.
                current_usage = 0

            quota_remaining = max(0, limit - current_usage)
            if current_usage >= limit:
                return PolicyDecision(
                    verdict=PolicyVerdict.BLOCK,
                    quota_remaining=0,
                    max_results=max_results,
                    retry_after=3600 * 24,
                )
            
        # 3. Friction / Turnstile Check
        # If policy demands Turnstile provided, check if it's there?
        # The TDD says: "Do not perform Turnstile validation here; only signal if it was required but missing."
        # For now, we can say Turnstile is required for all Free Tier requests to prevent scraping?
        # Or maybe only if usage > X?
        # Let's enforce Turnstile for ALL requests in this MVP phase as per TDD "Turnstile ... as escalation".
        # Actually TDD says "PoW as first friction... Turnstile as escalation".
        # But Phase 6.2 says "Decision: PoW is deferred. Implementation: PolicyEngine returns friction_type=TURNSTILE only."
        # So we always request Turnstile if not present, or maybe just return it as a friction type.
        
        # New Rule: If context.turnstile_token is missing, we require it.
        # But wait, the client should send it. If valid, the Route verifies it.
        # The PolicyEngine just says "I need 'CHALLENGE_REQUIRED' if I don't see a valid signal".
        # But "valid signal" verification happens in Route?
        # "Logic: ... Return Decision. Do not perform Turnstile validation here; only signal if it was required but missing."
        
        # So: if context.turnstile_token provided?
        # The context just has the token string. We don't verify it here.
        # If the ROUTE has already verified it, maybe it passes a flag `turnstile_verified=True`?
        # The TDD input contract says `turnstile_token (optional str)`.
        
        # New Rule: Only challenge if token is missing AND not recently verified
        if not context.turnstile_token and context.paid_tier == TierStatus.FREE:
            turnstile_anon_id = context.anon_id if context.anon_id != "unknown_anon" else None
            already_ok = await is_turnstile_verified(
                anon_id=turnstile_anon_id,
                client_ip=context.client_ip,
                user_agent=context.user_agent,
            )
            if not already_ok:
                return PolicyDecision(
                    verdict=PolicyVerdict.CHALLENGE_REQUIRED,
                    quota_remaining=quota_remaining,
                    max_results=max_results,
                    friction_type=FrictionType.TURNSTILE
                )
            
        # If we are here, we are good to go (assuming token is valid, which Route checks).
        return PolicyDecision(
            verdict=PolicyVerdict.ALLOW,
            quota_remaining=quota_remaining,
            max_results=max_results
        )

@dataclass
class GateResult:
    decision: PolicyDecision
    remaining_after: int
    admin_bypass: bool
    quota_key: Optional[str] = None
    quota_limit: int = 0

@validate_call(config=ConfigDict(arbitrary_types_allowed=True))
async def run_gate(
    request: Request,
    data_turnstile_token: Optional[str],
    policy_engine: "PolicyEngine",
    quota_repo: QuotaRepository,
    anon_id: str,
    user_id: Optional[str],
    tier: TierStatus,
    daily_limit: int,
    entitlement_stale: bool,
    area_code: str,
    force_turnstile_required: bool = False,
    disallow_admin_bypass: bool = False,
    consume_quota: bool = True,
) -> GateResult:
    actor_email = ((getattr(request.state, "user_email", None) or "")).lower()
    monitor_quota = actor_email == MONITORED_QUOTA_EMAIL
    admin_hdr = request.headers.get("X-Admin-Auth")
    admin_bypass = bool(settings.ADMIN_BYPASS_TOKEN and admin_hdr and admin_hdr == settings.ADMIN_BYPASS_TOKEN)
    if disallow_admin_bypass:
        admin_bypass = False

    client_ip = get_client_ip(request)
    context = RequestContext(
        anon_id=anon_id,
        paid_tier=tier,
        area_code=area_code,
        client_ip=client_ip,
        turnstile_token=data_turnstile_token,
        user_id=user_id,
        entitlement_stale=entitlement_stale,
        daily_limit=daily_limit,
        user_agent=request.headers.get("user-agent"),
    )

    if admin_bypass:
        decision = PolicyDecision(verdict=PolicyVerdict.ALLOW, quota_remaining=999, max_results=5)
        return GateResult(decision=decision, remaining_after=decision.quota_remaining or 999, admin_bypass=True, quota_key=None, quota_limit=999)

    decision = await policy_engine.evaluate(context)

    if decision.verdict == PolicyVerdict.BLOCK:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=ErrorResponse(
                error="FREE_DAILY_QUOTA_EXCEEDED",
                detail="You've used today's free checks. Try again tomorrow or join research access.",
                retry_after_seconds=decision.retry_after,
                quota_remaining=decision.quota_remaining,
                error_id=getattr(request.state, "request_id", None),
            ).model_dump(),
        )

    if decision.verdict == PolicyVerdict.CHALLENGE_REQUIRED or force_turnstile_required:
        if not data_turnstile_token:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ErrorResponse(
                    error="TURNSTILE_REQUIRED",
                    detail="Verification required.",
                    quota_remaining=decision.quota_remaining,
                    error_id=getattr(request.state, "request_id", None),
                ).model_dump(),
            )
        ok = await verify_turnstile(
            token=data_turnstile_token,
            client_ip=client_ip,
            anon_id=anon_id if anon_id != "unknown_anon" else None,
            user_agent=request.headers.get("user-agent"),
            source=request.url.path if request.url else None,
            origin=request.headers.get("origin"),
            hostname=request.url.hostname if request.url else None,
        )
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ErrorResponse(
                    error="TURNSTILE_INVALID",
                    detail="Verification failed. Please try again.",
                    quota_remaining=decision.quota_remaining,
                    error_id=getattr(request.state, "request_id", None),
                ).model_dump(),
            )

    limit = max(1, int(daily_limit))
    if not settings.DAILY_QUOTAS_ENABLED:
        return GateResult(
            decision=decision, remaining_after=limit, admin_bypass=False, quota_limit=limit
        )

    quota_key = PolicyEngine.get_quota_key(user_id, anon_id, tier, entitlement_stale)

    raw_idempotency_key = (request.headers.get("Idempotency-Key") or "").strip()[:128]
    idempotency_key = None
    if raw_idempotency_key:
        from app.core.keys import KeyBuilder

        idempotency_key = KeyBuilder.quota_idempotency(quota_key, raw_idempotency_key)

    try:
        if not consume_quota:
            return GateResult(decision=decision, remaining_after=decision.quota_remaining, admin_bypass=False, quota_key=quota_key, quota_limit=limit)

        allowed, remaining_after = await quota_repo.check_and_consume(
            quota_key,
            limit,
            idempotency_key=idempotency_key,
            redis_op="quota_increment",
        )
    except RuntimeError:
        logger.error("quota_redis_failure", quota_key=quota_key, daily_limit=limit, redis_op="quota_increment")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={"error": "SEARCH_TEMPORARILY_THROTTLED", "message": "Service temporarily busy. Please try again in a moment.", "retry_after_seconds": 30})

    if monitor_quota:
        before_remaining = max(0, int(decision.quota_remaining))
        quota_change = int(remaining_after) - int(before_remaining)
        logger.info(
            "monitored_user_quota_change",
            email=actor_email,
            user_id=user_id,
            quota_key=quota_key,
            daily_limit=limit,
            quota_remaining_before=before_remaining,
            quota_remaining_after=int(remaining_after),
            quota_change=quota_change,
            change_direction=("increase" if quota_change > 0 else "decrease" if quota_change < 0 else "no_change"),
            allowed=allowed,
        )
        if int(remaining_after) == 0:
            print("🚨🚨🚨 QUOTA ALERT: dilldrillteam@gmail.com QUOTA REACHED ZERO 🚨🚨🚨")
            print(f"🚨 quota_key={quota_key} user_id={user_id} limit={limit} remaining_after=0")

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=ErrorResponse(
                error="FREE_DAILY_QUOTA_EXCEEDED",
                detail="You've used today's free checks. Try again tomorrow or join research access.",
                retry_after_seconds=3600 * 24,
                quota_remaining=0,
                error_id=getattr(request.state, "request_id", None),
            ).model_dump(),
        )

    return GateResult(decision=decision, remaining_after=remaining_after, admin_bypass=False, quota_key=quota_key, quota_limit=limit)
