"""Tests for signing and checking JWT access tokens."""

import base64
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import ValidationError

from appkit_auth.configuration import JwtConfig
from appkit_auth.tokens import AccessClaims, InvalidAccessTokenError
from appkit_auth.tokens.adapters import PyJwtCodec

_ISSUER = "https://api.x.de"
_AUDIENCE = "my-api"
_SECRET = "a" * 32
_OTHER_SECRET = "b" * 32


def _pem(curve: ec.EllipticCurve) -> tuple[str, str]:
    """A private key and its public key."""
    key = ec.generate_private_key(curve)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return private.decode(), public.decode()


_EC_PRIVATE, _EC_PUBLIC = _pem(ec.SECP256R1())


def _config(**settings: Any) -> JwtConfig:
    defaults = {"signing_key": _SECRET, "key_id": "k1", "audience": _AUDIENCE}
    return JwtConfig.model_validate(defaults | settings)


def _codec(**settings: Any) -> PyJwtCodec:
    return PyJwtCodec(_config(**settings), _ISSUER)


@pytest.fixture
def claims() -> AccessClaims:
    return AccessClaims(
        user_id=7,
        session_id=42,
        name="Ada",
        email="ada@x.de",
        roles=("editor",),
        is_admin=False,
        is_verified=True,
        expires_at=datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=5),
    )


def _payload(**changes: Any) -> dict[str, Any]:
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "iss": _ISSUER,
        "aud": _AUDIENCE,
        "sub": "7",
        "sid": "42",
        "iat": now,
        "exp": now + 300,
        "name": "Ada",
        "email": "ada@x.de",
        "roles": ["editor"],
        "is_admin": False,
        "is_verified": True,
    }
    return {
        name: value for name, value in (payload | changes).items() if value is not None
    }


def _token(
    payload: dict[str, Any] | None = None,
    key: str = _SECRET,
    algorithm: str = "HS256",
    **headers: Any,
) -> str:
    """A token as anybody could write it."""
    header = {"kid": "k1", "typ": "at+jwt"} | headers
    header = {name: value for name, value in header.items() if value is not None}
    return jwt.encode(payload or _payload(), key, algorithm=algorithm, headers=header)


@pytest.mark.parametrize(
    "settings", [{}, {"algorithm": "ES256", "signing_key": _EC_PRIVATE}]
)
def test_round_trip(claims: AccessClaims, settings: dict[str, Any]) -> None:
    codec = _codec(**settings)

    assert codec.decode(codec.encode(claims, datetime.now(UTC))) == claims


def test_what_the_token_tells(claims: AccessClaims) -> None:
    """Other services rely on it, and its holder can read it."""
    token = _codec().encode(claims, datetime.now(UTC))

    assert jwt.get_unverified_header(token) == {
        "alg": "HS256",
        "kid": "k1",
        "typ": "at+jwt",
    }
    payload = jwt.decode(token, options={"verify_signature": False})
    assert payload == _payload(
        iat=payload["iat"], exp=int(claims.expires_at.timestamp())
    )


def test_own_test_token_is_accepted() -> None:
    """Otherwise the refusals below would prove nothing."""
    assert _codec().decode(_token()).user_id == 7


def _without_signature() -> str:
    def segment(data: dict[str, Any]) -> str:
        raw = json.dumps(data).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    header = {"alg": "none", "kid": "k1", "typ": "at+jwt"}
    return f"{segment(header)}.{segment(_payload())}."


def _changed_payload() -> str:
    header, _, signature = _token().split(".")
    _, payload, _ = _token(_payload(is_admin=True)).split(".")
    return f"{header}.{payload}.{signature}"


_NOW = int(datetime.now(UTC).timestamp())


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param(_without_signature, id="alg none"),
        pytest.param(_changed_payload, id="changed payload"),
        pytest.param(lambda: _token(key=_OTHER_SECRET), id="other key"),
        pytest.param(
            lambda: _token(key="c" * 64, algorithm="HS512"), id="other algorithm"
        ),
        pytest.param(
            lambda: _token(key=_SECRET * 2, algorithm="HS512"), id="stronger algorithm"
        ),
        pytest.param(lambda: _token(kid="k2"), id="unknown key id"),
        pytest.param(lambda: _token(kid=None), id="no key id"),
        pytest.param(lambda: _token(typ="JWT"), id="other type"),
        pytest.param(lambda: _token(typ="rt+jwt"), id="refresh type"),
        pytest.param(lambda: _token(_payload(aud="other")), id="other audience"),
        pytest.param(
            lambda: _token(_payload(aud=[_AUDIENCE, "other"])), id="many audiences"
        ),
        pytest.param(lambda: _token(_payload(iss="https://evil.x")), id="other issuer"),
        pytest.param(lambda: _token(_payload(exp=_NOW - 60)), id="expired"),
        pytest.param(lambda: _token(_payload(iat=_NOW + 600)), id="from the future"),
        pytest.param(lambda: _token(_payload(sub="ada")), id="subject is no id"),
        pytest.param(lambda: _token(_payload(is_admin="no")), id="flag is a text"),
        pytest.param(lambda: _token(_payload(roles="admin")), id="roles are a text"),
        *(
            pytest.param(lambda name=name: _token(_payload(**{name: None})), id=name)
            for name in _payload()
        ),
        pytest.param(lambda: "a.b.c", id="garbage"),
        pytest.param(lambda: "..", id="empty parts"),
        pytest.param(lambda: "é.é.é", id="not ascii"),
    ],
)
def test_refuses(forge: Callable[[], str]) -> None:
    with pytest.raises(InvalidAccessTokenError):
        _codec().decode(forge())


