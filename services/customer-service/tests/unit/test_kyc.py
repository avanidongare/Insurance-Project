"""KYC domain rules (CUS-BR-22, CUS-BR-24, SEC-14) — test-scenarios #35, #36, #39."""

from datetime import UTC, date, datetime, timedelta

import pytest

from customer_service.domain.kyc import (
    MAX_FAILED_ATTEMPTS,
    KycRecord,
    KycStatus,
    kyc_failures,
    normalize_aadhaar,
    normalize_pan,
    verhoeff_check_digit,
    verhoeff_valid,
)

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
DOB = date(1990, 5, 17)
AADHAAR = "23456789012" + verhoeff_check_digit("23456789012")


def _failures(**overrides: object) -> list[str]:
    values: dict = {
        "pan": "ABCPV1234F",
        "aadhaar": AADHAAR,
        "name_on_id": "Asha Verma",
        "date_of_birth": DOB,
        "profile_name": "Asha  verma",
        "profile_dob": DOB,
    }
    values.update(overrides)
    return [f.code for f in kyc_failures(**values)]


def test_verhoeff_round_trip() -> None:
    assert verhoeff_valid(AADHAAR)
    wrong = AADHAAR[:-1] + str((int(AADHAAR[-1]) + 1) % 10)
    assert not verhoeff_valid(wrong)


def test_valid_details_pass() -> None:
    assert _failures() == []


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"pan": "ABCDE1234F"}, "invalid_pan"),  # 4th letter not P (not an individual)
        ({"pan": "ABCP1234F"}, "invalid_pan"),
        ({"pan": "ABCPK1234F"}, "pan_name_mismatch"),
        ({"aadhaar": "123456789012"}, "invalid_aadhaar"),  # cannot start with 0/1
        ({"aadhaar": AADHAAR[:-1] + str((int(AADHAAR[-1]) + 1) % 10)}, "invalid_aadhaar"),  # bad checksum
        ({"name_on_id": "Asha Varma", "pan": "ABCPV1234F"}, "name_mismatch"),
        ({"date_of_birth": date(1990, 5, 18)}, "dob_mismatch"),
    ],
)
def test_each_check_reports_its_field(override: dict, code: str) -> None:
    assert code in _failures(**override)


def test_normalisation() -> None:
    assert normalize_pan(" abcpv 1234f ") == "ABCPV1234F"
    assert normalize_aadhaar("2345 6789-0123") == "234567890123"


def test_attempt_limit_and_window() -> None:
    record = KycRecord(customer_id="c1")
    for i in range(MAX_FAILED_ATTEMPTS):
        assert not record.attempts_exhausted(NOW + timedelta(minutes=i))
        record.register_failure(NOW + timedelta(minutes=i), ["invalid_pan"])
    assert record.status is KycStatus.FAILED
    assert record.attempts_exhausted(NOW + timedelta(hours=23))
    assert not record.attempts_exhausted(NOW + timedelta(hours=24))


def test_verify_keeps_only_last4_and_digests() -> None:
    record = KycRecord(customer_id="c1")
    record.register_failure(NOW, ["invalid_pan"])
    record.verify(NOW, pan="ABCPV1234F", aadhaar=AADHAAR, pan_digest="d1", aadhaar_digest="d2")
    assert record.is_verified
    assert record.pan_masked == "XXXXXX234F"
    assert record.aadhaar_masked == f"XXXX XXXX {AADHAAR[-4:]}"
    assert record.failed_attempts == 0 and record.failure_reasons == []
    assert "ABCPV1234F" not in repr(record) and AADHAAR not in repr(record)
