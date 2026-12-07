"""Run the whole platform locally — no Docker, no RabbitMQ.

    python scripts/run_local.py            # ports 8001-8006, data in ./data/local
    python scripts/run_local.py --reset    # wipe ./data/local first

All six services run in this one process, each on its own port with its own SQLite database. Their in-memory
event buses are wired together exactly like RabbitMQ routes events in production (docs/event-flow.md), so the
full flow works: claim.submitted -> fraud scoring + document projection, document.validated -> claim, etc.
claim-service still calls policy-service over real HTTP (127.0.0.1:8002).

Local development only: production runs one container per service with RabbitMQ (docker-compose.yml).
"""

import argparse
import asyncio
import contextlib
import os
import secrets
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = (
    "customer-service",
    "policy-service",
    "claim-service",
    "document-service",
    "fraud-service",
    "notification-service",
)
sys.path[:0] = [str(ROOT / "shared"), *(str(ROOT / "services" / s) for s in SERVICES)]

import uvicorn  # noqa: E402

PORTS = {"customer": 8001, "policy": 8002, "claim": 8003, "document": 8004, "fraud": 8005, "notification": 8006}
ADMIN_EMAIL = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "admin@insurer.example.com")
ADMIN_PASSWORD = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "Admin-Pass-123")


def build_apps(data: Path, jwt_secret: str, log_level: str) -> dict:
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

    # Settings come from the environment (and .env), then these local-run values win over it.
    common = {"env": "development", "jwt_secret": jwt_secret, "messaging_backend": "memory", "log_level": log_level}

    def db(name: str) -> str:
        return f"sqlite:///{(data / f'{name}.db').as_posix()}"

    apps = {
        "customer": customer_app(
            CustomerSettings.from_env(
                database_url=db("customer"),
                bootstrap_admin_email=ADMIN_EMAIL,
                bootstrap_admin_password=ADMIN_PASSWORD,
                **common,
            )
        ),
        "policy": policy_app(
            PolicySettings.from_env(
                database_url=db("policy"),
                customer_service_url=f"http://127.0.0.1:{PORTS['customer']}",  # POL-BR-27 KYC check
                **common,
            )
        ),
        "claim": claim_app(
            ClaimSettings.from_env(
                database_url=db("claim"),
                policy_service_url=f"http://127.0.0.1:{PORTS['policy']}",
                customer_service_url=f"http://127.0.0.1:{PORTS['customer']}",
                **common,
            )
        ),
        "document": document_app(
            DocumentSettings.from_env(
                database_url=db("document"),
                document_root=str(data / "documents"),
                **common,
            )
        ),
        "fraud": fraud_app(FraudSettings.from_env(database_url=db("fraud"), **common)),
        "notification": notification_app(NotificationSettings.from_env(database_url=db("notification"), **common)),
    }
    _wire_events(apps)
    return apps


def _wire_events(apps: dict) -> None:
    """Stand-in for the RabbitMQ topic exchange: producer bus -> consumer handlers (docs/event-flow.md)."""
    handler = {
        "policy": apps["policy"].state.policy_service.handle_customer_deactivated,
        "claim": apps["claim"].state.claim_service.handle_event,
        "document": apps["document"].state.document_service.handle_event,
        "fraud": apps["fraud"].state.fraud_service.handle_event,
        "notification": apps["notification"].state.notification_service.handle_event,
    }
    routes = {
        "customer": {
            "customer.registered": ["notification"],
            "customer.updated": ["notification"],
            "customer.deactivated": ["policy", "notification"],
        },
        "policy": {
            "policy.purchased": ["notification"],
            "policy.renewed": ["notification"],
            "policy.cancelled": ["claim", "notification"],
            "policy.expired": ["notification"],
        },
        "claim": {
            "claim.submitted": ["document", "fraud", "notification"],
            "claim.status_changed": ["document", "notification"],
        },
        "document": {"document.validated": ["claim"], "document.uploaded": ["fraud"]},
        "fraud": {"fraud.assessed": ["claim"], "fraud.review_completed": ["claim", "notification"]},
    }
    for producer, table in routes.items():
        bus = apps[producer].state.publisher
        for event_type, consumers in table.items():
            for consumer in consumers:
                bus.subscribe(event_type, handler[consumer])


async def serve(apps: dict, host: str) -> None:
    servers = [
        uvicorn.Server(
            uvicorn.Config(app, host=host, port=PORTS[name], log_level="warning", access_log=False, server_header=False)
        )
        for name, app in apps.items()
    ]
    await asyncio.gather(*(server.serve() for server in servers))


def load_env_file(path: Path) -> list[str]:
    """Read KEY=VALUE lines from ``.env`` into os.environ (local dev convenience, no extra dependency).

    Variables already set in the shell win. Blank values are skipped, so an unfilled line keeps the default.
    Returns the names that were loaded (never the values: the file holds secrets).
    """
    if not path.is_file():
        return []
    loaded = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.removeprefix("export ").split("=", 1))
        value = value.strip("\"'")
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def main() -> int:
    loaded = load_env_file(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", default=str(ROOT / "data" / "local"))
    parser.add_argument("--reset", action="store_true", help="delete local data before starting")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--log-level", default="WARNING")
    args = parser.parse_args()

    data = Path(args.data_dir)
    if args.reset and data.exists():
        shutil.rmtree(data)
    data.mkdir(parents=True, exist_ok=True)

    # A stable secret per data dir, so tokens survive restarts of the local stack (never use this in production).
    secret_file = data / ".jwt_secret"
    if not secret_file.exists():
        secret_file.write_text(os.environ.get("JWT_SECRET") or secrets.token_hex(32), encoding="utf-8")
    jwt_secret = secret_file.read_text(encoding="utf-8").strip()

    apps = build_apps(data, jwt_secret, args.log_level)
    print("Motor Insurance Claims Platform - local run (Ctrl+C to stop)")
    for name, port in PORTS.items():
        print(f"  {name + '-service':<18} http://{args.host}:{port}/docs")
    print(f"  admin login        {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
    print(f"  data               {data}")
    if loaded:
        print(f"  .env               {', '.join(sorted(loaded))}")
    print(flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(apps, args.host))
    return 0


if __name__ == "__main__":
    sys.exit(main())
