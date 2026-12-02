"""PBKDF2-HMAC-SHA256 password hashing (SEC-02). Stdlib only."""

import base64
import hashlib
import hmac
import secrets

_ALGORITHM = "pbkdf2_sha256"
_SALT_BYTES = 16
PRODUCTION_MIN_ITERATIONS = 600_000


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class PasswordHasher:
    def __init__(self, iterations: int = PRODUCTION_MIN_ITERATIONS) -> None:
        if iterations < 1_000:
            raise ValueError("iterations must be >= 1000")
        self.iterations = iterations

    def hash(self, password: str) -> str:
        salt = secrets.token_bytes(_SALT_BYTES)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, self.iterations)
        return f"{_ALGORITHM}${self.iterations}${_b64(salt)}${_b64(digest)}"

    def verify(self, password: str, encoded: str) -> bool:
        """Constant-time verification. Malformed hashes never verify."""
        try:
            algorithm, iterations_s, salt_b64, digest_b64 = encoded.split("$")
            if algorithm != _ALGORITHM:
                return False
            salt = base64.b64decode(salt_b64, validate=True)
            expected = base64.b64decode(digest_b64, validate=True)
            iterations = int(iterations_s)
        except ValueError:
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(candidate, expected)

    def needs_rehash(self, encoded: str) -> bool:
        try:
            return int(encoded.split("$")[1]) < self.iterations
        except (IndexError, ValueError):
            return True
