"""Optional load test against a running customer-service.

    pip install locust
    locust -f tests/performance/locustfile.py --host http://localhost:8001 -u 50 -r 10 -t 2m --headless

Target (NFR-01): p95 < 300 ms at 50 RPS.

Start the service with RATE_LIMIT_ENABLED=false: every simulated user logs in from the same IP, which the SEC-15
login limit (AUTH_RATE_LIMIT_PER_MINUTE) would otherwise answer with 429.
"""

import uuid

from locust import HttpUser, between, task  # type: ignore[import-not-found]


class CustomerUser(HttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self) -> None:
        self.email = f"load-{uuid.uuid4().hex[:12]}@example.com"
        self.client.post(
            "/api/v1/customers",
            json={
                "full_name": "Load Tester",
                "email": self.email,
                "phone": "9000000003",
                "date_of_birth": "1985-01-01",
                "password": "Str0ngPassw0rd",
                "address": {"line1": "1 Load St", "city": "Mumbai", "state": "MH", "pincode": "400001"},
            },
        )
        token = self.client.post("/api/v1/auth/token", json={"email": self.email, "password": "Str0ngPassw0rd"}).json()[
            "access_token"
        ]
        self.headers = {"Authorization": f"Bearer {token}"}

    @task(5)
    def get_profile(self) -> None:
        self.client.get("/api/v1/customers/me", headers=self.headers)

    @task(1)
    def update_profile(self) -> None:
        self.client.patch("/api/v1/customers/me", json={"phone": "9000000004"}, headers=self.headers)
