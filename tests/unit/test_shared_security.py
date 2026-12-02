"""Unit tests for insurance_shared.security (SEC-01, SEC-02)."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from insurance_shared.config import DEV_JWT_SECRET, BaseServiceSettings
from insurance_shared.security import InvalidToken, PasswordHasher, Role, TokenService, TokenSettings

SECRET = "x" * 40


def test_password_hash_round_trip_and_unique_salts() -> None:
    hasher = PasswordHasher(1_000)
    first, second = hasher.hash("Secret-123x"), hasher.hash("Secret-123x")
    assert first != second
    assert hasher.verify("Secret-123x", first)
    assert not hasher.verify("secret-123x", first)


@pytest.mark.parametrize("encoded", ["", "plain", "md5$1$a$b", "pbkdf2_sha256$x$y$z", "pbkdf2_sha256$1000$!!$??"])
def test_password_verify_rejects_malformed(encoded: str) -> None:
    assert PasswordHasher(1_000).verify("anything", encoded) is False


def test_needs_rehash_when_iterations_increase() -> None:
    old = PasswordHasher(1_000).hash("pw-Secret-1")
    assert PasswordHasher(2_000).needs_rehash(old)
    assert not PasswordHasher(1_000).needs_rehash(old)


def _service(**kw: object) -> TokenService:
    return TokenService(TokenSettings(secret=SECRET, issuer="iss", audience="aud", **kw))  # type: ignore[arg-type]


def test_token_round_trip() -> None:
    issued = _service().issue("user-1", Role.ADJUSTER)
    principal = _service().decode(issued.access_token)
    assert principal.subject == "user-1"
    assert principal.role is Role.ADJUSTER
    assert principal.token_id == issued.token_id


def test_token_expired_rejected() -> None:
    issued = _service(expires_minutes=1).issue("u", Role.CUSTOMER, now=datetime.now(UTC) - timedelta(minutes=5))
    with pytest.raises(InvalidToken):
        _service().decode(issued.access_token)


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "other"},
        {"iss": "other"},
        {"role": "SUPERUSER"},
    ],
)
def test_token_wrong_claims_rejected(claims: dict) -> None:
    now = int(datetime.now(UTC).timestamp())
    payload = {"sub": "u", "role": "CUSTOMER", "iss": "iss", "aud": "aud", "iat": now, "exp": now + 60} | claims
    with pytest.raises(InvalidToken):
        _service().decode(jwt.encode(payload, SECRET, algorithm="HS256"))


def test_token_signed_with_other_key_or_alg_none_rejected() -> None:
    now = int(datetime.now(UTC).timestamp())
    payload = {"sub": "u", "role": "ADMIN", "iss": "iss", "aud": "aud", "iat": now, "exp": now + 60}
    with pytest.raises(InvalidToken):
        _service().decode(jwt.encode(payload, "y" * 40, algorithm="HS256"))
    with pytest.raises(InvalidToken):
        _service().decode(jwt.encode(payload, key="", algorithm="none"))


def test_settings_refuse_weak_or_default_secret_in_production() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        BaseServiceSettings(jwt_secret="short")
    with pytest.raises(ValueError, match="production"):
        BaseServiceSettings(env="production", jwt_secret=DEV_JWT_SECRET)
    assert BaseServiceSettings(env="production", jwt_secret="p" * 48).env == "production"


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_EXPIRES_MINUTES", "15")
    monkeypatch.setenv("MESSAGING_BACKEND", "rabbitmq")
    settings = BaseServiceSettings.from_env()
    assert settings.jwt_expires_minutes == 15
    assert settings.messaging_backend == "rabbitmq"


def test_service_token_provider_caches_and_issues_system_role() -> None:
    from insurance_shared.security import ServiceTokenProvider

    provider = ServiceTokenProvider(_service(expires_minutes=30), "claim-service")
    first = provider()
    assert provider() == first  # cached
    principal = _service().decode(first)
    assert (principal.subject, principal.role) == ("claim-service", Role.SYSTEM)

    short = ServiceTokenProvider(_service(expires_minutes=1), "claim-service", refresh_margin_seconds=120)
    assert short() != short()  # inside the refresh margin -> re-issued every call
