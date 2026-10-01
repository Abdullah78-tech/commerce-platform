"""Opaque, scope-bound cursors for deterministic administrator listings."""

import base64
import binascii
import json
from uuid import UUID


class InvalidAdminCursorError(ValueError):
    pass


def encode_admin_cursor(*, scope: str, search: str, order: str, identifier: UUID) -> str:
    payload = json.dumps(
        [1, scope, search, order, str(identifier)],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("ascii")
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def decode_admin_cursor(cursor: str | None, *, scope: str, search: str) -> tuple[str, UUID] | None:
    if cursor is None:
        return None
    if not 1 <= len(cursor) <= 512 or any(
        character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        for character in cursor
    ):
        raise InvalidAdminCursorError
    try:
        padding = "=" * (-len(cursor) % 4)
        decoded = base64.urlsafe_b64decode((cursor + padding).encode("ascii"))
        payload = json.loads(decoded.decode("ascii"))
        if (
            not isinstance(payload, list)
            or len(payload) != 5
            or payload[0] != 1
            or payload[1] != scope
            or payload[2] != search
            or not isinstance(payload[3], str)
            or len(payload[3]) > 200
            or any(ord(character) < 32 or ord(character) == 127 for character in payload[3])
            or not isinstance(payload[4], str)
        ):
            raise InvalidAdminCursorError
        return payload[3], UUID(payload[4])
    except (ValueError, UnicodeError, json.JSONDecodeError, binascii.Error):
        raise InvalidAdminCursorError from None
