"""Access tokens as signed JWTs (RFC 9068), made with PyJWT."""

from datetime import UTC, datetime
from typing import Any, Final
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, ValidationError

from appkit_auth.configuration import JwtConfig
from appkit_auth.tokens.domain import (
    AccessClaims,
    ClientPrincipal,
    InvalidAccessTokenError,
)

__all__ = ["PyJwtCodec"]

_TYPE: Final = "at+jwt"


class _Payload(BaseModel):
    """The claims that PyJWT does not check itself."""

    model_config = ConfigDict(frozen=True)

    sub: int
    sid: int
    exp: int
    name: StrictStr
    email: StrictStr
    roles: tuple[StrictStr, ...]
    is_admin: StrictBool
    is_verified: StrictBool


class _ClientPayload(BaseModel):
    """A token of a client app. It has no user and no session."""

    model_config = ConfigDict(frozen=True)

    sub: StrictStr
    client_id: StrictStr
    scope: StrictStr
    jti: StrictStr
    exp: int


_STANDARD: Final = ["iss", "aud", "iat"]


class PyJwtCodec:
    """Signs with one key and accepts this key and the configured older ones."""

    def __init__(self, config: JwtConfig, issuer: str) -> None:
        """Raises ``ValueError`` for a key that does not fit the algorithm."""
        self._config = config
        self._issuer = issuer
        self._jwt = jwt.PyJWT(options={"enforce_minimum_key_length": True})
        self._signing_key = self._load(config.key_id, config.signing_key)
        own_key = self._signing_key
        if config.algorithm == "ES256":
            if not isinstance(own_key, EllipticCurvePrivateKey):
                raise ValueError("The JWT key for ES256 has to be a private key")
            own_key = own_key.public_key()
        self._keys = {config.key_id: own_key} | {
            key_id: self._load(key_id, key)
            for key_id, key in config.verification_keys.items()
        }

    def encode(self, claims: AccessClaims, issued_at: datetime) -> str:
        payload = {
            "iss": self._issuer,
            "aud": self._config.audience,
            "sub": str(claims.user_id),
            "sid": str(claims.session_id),
            "iat": issued_at,
            "exp": claims.expires_at,
            "name": claims.name,
            "email": claims.email,
            "roles": list(claims.roles),
            "is_admin": claims.is_admin,
            "is_verified": claims.is_verified,
        }
        return self._sign(payload)

    def encode_client(self, client: ClientPrincipal, issued_at: datetime) -> str:
        return self._sign(
            {
                "iss": self._issuer,
                "aud": self._config.audience,
                "sub": client.client_id,
                "client_id": client.client_id,
                "scope": " ".join(sorted(client.permissions)),
                "jti": str(uuid4()),
                "iat": issued_at,
                "exp": client.expires_at,
            }
        )

    def decode(self, token: str) -> AccessClaims:
        checked = self._checked(token, _Payload)
        return AccessClaims(
            user_id=checked.sub,
            session_id=checked.sid,
            name=checked.name,
            email=checked.email,
            roles=checked.roles,
            is_admin=checked.is_admin,
            is_verified=checked.is_verified,
            expires_at=datetime.fromtimestamp(checked.exp, UTC),
        )

    def decode_client(self, token: str) -> ClientPrincipal:
        """Raises ``InvalidAccessTokenError``, also for the token of a user."""
        checked = self._checked(token, _ClientPayload)
        if checked.sub != checked.client_id:
            raise InvalidAccessTokenError("subject is not the client")
        return ClientPrincipal(
            client_id=checked.client_id,
            permissions=frozenset(checked.scope.split()),
            expires_at=datetime.fromtimestamp(checked.exp, UTC),
        )

    def _sign(self, payload: dict[str, Any]) -> str:
        return self._jwt.encode(
            payload,
            self._signing_key,
            algorithm=self._config.algorithm,
            headers={"kid": self._config.key_id, "typ": _TYPE},
        )

    def _checked[Payload: BaseModel](self, token: str, model: type[Payload]) -> Payload:
        try:
            header = jwt.get_unverified_header(token)
            key = self._keys.get(str(header.get("kid")))
            if key is None:
                raise InvalidAccessTokenError("unknown key id")
            # Tokens for other purposes may be signed with the same key.
            if header.get("typ") != _TYPE:
                raise InvalidAccessTokenError("no access token")
            payload = self._jwt.decode(
                token,
                key,
                # Never the algorithm that the token names.
                algorithms=[self._config.algorithm],
                audience=self._config.audience,
                issuer=self._issuer,
                leeway=self._config.leeway_seconds,
                options={
                    "require": [*_STANDARD, *model.model_fields],
                    "strict_aud": True,
                },
            )
            return model.model_validate(payload)
        except jwt.InvalidTokenError as error:
            raise InvalidAccessTokenError(type(error).__name__) from error
        except (ValidationError, ValueError) as error:
            raise InvalidAccessTokenError("malformed token") from error

    def _load(self, key_id: str, secret: Any) -> Any:
        """A key object. An unusable key must not show up in the message."""
        algorithm = jwt.get_algorithm_by_name(self._config.algorithm)
        try:
            key = algorithm.prepare_key(secret.get_secret_value())
            problem = algorithm.check_key_length(key)
        except (jwt.InvalidKeyError, TypeError, ValueError) as error:
            problem = type(error).__name__
        if problem:
            raise ValueError(
                f"The JWT key {key_id!r} does not fit {self._config.algorithm}: "
                f"{problem}"
            ) from None
        return key
