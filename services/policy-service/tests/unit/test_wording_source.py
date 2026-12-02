"""Azure Blob wording source and refresh behaviour (test-scenarios #31, #32; AC-POL-24, AC-POL-25)."""

import sys
import types
from dataclasses import dataclass

import pytest

from policy_service.domain.errors import WordingUnavailable
from policy_service.infrastructure.wording_sources import (
    AzureBlobWordingSource,
    LocalWordingSource,
    RefreshingWordingIndex,
)
from policy_service.infrastructure.wordings import WORDINGS_DIR, Bm25WordingIndex

COMP = (WORDINGS_DIR / "COMPREHENSIVE.md").read_text(encoding="utf-8")
TP = (WORDINGS_DIR / "THIRD_PARTY.md").read_text(encoding="utf-8")


@dataclass
class _Blob:
    name: str


class _Download:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def readall(self) -> bytes:
        return self._data


class FakeContainer:
    """Mimics the read calls of azure.storage.blob.ContainerClient (list_blobs / download_blob().readall())."""

    def __init__(self, blobs: dict[str, str]) -> None:
        self.blobs = blobs
        self.down = False
        self.prefixes: list[str | None] = []

    def list_blobs(self, name_starts_with: str | None = None, **_: object) -> list[_Blob]:
        if self.down:
            raise ConnectionError("storage unreachable")
        self.prefixes.append(name_starts_with)
        return [_Blob(n) for n in self.blobs if n.startswith(name_starts_with or "")]

    def download_blob(self, blob: str, **_: object) -> _Download:
        return _Download(self.blobs[blob].encode("utf-8"))


def test_blob_source_matches_local_files_and_filters_by_prefix_and_extension() -> None:
    container = FakeContainer(
        {
            "wordings/COMPREHENSIVE.md": COMP,
            "wordings/THIRD_PARTY.md": TP,
            "wordings/README.txt": "not a wording",
            "archive/COMPREHENSIVE.md": "broken — must be ignored",
        }
    )
    from_blob = AzureBlobWordingSource(container, prefix="wordings/").load()
    local = LocalWordingSource().load()
    assert container.prefixes == ["wordings/"]
    assert {t: w.version for t, w in from_blob.items()} == {t: w.version for t, w in local.items()}

    query = ("COMPREHENSIVE", "driver was drunk and hit a divider", "COLLISION", 6)
    assert Bm25WordingIndex(from_blob).search(*query) == Bm25WordingIndex(local).search(*query)


def test_blob_source_rejects_empty_or_duplicate_sets() -> None:
    with pytest.raises(ValueError, match="no wording blobs"):
        AzureBlobWordingSource(FakeContainer({})).load()
    with pytest.raises(Exception, match="same policy type"):
        AzureBlobWordingSource(FakeContainer({"a.md": COMP, "b.md": COMP})).load()


def test_refresh_keeps_last_good_set_then_picks_up_a_new_version() -> None:
    container = FakeContainer({"COMPREHENSIVE.md": COMP, "THIRD_PARTY.md": TP})
    index = RefreshingWordingIndex(AzureBlobWordingSource(container))
    with pytest.raises(WordingUnavailable):
        index.search("COMPREHENSIVE", "flood", None, 3)  # nothing loaded yet

    assert index.refresh() is True
    assert index.versions["COMPREHENSIVE"] == "PW-COMP-2026.1"

    container.down = True
    assert index.refresh() is False
    assert index.search("COMPREHENSIVE", "flood", None, 3).wording_version == "PW-COMP-2026.1"

    container.down = False
    container.blobs["COMPREHENSIVE.md"] = "## not front matter"  # invalid upload
    assert index.refresh() is False
    assert index.versions["COMPREHENSIVE"] == "PW-COMP-2026.1"

    container.blobs["COMPREHENSIVE.md"] = COMP.replace("PW-COMP-2026.1", "PW-COMP-2026.2")
    assert index.refresh() is True
    assert index.search("COMPREHENSIVE", "flood", None, 3).wording_version == "PW-COMP-2026.2"


def test_missing_policy_type_is_unavailable() -> None:
    index = RefreshingWordingIndex(AzureBlobWordingSource(FakeContainer({"COMPREHENSIVE.md": COMP})))
    index.refresh()
    with pytest.raises(WordingUnavailable):
        index.search("THIRD_PARTY", "hit a car", None, 3)


def test_local_source_fails_fast_on_a_bad_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BAD.md").write_text("no front matter", encoding="utf-8")
    with pytest.raises(Exception, match="front matter"):
        RefreshingWordingIndex(LocalWordingSource(tmp_path)).load_or_raise()


@pytest.fixture
def fake_azure(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Stand-ins for the optional azure packages: record how the container client is built."""
    calls: list[tuple] = []

    class ContainerClient:
        def __init__(self, account_url: str, container_name: str, credential: object = None) -> None:
            calls.append(("account_url", account_url, container_name, type(credential).__name__))

        @classmethod
        def from_connection_string(cls, conn_str: str, container_name: str) -> "ContainerClient":
            calls.append(("connection_string", container_name))
            return cls.__new__(cls)

    class DefaultAzureCredential:
        pass

    monkeypatch.setitem(sys.modules, "azure", types.ModuleType("azure"))
    monkeypatch.setitem(sys.modules, "azure.storage", types.ModuleType("azure.storage"))
    monkeypatch.setitem(sys.modules, "azure.storage.blob", types.SimpleNamespace(ContainerClient=ContainerClient))
    monkeypatch.setitem(
        sys.modules, "azure.identity", types.SimpleNamespace(DefaultAzureCredential=DefaultAzureCredential)
    )
    return calls


def test_connect_chooses_connection_string_or_entra_id(fake_azure: list[tuple]) -> None:
    AzureBlobWordingSource.connect(container_name="pw", connection_string="UseDevelopmentStorage=true")
    AzureBlobWordingSource.connect(container_name="pw", account_url="https://acct.blob.core.windows.net")
    assert fake_azure == [
        ("connection_string", "pw"),
        ("account_url", "https://acct.blob.core.windows.net", "pw", "DefaultAzureCredential"),
    ]
    with pytest.raises(ValueError, match="AZURE_STORAGE"):
        AzureBlobWordingSource.connect(container_name="pw")
