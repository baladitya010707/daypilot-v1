"""Supabase Auth JWT verification and FastAPI auth dependency.

Supports:
- JWKS asymmetric verification (ES256 / RS256) used by current Supabase projects
- Optional HS256 shared-secret verification (local CLI / legacy projects)
- Optional remote verification via Supabase Auth `/auth/v1/user`
Derives user_id exclusively from the verified token subject.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import jwt
import asyncio
from app.core.timing import timing
from fastapi import Request, Depends, Header
from jwt import PyJWK

from app.core.config import Settings, get_settings
from app.core.errors import ApiError

logger = logging.getLogger(__name__)

_ASYMMETRIC_ALGORITHMS = ("ES256", "ES384", "ES512", "RS256", "RS384", "RS512", "EdDSA")


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified user identity extracted from a validated Supabase access token."""

    user_id: UUID
    access_token: str
    email: str | None = None


class JWKSCache:
    """TTL-cached JWKS fetcher with safe single refresh on key rotation."""

    def __init__(self, timeout_seconds: float = 10.0, ttl_seconds: int = 300) -> None:
        self._ttl = ttl_seconds
        self._timeout = timeout_seconds
        self._lock = asyncio.Lock()
        self._cached_url: str = ""
        self._expires_at: float = 0.0
        self._keys_by_kid: dict[str, PyJWK] = {}

    def invalidate(self) -> None:
        self._expires_at = 0.0
        self._keys_by_kid = {}

    async def get_key(
        self,
        jwks_url: str,
        kid: str | None,
        *,
        force_refresh: bool = False,
    ) -> PyJWK | None:
        def needs_refresh() -> bool:
            return (self._cached_url != jwks_url or time.monotonic() >= self._expires_at
                    or bool(kid and kid not in self._keys_by_kid))

        if force_refresh or needs_refresh():
            async with self._lock:
                if force_refresh or needs_refresh():
                    await self._refresh(jwks_url, self._ttl)
        if kid:
            return self._keys_by_kid.get(kid)
        if len(self._keys_by_kid) == 1:
            return next(iter(self._keys_by_kid.values()))
        return None

    async def _refresh(self, jwks_url: str, ttl_seconds: int = 300) -> None:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.get(jwks_url)
                resp.raise_for_status()
                payload = resp.json()
        except httpx.HTTPError as exc:
            logger.warning("Failed to fetch Supabase JWKS: %s", type(exc).__name__)
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Authentication service is temporarily unavailable.",
            ) from exc

        keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(keys, list):
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Authentication signing keys are unavailable.",
            )

        parsed: dict[str, PyJWK] = {}
        for item in keys:
            if not isinstance(item, dict):
                continue
            item_kid = item.get("kid")
            if not item_kid:
                continue
            try:
                parsed[str(item_kid)] = PyJWK.from_dict(item)
            except Exception:
                continue

        self._cached_url = jwks_url
        self._keys_by_kid = parsed
        self._expires_at = time.monotonic() + ttl_seconds


