"""POST /internal/policy-wordings/search (POL-BR-22..24, AC-POL-21..23)."""

import logging

import pytest

URL = "/internal/policy-wordings/search"
NARRATIVE = "Driver was drunk and rammed the divider near Swargate, bumper smashed"


def test_search_returns_ranked_clauses_of_one_policy_type(client, system) -> None:
    """AC-POL-21."""
    body = {"policy_type": "COMPREHENSIVE", "query": NARRATIVE, "category": "COLLISION", "k": 4}
    response = client.post(URL, json=body, headers=system)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["policy_type"] == "COMPREHENSIVE" and data["wording_version"] == "PW-COMP-2026.1"
    passages = data["passages"]
    assert 1 <= len(passages) <= 4
    ids = [p["clause_id"] for p in passages]
    assert ids[0] == "OD-1" and "EX-1" in ids
    assert [p["score"] for p in passages] == sorted((p["score"] for p in passages), reverse=True)
    ex1 = next(p for p in passages if p["clause_id"] == "EX-1")
    assert ex1["section"] == "EXCLUSION" and "drunk" in ex1["triggers"] and ex1["text"]
    assert set(ex1) == {
        "clause_id", "section", "title", "text", "categories", "triggers", "excludes_categories", "score",
    }  # fmt: skip
    assert client.post(URL, json=body, headers=system).json() == data  # deterministic (POL-BR-22)


def test_third_party_own_damage_and_empty_result(client, system) -> None:
    """AC-POL-22."""
    tp = client.post(
        URL,
        json={"policy_type": "THIRD_PARTY", "query": "skidded into a wall", "category": "COLLISION"},
        headers=system,
    ).json()
    assert tp["wording_version"] == "PW-TP-2026.1"
    assert "EX-OD" in [p["clause_id"] for p in tp["passages"]]
    empty = client.post(URL, json={"policy_type": "COMPREHENSIVE", "query": "qqq zzz"}, headers=system)
    assert empty.status_code == 200 and empty.json()["passages"] == []


def test_search_is_system_only(client, customer, adjuster, admin) -> None:
    """AC-POL-23."""
    body = {"policy_type": "COMPREHENSIVE", "query": NARRATIVE}
    for headers in (customer, adjuster, admin):
        response = client.post(URL, json=body, headers=headers)
        assert response.status_code == 403
        assert response.json()["type"] == "forbidden"
    assert client.post(URL, json=body).status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {"policy_type": "COMPREHENSIVE", "query": "x", "k": 0},
        {"policy_type": "COMPREHENSIVE", "query": "x", "k": 13},
        {"policy_type": "COMPREHENSIVE", "query": "   "},
        {"policy_type": "COMPREHENSIVE", "query": "x" * 5001},
        {"policy_type": "MARINE", "query": "x"},
        {"policy_type": "COMPREHENSIVE", "query": "x", "category": "FLYING"},
        {"policy_type": "COMPREHENSIVE", "query": "x", "extra": 1},
    ],
)
def test_search_validation(client, system, body) -> None:
    """AC-POL-23."""
    response = client.post(URL, json=body, headers=system)
    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


def test_query_text_is_never_logged(client, system, caplog) -> None:
    """AC-POL-23 / POL-BR-23."""
    with caplog.at_level(logging.DEBUG):
        client.post(
            URL, json={"policy_type": "COMPREHENSIVE", "query": NARRATIVE, "category": "COLLISION"}, headers=system
        )
    searched = [r for r in caplog.records if r.getMessage() == "policy wording searched"]
    assert searched and searched[0].hits >= 1
    for record in caplog.records:
        assert "Swargate" not in record.getMessage()
        assert "Swargate" not in str(record.__dict__)


def test_blob_source_unavailable(settings, clock, system, customer, make_quote_payload) -> None:
    """AC-POL-26: storage down at start-up -> service up, policies work, search 503; recovers on refresh."""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from policy_service.infrastructure.wording_sources import AzureBlobWordingSource
    from policy_service.infrastructure.wordings import WORDINGS_DIR
    from policy_service.main import create_app

    class FakeContainer:  # the two read calls of azure.storage.blob.ContainerClient
        down = True

        def list_blobs(self, name_starts_with=None, **_):  # type: ignore[no-untyped-def]
            if self.down:
                raise ConnectionError("storage unreachable")
            return [SimpleNamespace(name=p.name) for p in WORDINGS_DIR.glob("*.md")]

        def download_blob(self, blob, **_):  # type: ignore[no-untyped-def]
            return SimpleNamespace(readall=lambda: (WORDINGS_DIR / blob).read_bytes())

    container = FakeContainer()
    blob_settings = settings.model_copy(update={"wording_source": "azure_blob", "wording_refresh_seconds": 0})
    app = create_app(blob_settings, clock=clock, wording_source=AzureBlobWordingSource(container))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.post("/api/v1/quotes", json=make_quote_payload(), headers=customer).status_code == 201
        body = {"policy_type": "COMPREHENSIVE", "query": NARRATIVE, "category": "COLLISION"}
        down = client.post(URL, json=body, headers=system)
        assert down.status_code == 503 and down.json()["type"].endswith("wording_unavailable")

        container.down = False
        app.state.wording_service._index.refresh()  # what the periodic refresh does
        assert client.post(URL, json=body, headers=system).json()["wording_version"] == "PW-COMP-2026.1"
