"""Mint a short-lived SYSTEM JWT for service-to-service calls (e.g. claim-service -> policy-service /internal/*).

    JWT_SECRET=... python scripts/issue_service_token.py --subject claim-service

Local/dev tooling only. In production, services obtain tokens from the identity provider (roadmap: RS256 + JWKS).
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))

from insurance_shared.config import BaseServiceSettings  # noqa: E402
from insurance_shared.security import Role, TokenService, TokenSettings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--subject", required=True, help="calling service name, e.g. claim-service")
    parser.add_argument("--minutes", type=int, default=60, choices=range(1, 61), metavar="1-60")
    args = parser.parse_args()
    settings = BaseServiceSettings.from_env()
    service = TokenService(
        TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience, expires_minutes=args.minutes)
    )
    print(service.issue(args.subject, Role.SYSTEM).access_token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
