"""A software authenticator for WebAuthn interoperability tests."""

import base64
import hashlib
import json
import secrets
from typing import Any

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, mldsa


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


_CURVES = {
    -7: (1, ec.SECP256R1(), hashes.SHA256()),
    -35: (2, ec.SECP384R1(), hashes.SHA384()),
}
_ML_DSA_65 = -49


class Authenticator:
    def __init__(self, algorithm: int = -7, synced: bool = False) -> None:
        """A synced passkey is eligible for backup and backed up."""
        self.algorithm = algorithm
        self.backup = 0x18 if synced else 0
        self.key = (
            mldsa.MLDSA65PrivateKey.generate()
            if algorithm == _ML_DSA_65
            else ec.generate_private_key(_CURVES[algorithm][1])
        )
        self.credential_id = secrets.token_bytes(32)
        self.handle = ""

    def register(
        self,
        options: dict[str, Any],
        origin: str = "https://testserver",
        flags: int = 0x45,
    ) -> dict[str, Any]:
        self.handle = options["user"]["id"]
        client = self._client("webauthn.create", options["challenge"], origin)
        cose = self._public_key()
        data = (
            hashlib.sha256(options["rp"]["id"].encode()).digest()
            + bytes([flags | self.backup])
            + bytes(4)
            + bytes(16)
            + len(self.credential_id).to_bytes(2, "big")
            + self.credential_id
            + cose
        )
        return {
            "id": encode(self.credential_id),
            "rawId": encode(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": encode(client),
                "attestationObject": encode(
                    cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
                ),
                "transports": ["internal"],
            },
        }

    def authenticate(
        self,
        options: dict[str, Any],
        origin: str = "https://testserver",
        counter: int = 1,
        flags: int = 5,
        rp_id: str | None = None,
    ) -> dict[str, Any]:
        client = self._client("webauthn.get", options["challenge"], origin)
        data = (
            hashlib.sha256((rp_id or options["rpId"]).encode()).digest()
            + bytes([flags | self.backup])
            + counter.to_bytes(4, "big")
        )
        signature = self._sign(data + hashlib.sha256(client).digest())
        return {
            "id": encode(self.credential_id),
            "rawId": encode(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": encode(client),
                "authenticatorData": encode(data),
                "signature": encode(signature),
                "userHandle": self.handle,
            },
        }

    def _public_key(self) -> bytes:
        """The public key in COSE format."""
        if self.algorithm == _ML_DSA_65:
            raw = self.key.public_key().public_bytes_raw()
            return cbor2.dumps({1: 7, 3: self.algorithm, -1: raw})
        curve, _, _ = _CURVES[self.algorithm]
        size = (self.key.curve.key_size + 7) // 8
        numbers = self.key.public_key().public_numbers()
        return cbor2.dumps(
            {
                1: 2,
                3: self.algorithm,
                -1: curve,
                -2: numbers.x.to_bytes(size, "big"),
                -3: numbers.y.to_bytes(size, "big"),
            }
        )

    def _sign(self, message: bytes) -> bytes:
        if self.algorithm == _ML_DSA_65:
            return self.key.sign(message)
        return self.key.sign(message, ec.ECDSA(_CURVES[self.algorithm][2]))

    @staticmethod
    def _client(kind: str, challenge: str, origin: str) -> bytes:
        return json.dumps(
            {
                "type": kind,
                "challenge": challenge,
                "origin": origin,
                "crossOrigin": False,
            }
        ).encode()
