"""Temp folders for uploads. One folder per upload, named by a random id."""

import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(tempfile.gettempdir()) / "image-metadata-editor"
ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


@dataclass
class Upload:
    """What we remember about one upload. The user's file name stays in memory only."""

    id: str
    folder: Path
    filename: str = ""
    file_type: str = ""
    ext: str = ""
    last_modified_ms: int | None = None
    last_used: float = field(default_factory=time.monotonic)

    @property
    def original(self) -> Path:
        """Path of the untouched upload."""
        return self.folder / f"original.{self.ext}"


_uploads: dict[str, Upload] = {}
_lock = threading.Lock()


def ttl_seconds() -> float:
    """Life of an upload after its last use, from IME_TTL_MINUTES."""
    try:
        return float(os.environ.get("IME_TTL_MINUTES", "30")) * 60
    except ValueError:
        return 30 * 60


def used_bytes() -> int:
    """Disk used by all kept uploads together."""
    total = 0
    for path in ROOT.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total


def valid_id(upload_id: str) -> bool:
    """True when the id is 32 hex characters."""
    return bool(ID_PATTERN.fullmatch(upload_id))


def create() -> Upload:
    """Make a new empty upload folder."""
    upload_id = secrets.token_hex(16)
    folder = ROOT / upload_id
    folder.mkdir(parents=True, mode=0o700)
    upload = Upload(id=upload_id, folder=folder)
    with _lock:
        _uploads[upload_id] = upload
    return upload


def get(upload_id: str) -> Upload | None:
    """Find an upload by id and mark it as used. The id is checked before any path is built."""
    if not valid_id(upload_id):
        return None
    with _lock:
        upload = _uploads.get(upload_id)
        if upload is None or not upload.folder.is_dir():
            return None
        upload.last_used = time.monotonic()
        return upload


def remove(upload_id: str) -> None:
    """Delete one upload and its folder."""
    if not valid_id(upload_id):
        return
    with _lock:
        _uploads.pop(upload_id, None)
    shutil.rmtree(ROOT / upload_id, ignore_errors=True)


def cleanup() -> int:
    """Delete uploads not used for longer than the TTL. Returns how many were deleted."""
    limit = time.monotonic() - ttl_seconds()
    with _lock:
        old = [u.id for u in _uploads.values() if u.last_used < limit]
    for upload_id in old:
        remove(upload_id)
    return len(old)


def wipe() -> None:
    """Delete every upload folder. Called at startup."""
    with _lock:
        _uploads.clear()
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
