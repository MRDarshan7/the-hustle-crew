"""API-key authentication and sliding-window rate limiting for /api/v1 integration endpoints."""

from __future__ import annotations

import math
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional, Tuple

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from .config import Settings, get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


@dataclass(frozen=True)
class AuthenticatedClient:
    """Verified external integration caller identity (contains no secret material)."""

    client_id: str


class SlidingWindowRateLimiter:
    """Thread-safe per-client 60-second sliding-window rate limiter."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window = window_seconds
        self._lock = threading.Lock()
        self._buckets: Dict[Tuple[str, str], Deque[float]] = {}

    def check_and_record(self, client_id: str, scope: str, limit: int) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        cutoff = now - self._window
        key = (client_id, scope)
        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(math.ceil(self._window - (now - dq[0]))))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded for '{scope}' operations.",
                    headers={"Retry-After": str(retry_after)},
                )
            dq.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


_RATE_LIMITER = SlidingWindowRateLimiter(window_seconds=60.0)


def reset_rate_limiter() -> None:
    """Reset in-memory rate-limit counters (intended for isolated unit tests)."""
    _RATE_LIMITER.reset()


def authenticate_integration_client(
    x_api_key: Optional[str] = Security(api_key_header),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedClient:
    """Verify X-API-Key in constant time across all configured client keys."""
    configured = settings.parsed_external_api_keys
    if not configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Partner integration API is not configured on this server.",
        )

    if not x_api_key or not x_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header.",
        )

    candidate_bytes = x_api_key.strip().encode("utf-8")
    matched_client_id: Optional[str] = None
    # Evaluate all configured entries without short-circuiting to keep timing uniform.
    for client_id, expected_secret in configured:
        if secrets.compare_digest(candidate_bytes, expected_secret.encode("utf-8")):
            if matched_client_id is None:
                matched_client_id = client_id

    if matched_client_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid X-API-Key credentials.",
        )

    return AuthenticatedClient(client_id=matched_client_id)


def require_post_rate_limit(
    client: AuthenticatedClient = Depends(authenticate_integration_client),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedClient:
    """Enforce per-client write/submission rate limit."""
    _RATE_LIMITER.check_and_record(
        client.client_id, "post", settings.INTEGRATION_RATE_LIMIT_POST_PER_MIN
    )
    return client


def require_read_rate_limit(
    client: AuthenticatedClient = Depends(authenticate_integration_client),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedClient:
    """Enforce per-client read/poll rate limit."""
    _RATE_LIMITER.check_and_record(
        client.client_id, "read", settings.INTEGRATION_RATE_LIMIT_READ_PER_MIN
    )
    return client
