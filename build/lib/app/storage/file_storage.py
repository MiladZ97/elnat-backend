from pathlib import Path
from abc import ABC, abstractmethod
from typing import BinaryIO
from ..config import settings


class FileStorage(ABC):
    @abstractmethod
    def save_bytes(self, relative_path: str, data: bytes) -> Path: ...
    @abstractmethod
    def get_public_url(self, relative_path: str) -> str: ...


class LocalFileStorage(FileStorage):
    """
    Sparar filer under settings.storage_dir och bygger URL baserat på settings.base_url.
    I lokal miljö kan du exponera /files/ via FastAPI StaticFiles.
    """

    def __init__(self, base_dir: Path | None = None):
        self.base_dir = base_dir or settings.storage_dir

    def save_bytes(self, relative_path: str, data: bytes) -> Path:
        full_path = self.base_dir / relative_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(data)
        return full_path

    def get_public_url(self, relative_path: str) -> str:
        if settings.base_url:
            return f"{settings.base_url}files/{relative_path}"
        # fallback – funkar lokalt via /files/ om du kör bakom reverse proxy
        return f"/files/{relative_path}"