class SupabaseTokenVerifier:
    """Verifies Supabase access tokens strictly without trusting unverified claims."""

    def __init__(self, settings: Settings, jwks_cache: JWKSCache | None = None) -> None:
        self._settings = settings
        self._jwks_cache = jwks_cache or JWKSCache()

    async def verify(self, token: str) -> AuthenticatedUser:
        if not token or len(token) > 8192:
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Valid bearer access token is required.",
            )

        mode = self._settings.auth_verify_mode
        if mode == "remote":
            return await self._verify_remote(token)

        # Peek header only to select verification algorithm; NEVER trust claims before signature check.
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Invalid access token format.",
            ) from exc

        alg = str(header.get("alg", ""))
        kid = header.get("kid")

        if mode == "hs256":
            return self._verify_hs256(token)

        if mode == "jwks":
            if alg not in _ASYMMETRIC_ALGORITHMS:
                raise ApiError(
                    status_code=401,
                    code="UNAUTHENTICATED",
                    message="Unsupported access token signing algorithm.",
                )
            return await self._verify_jwks(token, alg=alg, kid=str(kid) if kid else None)

        # mode == "auto"
        if alg in _ASYMMETRIC_ALGORITHMS and self._settings.effective_jwks_url:
            return await self._verify_jwks(token, alg=alg, kid=str(kid) if kid else None)
        if alg == "HS256" and self._settings.supabase_jwt_secret:
            return self._verify_hs256(token)
        if self._settings.supabase_configured:
            return await self._verify_remote(token)

        raise ApiError(
            status_code=503,
            code="DATABASE_UNAVAILABLE",
            message="Supabase authentication is not configured on the server.",
        )

    async def _verify_jwks(self, token: str, *, alg: str, kid: str | None) -> AuthenticatedUser:
        jwks_url = self._settings.effective_jwks_url
        if not jwks_url:
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Supabase JWKS URL is not configured.",
            )

        jwk = await self._jwks_cache.get_key(jwks_url, kid)
        if jwk is None:
            jwk = await self._jwks_cache.get_key(jwks_url, kid, force_refresh=True)
        if jwk is None:
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Access token signing key was not recognized.",
            )

        return self._decode_and_build(token, key=jwk.key, algorithms=[alg])

    def _verify_hs256(self, token: str) -> AuthenticatedUser:
        if not self._settings.supabase_jwt_secret:
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Supabase JWT secret is not configured.",
            )
        return self._decode_and_build(
            token,
            key=self._settings.supabase_jwt_secret,
            algorithms=["HS256"],
        )

    def _decode_and_build(
        self,
        token: str,
        *,
        key: Any,
        algorithms: list[str],
    ) -> AuthenticatedUser:
        decode_options: dict[str, Any] = {"require": ["sub", "exp"]}
        kwargs: dict[str, Any] = {
            "algorithms": algorithms,
            "options": decode_options,
        }
        if self._settings.supabase_jwt_audience:
            kwargs["audience"] = self._settings.supabase_jwt_audience
        else:
            decode_options["verify_aud"] = False

        if self._settings.effective_issuer:
            kwargs["issuer"] = self._settings.effective_issuer
        else:
            decode_options["verify_iss"] = False

        try:
            claims = jwt.decode(token, key, **kwargs)
        except jwt.ExpiredSignatureError as exc:
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Your session has expired. Please sign in again.",
            ) from exc
        except jwt.PyJWTError as exc:
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Invalid access token.",
            ) from exc

        sub = claims.get("sub")
        try:
            user_id = UUID(str(sub))
        except (ValueError, TypeError) as exc:
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Access token subject is invalid.",
            ) from exc

        email = claims.get("email")
        return AuthenticatedUser(
            user_id=user_id,
            access_token=token,
            email=str(email) if isinstance(email, str) else None,
        )

    async def _verify_remote(self, token: str) -> AuthenticatedUser:
        if not self._settings.supabase_configured:
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Supabase authentication is not configured on the server.",
            )

        url = f"{self._settings.supabase_url}/auth/v1/user"
        headers = {
            "apikey": self._settings.supabase_publishable_key,
            "Authorization": f"Bearer {token}",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning("Remote Supabase auth verification failed: %s", type(exc).__name__)
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Authentication service is temporarily unavailable.",
            ) from exc

        if resp.status_code in (401, 403):
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Invalid or expired access token.",
            )
        if resp.status_code >= 400:
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Authentication service returned an unexpected error.",
            )

        data = resp.json()
        raw_id = data.get("id") if isinstance(data, dict) else None
        try:
            user_id = UUID(str(raw_id))
        except (ValueError, TypeError) as exc:
            raise ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Authenticated user identity could not be determined.",
            ) from exc

        email = data.get("email")
        return AuthenticatedUser(
            user_id=user_id,
            access_token=token,
            email=str(email) if isinstance(email, str) else None,
        )


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise ApiError(
            status_code=401,
            code="UNAUTHENTICATED",
            message="Authorization bearer token is required.",
        )
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(
            status_code=401,
            code="UNAUTHENTICATED",
            message="Authorization header must use Bearer <token> format.",
        )
    return parts[1].strip()


def get_token_verifier(request: Request, settings: Settings = Depends(get_settings)) -> SupabaseTokenVerifier:
    return SupabaseTokenVerifier(settings=settings, jwks_cache=getattr(request.app.state, "jwks", None))


async def get_current_user(
    authorization: str | None = Header(default=None, alias="Authorization"),
    verifier: SupabaseTokenVerifier = Depends(get_token_verifier),
) -> AuthenticatedUser:
    """FastAPI dependency that verifies Bearer token on every protected endpoint."""
    token = _extract_bearer_token(authorization)
    start = time.perf_counter()
    try:
        return await verifier.verify(token)
    finally:
        if metrics := timing.get():
            metrics.auth = time.perf_counter() - start
