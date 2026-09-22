from dataclasses import dataclass
from typing import NoReturn
from uuid import UUID

from fastapi import HTTPException, status


@dataclass(frozen=True, slots=True)
class VerifiedPrincipal:
    """Identity established by a trusted authentication integration."""

    user_id: UUID


async def require_verified_principal() -> NoReturn:
    """Fail closed until a server-side authentication mechanism is implemented."""

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication is not available",
    )
