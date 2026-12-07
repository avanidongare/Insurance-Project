"""KYC (FR-CUS-06): automatic identity verification with PAN and Aadhaar — CUS-BR-21…24.

Pure domain code. The full PAN / Aadhaar numbers only pass through here; the aggregate keeps the last 4 characters
and keyed digests (computed by an infrastructure port), never the numbers themselves (SEC-14).
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

MAX_FAILED_ATTEMPTS = 5
ATTEMPT_WINDOW = timedelta(hours=24)

_PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_AADHAAR_RE = re.compile(r"^[2-9][0-9]{11}$")

# Verhoeff check-digit tables (UIDAI uses Verhoeff for the 12th Aadhaar digit).
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)
_INV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)


def verhoeff_valid(number: str) -> bool:
    check = 0
    for i, ch in enumerate(reversed(number)):
        check = _D[check][_P[i % 8][int(ch)]]
    return check == 0


def verhoeff_check_digit(partial: str) -> str:
    """The digit that makes ``partial + digit`` Verhoeff-valid (used to build test data)."""
    check = 0
    for i, ch in enumerate(reversed(partial)):
        check = _D[check][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[check])


class KycStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class KycFailure:
    field: str
    code: str
    message: str


def normalize_pan(raw: str) -> str:
    return re.sub(r"\s", "", raw or "").upper()


def normalize_aadhaar(raw: str) -> str:
    return re.sub(r"[\s-]", "", raw or "")


def _same_name(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def kyc_failures(
    *,
    pan: str,
    aadhaar: str,
    name_on_id: str,
    date_of_birth: date,
    profile_name: str,
    profile_dob: date,
) -> list[KycFailure]:
    """CUS-BR-22: every check that fails, one entry per field (``pan`` and ``aadhaar`` already normalised)."""
    failures: list[KycFailure] = []
    if not _PAN_RE.fullmatch(pan) or pan[3] != "P":
        failures.append(
            KycFailure("pan", "invalid_pan", "PAN must be 10 characters like ABCPE1234F (4th letter P for a person).")
        )
    else:
        surname = name_on_id.split()[-1] if name_on_id.split() else ""
        if not surname or pan[4] != surname[0].upper():
            failures.append(KycFailure("pan", "pan_name_mismatch", "PAN 5th letter must match your surname initial."))
    if not _AADHAAR_RE.fullmatch(aadhaar) or not verhoeff_valid(aadhaar):
        failures.append(KycFailure("aadhaar_number", "invalid_aadhaar", "This is not a valid 12-digit Aadhaar number."))
    if not _same_name(name_on_id, profile_name):
        failures.append(
            KycFailure("name_on_id", "name_mismatch", "The name on your ID must match the name on your profile.")
        )
    if date_of_birth != profile_dob:
        failures.append(
            KycFailure("date_of_birth", "dob_mismatch", "The date of birth must match the one on your profile.")
        )
    return failures


@dataclass(slots=True)
class KycRecord:
    customer_id: str
    status: KycStatus = KycStatus.NOT_STARTED
    pan_last4: str | None = None
    aadhaar_last4: str | None = None
    pan_digest: str | None = None
    aadhaar_digest: str | None = None
    failure_reasons: list[str] = field(default_factory=list)
    failed_attempts: int = 0
    first_failed_at: datetime | None = None
    verified_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def is_verified(self) -> bool:
        return self.status is KycStatus.VERIFIED

    def _window_open(self, now: datetime) -> bool:
        return self.first_failed_at is not None and now < self.first_failed_at + ATTEMPT_WINDOW

    def attempts_exhausted(self, now: datetime) -> bool:
        """CUS-BR-24: 5 failures within 24 h block further attempts until 24 h after the first of them."""
        return self._window_open(now) and self.failed_attempts >= MAX_FAILED_ATTEMPTS

    def register_failure(self, now: datetime, reasons: list[str]) -> None:
        if not self._window_open(now):
            self.first_failed_at, self.failed_attempts = now, 0
        self.failed_attempts += 1
        self.status = KycStatus.FAILED
        self.failure_reasons = reasons
        self.updated_at = now

    def verify(self, now: datetime, *, pan: str, aadhaar: str, pan_digest: str, aadhaar_digest: str) -> None:
        self.status = KycStatus.VERIFIED
        self.pan_last4, self.aadhaar_last4 = pan[-4:], aadhaar[-4:]
        self.pan_digest, self.aadhaar_digest = pan_digest, aadhaar_digest
        self.failure_reasons = []
        self.failed_attempts, self.first_failed_at = 0, None
        self.verified_at = self.updated_at = now

    @property
    def pan_masked(self) -> str | None:
        return f"XXXXXX{self.pan_last4}" if self.pan_last4 else None

    @property
    def aadhaar_masked(self) -> str | None:
        return f"XXXX XXXX {self.aadhaar_last4}" if self.aadhaar_last4 else None
