"""Local file storage adapter (skill.md §7, DOC-BR-05)."""

import logging
import os
import re
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)
_KEY_RE = re.compile(r"^[A-Za-z0-9-]{1,36}/[A-Za-z0-9-]{1,36}\.(pdf|jpg|png)$")


class UnsafeStorageKey(ValueError):
    pass


class LocalFileStorage:
    """Files live at ``<root>/<claim_id>/<document_id>.<ext>``. Keys are server-generated and re-validated here."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not _KEY_RE.fullmatch(key):
            raise UnsafeStorageKey(key)
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):  # defence in depth against traversal
            raise UnsafeStorageKey(key)
        return path

    def save(self, key: str, data: bytes) -> None:
        """Atomic write: temp file in the same directory, then rename."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError:
            logger.warning("could not delete stored document", extra={"storage_key": key}, exc_info=True)

    def is_writable(self) -> bool:
        return os.access(self.root, os.W_OK)
