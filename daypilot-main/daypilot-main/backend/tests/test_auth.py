"""Tests for Supabase JWT verification (HS256, JWKS RS256, expiry, issuer, audience)."""

from __future__ import annotations

import base64
import time
from uuid import UUID

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.api.deps import get_repository
from app.core.auth import JWKSCache, SupabaseTokenVerifier
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.main import create_app
from tests.conftest import USER_A
from tests.fakes import FakeAppRepository, FakeDatabaseState

HS_SECRET = "test-hs256-secret-value-at-least-32-chars"
ISSUER = "https://proj.supabase.co/auth/v1"


def _make_settings(mode: str = "auto") -> Settings:
    return Settings(
        app_env="test",
        supabase_url="https://proj.supabase.co",
        supabase_publishable_key="pub-key",
        supabase_jwt_secret=HS_SECRET,
        auth_verify_mode=mode,  # type: ignore[arg-type]
    )


def _encode_hs256(claims: dict, secret: str = HS_SECRET) -> str:
    return jwt.encode(claims, secret, algorithm="HS256")


async def test_hs256_valid_token_derives_user_id() -> None:
    verifier = SupabaseTokenVerifier(_make_settings("hs256"))
    token = _encode_hs256(
        {
            "sub": str(USER_A),
            "aud": "authenticated",
            "iss": ISSUER,
            "exp": int(time.time()) + 3600,
            "email": "a@example.com",
        }
    )
    user = await verifier.verify(token)
    assert user.user_id == USER_A
    assert user.email == "a@example.com"


@pytest.mark.parametrize(
    "bad_claims",
    [
        {"sub": str(USER_A), "aud": "authenticated", "iss": ISSUER, "exp": int(time.time()) - 10},
        {"sub": str(USER_A), "aud": "wrong-aud", "iss": ISSUER, "exp": int(time.time()) + 300},
        {"sub": str(USER_A), "aud": "authenticated", "iss": "https://evil.example/auth/v1", "exp": int(time.time()) + 300},
        {"sub": "not-a-uuid", "aud": "authenticated", "iss": ISSUER, "exp": int(time.time()) + 300},
    ],
)
async def test_hs256_rejects_invalid_claims(bad_claims: dict) -> None:
    verifier = SupabaseTokenVerifier(_make_settings("hs256"))
    token = _encode_hs256(bad_claims)
    with pytest.raises(ApiError) as exc_info:
        await verifier.verify(token)
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "UNAUTHENTICATED"


async def test_hs256_rejects_wrong_signature() -> None:
    verifier = SupabaseTokenVerifier(_make_settings("hs256"))
    token = _encode_hs256(
        {
            "sub": str(USER_A),
            "aud": "authenticated",
            "iss": ISSUER,
            "exp": int(time.time()) + 300,
        },
        secret="wrong-secret-wrong-secret-wrong-secret",
    )
    with pytest.raises(ApiError) as exc_info:
        await verifier.verify(token)
    assert exc_info.value.status_code == 401


def _int_to_b64url(val: int) -> str:
    length = (val.bit_length() + 7) // 8
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")


async def test_jwks_rs256_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_numbers = private_key.public_key().public_numbers()
    jwk_doc = {
        "keys": [
            {
                "kty": "RSA",
                "kid": "key-1",
                "use": "sig",
                "alg": "RS256",
                "n": _int_to_b64url(pub_numbers.n),
                "e": _int_to_b64url(pub_numbers.e),
            }
        ]
    }

    async def fake_refresh(self, _jwks_url: str, ttl_seconds: int = 300) -> None:
        self._cached_url = _jwks_url
        self._keys_by_kid = {"key-1": jwt.PyJWK.from_dict(jwk_doc["keys"][0])}
        self._expires_at = time.monotonic() + ttl_seconds

    monkeypatch.setattr(JWKSCache, "_refresh", fake_refresh)

    verifier = SupabaseTokenVerifier(_make_settings("jwks"))
    token = jwt.encode(
        {
            "sub": str(USER_A),
            "aud": "authenticated",
            "iss": ISSUER,
            "exp": int(time.time()) + 600,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    user = await verifier.verify(token)
    assert user.user_id == UUID(str(USER_A))


def test_protected_endpoint_requires_bearer_token() -> None:
    settings = _make_settings("hs256")
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_repository] = lambda: FakeAppRepository(FakeDatabaseState())
    client = TestClient(app)

    # Missing header
    resp = client.get("/api/v1/profile")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHENTICATED"

    # Malformed scheme
    resp = client.get("/api/v1/profile", headers={"Authorization": "Basic abc123"})
    assert resp.status_code == 401

    # Valid token passes
    valid_token = _encode_hs256(
        {
            "sub": str(USER_A),
            "aud": "authenticated",
            "iss": ISSUER,
            "exp": int(time.time()) + 600,
        }
    )
    resp = client.get("/api/v1/profile", headers={"Authorization": f"Bearer {valid_token}"})
    assert resp.status_code == 200
    assert resp.json()["data"]["id"] == str(USER_A)
