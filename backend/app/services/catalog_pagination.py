import base64
import binascii
from uuid import UUID


def encode_sort_cursor(sort_position: int, item_id: UUID) -> str:
    value = f"{sort_position}:{item_id}".encode()
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def decode_sort_cursor(cursor: str) -> tuple[int, UUID]:
    try:
        decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        position_text, item_id_text = decoded.split(":", maxsplit=1)
        position = int(position_text)
        if position < 0:
            raise ValueError
        return position, UUID(item_id_text)
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise ValueError("Invalid cursor") from error


def encode_id_cursor(item_id: UUID) -> str:
    return base64.urlsafe_b64encode(str(item_id).encode()).decode().rstrip("=")


def decode_id_cursor(cursor: str) -> UUID:
    try:
        decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        return UUID(decoded)
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise ValueError("Invalid cursor") from error