def test_public_key_is_no_shared_secret() -> None:
    """The public key is public, so it must not sign a HS256 token."""
    codec = _codec(algorithm="ES256", signing_key=_EC_PRIVATE)
    header = {"alg": "HS256", "kid": "k1", "typ": "at+jwt"}
    signed = ".".join(
        base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=")
        for part in (header, _payload())
    )
    key = jwt.get_algorithm_by_name("HS256")
    signature = key.sign(signed.encode(), _EC_PUBLIC.encode())
    token = f"{signed}.{base64.urlsafe_b64encode(signature).decode().rstrip('=')}"

    with pytest.raises(InvalidAccessTokenError):
        codec.decode(token)


def test_small_clock_differences_are_tolerated() -> None:
    late = _token(_payload(exp=int(datetime.now(UTC).timestamp()) - 5))

    assert _codec(leeway_seconds=30).decode(late).user_id == 7
    with pytest.raises(InvalidAccessTokenError):
        _codec(leeway_seconds=0).decode(late)


class TestKeyRotation:
    def test_old_key_is_still_accepted(self, claims: AccessClaims) -> None:
        old = _codec().encode(claims, datetime.now(UTC))
        codec = _codec(
            signing_key=_OTHER_SECRET, key_id="k2", verification_keys={"k1": _SECRET}
        )

        assert codec.decode(old) == claims
        new = codec.encode(claims, datetime.now(UTC))
        assert jwt.get_unverified_header(new)["kid"] == "k2"

    def test_public_key_of_an_old_signing_key(self, claims: AccessClaims) -> None:
        old = _codec(algorithm="ES256", signing_key=_EC_PRIVATE)
        codec = _codec(
            algorithm="ES256",
            signing_key=_pem(ec.SECP256R1())[0],
            key_id="k2",
            verification_keys={"k1": _EC_PUBLIC},
        )

        assert codec.decode(old.encode(claims, datetime.now(UTC))) == claims

    def test_old_key_comes_from_the_secret_store(
        self, claims: AccessClaims, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Otherwise the name of the secret would be the key, which is no secret."""
        monkeypatch.setenv("the-previous-jwt-signing-key", _SECRET)
        codec = _codec(
            signing_key=_OTHER_SECRET,
            key_id="k2",
            verification_keys={"k1": "secret:the-previous-jwt-signing-key"},
        )

        assert codec.decode(_codec().encode(claims, datetime.now(UTC))) == claims
        with pytest.raises(InvalidAccessTokenError):
            codec.decode(_token(key="secret:the-previous-jwt-signing-key"))

    def test_two_keys_with_one_id(self) -> None:
        with pytest.raises(ValidationError, match="k1"):
            _config(verification_keys={"k1": _OTHER_SECRET})


@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({"signing_key": "too-short-secret"}, id="short"),
        pytest.param({"signing_key": ""}, id="empty"),
        pytest.param({"signing_key": _EC_PUBLIC}, id="public key as a secret"),
        pytest.param({"verification_keys": {"k0": "too-short-secret"}}, id="old short"),
        pytest.param({"algorithm": "ES256"}, id="no key file"),
        pytest.param(
            {"algorithm": "ES256", "signing_key": _EC_PUBLIC}, id="public key signs"
        ),
        pytest.param(
            {"algorithm": "ES256", "signing_key": _pem(ec.SECP384R1())[0]},
            id="other curve",
        ),
    ],
)
def test_unusable_key(settings: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="JWT key") as refused:
        _codec(**settings)

    # The message ends up in a log.
    text = repr(refused.value)
    assert "too-short-secret" not in text
    assert "BEGIN" not in text


@pytest.mark.parametrize(
    "settings",
    [
        {"audience": ""},
        {"algorithm": "none"},
        {"algorithm": "HS512"},
        {"access_token_minutes": 0},
        {"refresh_token_days": 0},
        {"leeway_seconds": -1},
    ],
)
def test_unusable_settings(settings: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _config(**settings)
