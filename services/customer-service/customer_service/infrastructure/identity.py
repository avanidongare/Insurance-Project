"""Keyed digests of identity numbers (CUS-BR-23, SEC-14): lets us detect one PAN/Aadhaar on two accounts without
storing the number. HMAC-SHA256 with ``KYC_HASH_KEY``; the kind is mixed in so a PAN never equals an Aadhaar digest."""

import hashlib
import hmac


class HmacIdentityHasher:
    def __init__(self, key: str) -> None:
        self._key = key.encode()

    def digest(self, kind: str, value: str) -> str:
        return hmac.new(self._key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()
