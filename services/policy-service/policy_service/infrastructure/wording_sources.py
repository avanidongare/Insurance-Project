"""Where policy wordings come from (POL-BR-25) and how the search index stays current (POL-BR-26)."""

import logging
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol

from policy_service.domain.errors import WordingUnavailable
from policy_service.domain.wording import PolicyWording, WordingSearchResult
from policy_service.infrastructure.wordings import (
    WORDINGS_DIR,
    Bm25WordingIndex,
    load_wordings,
    parse_wording,
    wordings_by_type,
)

logger = logging.getLogger(__name__)


class WordingSource(Protocol):
    name: str

    def load(self) -> dict[str, PolicyWording]:
        """Return one validated wording per policy type, or raise."""
        ...


class LocalWordingSource:
    """The wording files packaged with the service (default)."""

    name = "local"

    def __init__(self, directory: Path = WORDINGS_DIR) -> None:
        self._directory = directory

    def load(self) -> dict[str, PolicyWording]:
        return load_wordings(self._directory)


class BlobContainer(Protocol):
    """The two calls we use from ``azure.storage.blob.ContainerClient`` (read-only)."""

    def list_blobs(self, name_starts_with: str | None = None, **kwargs: Any) -> Iterable[Any]: ...

    def download_blob(self, blob: str, **kwargs: Any) -> Any: ...


class AzureBlobWordingSource:
    """Every ``*.md`` blob under ``prefix`` is one wording file, parsed exactly like a packaged file."""

    name = "azure_blob"

    def __init__(self, container: BlobContainer, prefix: str = "") -> None:
        self._container = container
        self._prefix = prefix

    @classmethod
    def connect(
        cls,
        *,
        container_name: str,
        prefix: str = "",
        connection_string: str | None = None,
        account_url: str | None = None,
    ) -> "AzureBlobWordingSource":
        from azure.storage.blob import ContainerClient  # optional dependency, only for WORDING_SOURCE=azure_blob

        if connection_string:
            container = ContainerClient.from_connection_string(connection_string, container_name)
        elif account_url:
            from azure.identity import DefaultAzureCredential  # managed identity / workload identity / az login

            container = ContainerClient(account_url, container_name, credential=DefaultAzureCredential())
        else:
            raise ValueError(
                "WORDING_SOURCE=azure_blob needs AZURE_STORAGE_CONNECTION_STRING or AZURE_STORAGE_ACCOUNT_URL"
            )
        return cls(container, prefix)

    def load(self) -> dict[str, PolicyWording]:
        names = sorted(b.name for b in self._container.list_blobs(name_starts_with=self._prefix or None))
        wordings = []
        for name in names:
            if not name.lower().endswith(".md"):
                continue
            raw = self._container.download_blob(name).readall()
            text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            wordings.append(parse_wording(text))
        if not wordings:
            raise ValueError(f"no wording blobs found under prefix {self._prefix!r}")
        return wordings_by_type(wordings)


class RefreshingWordingIndex:
    """Serves searches from the last good wording set; ``refresh`` swaps in a new one atomically (POL-BR-26)."""

    def __init__(self, source: WordingSource) -> None:
        self._source = source
        self._index: Bm25WordingIndex | None = None
        self._lock = threading.Lock()

    @property
    def source_name(self) -> str:
        return self._source.name

    @property
    def versions(self) -> dict[str, str]:
        index = self._index
        return index.versions if index else {}

    def load_or_raise(self) -> None:
        """Start-up load for the packaged files: an invalid file is a deployment bug and must fail start-up."""
        self._swap(Bm25WordingIndex(self._source.load()))

    def refresh(self) -> bool:
        """Load the source; on any failure keep serving the previous set. Returns True if a new set is live."""
        try:
            index = Bm25WordingIndex(self._source.load())
        except Exception as exc:  # noqa: BLE001 - outage, auth failure or invalid blob: keep serving the last set
            logger.error(
                "policy wording refresh failed; keeping the previous set",
                extra={"source": self._source.name, "error": type(exc).__name__, "serving": self.versions},
            )
            return False
        self._swap(index)
        return True

    def _swap(self, index: Bm25WordingIndex) -> None:
        with self._lock:
            changed = self._index is None or index.versions != self._index.versions
            self._index = index
        if changed:
            logger.info("policy wordings loaded", extra={"source": self._source.name, "wordings": index.versions})

    def search(self, policy_type: str, query: str, category: str | None, k: int) -> WordingSearchResult:
        index = self._index
        if index is None:
            raise WordingUnavailable()
        return index.search(policy_type, query, category, k)
