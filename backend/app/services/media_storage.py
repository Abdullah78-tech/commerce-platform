"""Opaque-key media storage with a guarded local implementation."""

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.core.config import BACKEND_DIRECTORY, Settings

_KEY = re.compile(r"[a-f0-9]{32}/[a-f0-9]{32}\.(?:jpg|png|webp)\Z")


class MediaStorageError(Exception):
    pass


class MediaStorage(Protocol):
    provider_name: str

    def generate_key(self, extension: str) -> str: ...

    def write(self, key: str, content: bytes) -> None: ...

    def read(self, key: str) -> bytes: ...

    def available(self, key: str, expected_size: int, expected_checksum: str) -> bool: ...

    def delete(self, key: str) -> None: ...


class LocalMediaStorage:
    provider_name = "local"

    def __init__(self, settings: Settings) -> None:
        try:
            configured = settings.media_local_root or BACKEND_DIRECTORY / ".local-media"
            if not configured.is_absolute():
                configured = BACKEND_DIRECTORY / configured
            root = configured.resolve()
            if settings.environment == "production" and (
                not settings.media_allow_local_in_production
                or settings.media_local_root is None
                or root != settings.media_local_root
                or root.is_relative_to(BACKEND_DIRECTORY.parent)
            ):
                raise MediaStorageError("Media storage configuration is unsafe")
            if settings.environment == "production" and os.name != "posix":
                raise MediaStorageError("Media storage configuration is unsafe")
            for candidate in (configured, *configured.parents):
                if candidate.is_symlink():
                    raise MediaStorageError("Media storage configuration is unsafe")
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if settings.environment == "production":
                details = root.stat()
                effective_user_id = getattr(os, "geteuid", None)
                if (
                    effective_user_id is None
                    or not stat.S_ISDIR(details.st_mode)
                    or details.st_uid != effective_user_id()
                    or stat.S_IMODE(details.st_mode) & 0o077
                ):
                    raise MediaStorageError("Media storage configuration is unsafe")
        except OSError:
            raise MediaStorageError("Media storage is unavailable") from None
        self.root = root

    @staticmethod
    def generate_key(extension: str) -> str:
        if extension not in {"jpg", "png", "webp"}:
            raise MediaStorageError("Unsupported media format")
        return f"{uuid4().hex}/{uuid4().hex}.{extension}"

    def _path(self, key: str) -> Path:
        if _KEY.fullmatch(key) is None:
            raise MediaStorageError("Media is unavailable")
        path = self.root / key
        if not path.is_relative_to(self.root) or path.parent.is_symlink():
            raise MediaStorageError("Media is unavailable")
        return path

    def write(self, key: str, content: bytes) -> None:
        path = self._path(key)
        if not content or len(content) > 5_242_880:
            raise MediaStorageError("Media is unavailable")
        temporary = path.parent / f".{uuid4().hex}.tmp"
        try:
            path.parent.mkdir(mode=0o700, exist_ok=True)
            if path.parent.is_symlink():
                raise MediaStorageError("Media is unavailable")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(temporary, flags, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, path)
        except OSError:
            raise MediaStorageError("Media storage failed") from None
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                raise MediaStorageError("Media storage cleanup failed") from None

    def read(self, key: str) -> bytes:
        path = self._path(key)
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(path, flags)
            with os.fdopen(descriptor, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise MediaStorageError("Media is unavailable")
                content = stream.read(5_242_881)
            if len(content) > 5_242_880:
                raise MediaStorageError("Media is unavailable")
            return content
        except OSError:
            raise MediaStorageError("Media is unavailable") from None

    def available(self, key: str, expected_size: int, expected_checksum: str) -> bool:
        try:
            path = self._path(key)
            details = path.lstat()
            if (
                expected_size < 1
                or expected_size > 5_242_880
                or not stat.S_ISREG(details.st_mode)
                or details.st_size != expected_size
            ):
                return False
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(path, flags)
            checksum = hashlib.sha256()
            size = 0
            with os.fdopen(descriptor, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    return False
                while chunk := stream.read(65_536):
                    size += len(chunk)
                    if size > expected_size:
                        return False
                    checksum.update(chunk)
            return size == expected_size and checksum.hexdigest() == expected_checksum
        except (OSError, MediaStorageError):
            return False

    def delete(self, key: str) -> None:
        path = self._path(key)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            raise MediaStorageError("Media storage failed") from None
