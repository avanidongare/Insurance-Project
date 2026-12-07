"""Print a random, synthetic PAN and Aadhaar number that pass the KYC checks (FR-CUS-06, CUS-BR-22) for a test
customer: the PAN's 4th letter is P and its 5th letter is the surname initial; the Aadhaar has a valid Verhoeff
check digit. For local testing only. Each run gives new numbers, because one identity can verify only one account.

    python test-documents/make_kyc_identity.py "Asha Verma"
"""

import secrets
import string
import sys

# Verhoeff tables (same algorithm customer-service uses).
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5), (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7), (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3), (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)  # fmt: skip
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7), (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)  # fmt: skip
_INV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)


def check_digit(partial: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(partial)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[c])


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].split():
        sys.exit('usage: python test-documents/make_kyc_identity.py "Full Name"')
    surname = sys.argv[1].split()[-1]
    letters = "".join(secrets.choice(string.ascii_uppercase) for _ in range(3))
    pan = f"{letters}P{surname[0].upper()}{secrets.randbelow(10_000):04d}{secrets.choice(string.ascii_uppercase)}"
    partial = str(2 + secrets.randbelow(8)) + "".join(str(secrets.randbelow(10)) for _ in range(10))
    aadhaar = partial + check_digit(partial)
    print(f"PAN:     {pan}")
    print(f"Aadhaar: {aadhaar[:4]} {aadhaar[4:8]} {aadhaar[8:]}")
    print("Name on ID and date of birth: exactly as on the customer's profile.")


if __name__ == "__main__":
    main()
