"""WebAuthn verification delegated to the maintained webauthn library."""

import json
from typing import Any

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    decode_credential_public_key,
    parse_registration_credential_json,
)
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from appkit_auth.configuration import PasskeyConfig
from appkit_auth.passkeys.domain import PasskeyError, StoredPasskey
from appkit_auth.users import User

# In the order of preference: post-quantum first, then the stronger curve.
# ES256 stays, because most authenticators offer nothing else.
_ALGORITHMS = [
    COSEAlgorithmIdentifier.ML_DSA_65,
    COSEAlgorithmIdentifier.ECDSA_SHA_384,
    COSEAlgorithmIdentifier.ECDSA_SHA_256,
    COSEAlgorithmIdentifier.EDDSA,
    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
]


class WebAuthn:
    def __init__(self, config: PasskeyConfig, origins: list[str]) -> None:
        self._config = config
        self._origins = origins

    def registration_options(
        self,
        user: User,
        handle: bytes,
        credentials: list[StoredPasskey],
        challenge: bytes,
    ) -> dict[str, Any]:
        return json.loads(
            options_to_json(
                generate_registration_options(
                    rp_id=self._config.rp_id,
                    rp_name=self._config.rp_name,
                    user_id=handle,
                    user_name=user.email,
                    user_display_name=user.name or user.email,
                    challenge=challenge,
                    supported_pub_key_algs=_ALGORITHMS,
                    timeout=self._config.challenge_lifetime_seconds * 1000,
                    authenticator_selection=AuthenticatorSelectionCriteria(
                        resident_key=ResidentKeyRequirement.REQUIRED,
                        user_verification=UserVerificationRequirement.REQUIRED,
                    ),
                    exclude_credentials=[
                        PublicKeyCredentialDescriptor(id=c.credential_id)
                        for c in credentials
                    ],
                )
            )
        )

    def login_options(self, challenge: bytes) -> dict[str, Any]:
        return json.loads(
            options_to_json(
                generate_authentication_options(
                    rp_id=self._config.rp_id,
                    challenge=challenge,
                    timeout=self._config.challenge_lifetime_seconds * 1000,
                    user_verification=UserVerificationRequirement.REQUIRED,
                )
            )
        )

    def accepted_credentials(
        self, handle: bytes, credentials: list[StoredPasskey]
    ) -> dict[str, Any]:
        """The argument of ``signalAllAcceptedCredentials`` in the browser."""
        return {
            "rpId": self._config.rp_id,
            "userId": bytes_to_base64url(handle),
            "allAcceptedCredentialIds": [
                bytes_to_base64url(c.credential_id) for c in credentials
            ],
        }

    def register(self, credential: dict[str, Any], challenge: bytes) -> dict[str, Any]:
        try:
            parsed = parse_registration_credential_json(credential)
            verified = verify_registration_response(
                credential=parsed,
                expected_challenge=challenge,
                expected_rp_id=self._config.rp_id,
                expected_origin=self._origins,
                require_user_verification=True,
                supported_pub_key_algs=_ALGORITHMS,
            )
            public_key = decode_credential_public_key(verified.credential_public_key)
            return {
                "algorithm": int(public_key.alg),
                "credential_id": verified.credential_id,
                "public_key": verified.credential_public_key,
                "sign_count": verified.sign_count,
                "device_type": verified.credential_device_type.value,
                "backed_up": verified.credential_backed_up,
                "transports": [item.value for item in parsed.response.transports or []],
            }
        except (WebAuthnException, ValueError, TypeError, KeyError) as error:
            raise PasskeyError from error

    def authenticate(
        self,
        credential: dict[str, Any],
        challenge: bytes,
        stored: StoredPasskey,
        handle: bytes,
    ) -> tuple[int, bool]:
        try:
            if base64url_to_bytes(credential["response"]["userHandle"]) != handle:
                raise PasskeyError
            verified = verify_authentication_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self._config.rp_id,
                expected_origin=self._origins,
                credential_public_key=stored.public_key,
                credential_current_sign_count=stored.sign_count,
                require_user_verification=True,
            )
            return verified.new_sign_count, verified.credential_backed_up
        except (WebAuthnException, ValueError, TypeError, KeyError) as error:
            raise PasskeyError from error

    @staticmethod
    def credential_id(credential: dict[str, Any]) -> bytes:
        # The library turns any value into bytes, which would look like an unknown ID.
        value = credential.get("id")
        if not isinstance(value, str) or not value:
            raise PasskeyError
        try:
            return base64url_to_bytes(value)
        except (ValueError, TypeError) as error:
            raise PasskeyError from error
