"""本地文件存储适配器。"""
import hashlib
import os
import uuid
from pathlib import Path

from app.core.config import get_settings


class LocalStorage:
    provider = "local"

    def __init__(self):
        settings = get_settings()
        self.base = Path(settings.STORAGE_LOCAL_PATH).resolve()
        self.base.mkdir(parents=True, exist_ok=True)

    def save(self, content: bytes, filename: str, subdir: str = "general") -> dict:
        safe_name = f"{uuid.uuid4().hex}_{os.path.basename(filename)}"
        rel = Path(subdir) / safe_name
        dest = self.base / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
        return {
            "filename": filename,
            "path": str(rel).replace("\\", "/"),
            "abs_path": str(dest),
            "size": len(content),
            "checksum": hashlib.sha256(content).hexdigest(),
            "mime": _guess_mime(filename),
        }

    def resolve(self, rel_path: str) -> Path:
        p = (self.base / rel_path).resolve()
        if not str(p).startswith(str(self.base)):
            raise ValueError("Path traversal detected")
        return p

    def exists(self, rel_path: str) -> bool:
        try:
            return self.resolve(rel_path).is_file()
        except ValueError:
            return False


def _guess_mime(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower()
    return {
        "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
        "gif": "image/gif", "mp4": "video/mp4", "pdf": "application/pdf", "csv": "text/csv",
        "json": "application/json", "txt": "text/plain",
    }.get(ext, "application/octet-stream")


_storage = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        _storage = LocalStorage()
    return _storage
