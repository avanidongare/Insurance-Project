"""Export the OpenAPI document of every implemented service (contract artefact for consumers).

python scripts/export_openapi.py --out reports/openapi
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / "shared"),
    str(ROOT / "services" / "customer-service"),
    str(ROOT / "services" / "policy-service"),
    str(ROOT / "services" / "claim-service"),
    str(ROOT / "services" / "document-service"),
    str(ROOT / "services" / "fraud-service"),
    str(ROOT / "services" / "notification-service"),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="reports/openapi")
    out = ROOT / parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)

    from claim_service.config import ClaimSettings
    from claim_service.main import create_app as claim_app
    from customer_service.config import CustomerSettings
    from customer_service.main import create_app as customer_app
    from document_service.config import DocumentSettings
    from document_service.main import create_app as document_app
    from fraud_service.config import FraudSettings
    from fraud_service.main import create_app as fraud_app
    from notification_service.config import NotificationSettings
    from notification_service.main import create_app as notification_app
    from policy_service.config import PolicySettings
    from policy_service.main import create_app as policy_app

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp).as_posix()
        apps = {
            "customer-service": customer_app(
                CustomerSettings(
                    env="test", database_url=f"sqlite:///{db}/c.db", password_hash_iterations=1_000, log_level="WARNING"
                )
            ),
            "policy-service": policy_app(
                PolicySettings(env="test", database_url=f"sqlite:///{db}/p.db", log_level="WARNING")
            ),
            "claim-service": claim_app(
                ClaimSettings(env="test", database_url=f"sqlite:///{db}/k.db", log_level="WARNING")
            ),
            "document-service": document_app(
                DocumentSettings(
                    env="test", database_url=f"sqlite:///{db}/d.db", document_root=f"{db}/docs", log_level="WARNING"
                )
            ),
            "fraud-service": fraud_app(
                FraudSettings(env="test", database_url=f"sqlite:///{db}/f.db", log_level="WARNING")
            ),
            "notification-service": notification_app(
                NotificationSettings(env="test", database_url=f"sqlite:///{db}/n.db", log_level="WARNING")
            ),
        }
        for name, app in apps.items():
            (out / f"{name}.json").write_text(json.dumps(app.openapi(), indent=2), encoding="utf-8")
            app.state.engine.dispose()
            print(f"wrote {(out / f'{name}.json').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
