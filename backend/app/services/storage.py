"""Document files on disk, content-addressed by sha256. Master files are made read-only."""
import hashlib
import os
import stat
from pathlib import Path

from ..config import get_settings


def doc_root() -> Path:
    p = get_settings().data_dir / "documents"
    p.mkdir(parents=True, exist_ok=True)
    return p


def save(content: bytes, filename: str, read_only: bool = False) -> tuple[str, str]:
    """Returns (path, sha256). Same content -> same path (no duplicates on disk)."""
    sha = hashlib.sha256(content).hexdigest()
    ext = Path(filename).suffix.lower()[:10]
    path = doc_root() / sha[:2] / f"{sha}{ext}"
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
    if read_only:
        os.chmod(path, stat.S_IREAD)
    return str(path), sha
