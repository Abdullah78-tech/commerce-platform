import argparse
import asyncio
import getpass

from app.core.config import get_settings
from app.database.session import get_async_session_factory
from app.security.passwords import PasswordPolicyError
from app.services.authentication import AuthenticationService, BootstrapNotAllowedError


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create the initial platform super-admin account exactly once."
    )
    parser.add_argument("--email", required=True, help="Initial administrator email address")
    return parser.parse_args()


async def create_account(email: str, password: str) -> None:
    settings = get_settings()
    async with get_async_session_factory().begin() as session:
        user_id = await AuthenticationService(session, settings).bootstrap_initial_super_admin(
            email=email, password=password
        )
    print(f"Created initial platform super-admin {user_id}")


def main() -> None:
    arguments = parse_arguments()
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match")
    try:
        asyncio.run(create_account(arguments.email, password))
    except (BootstrapNotAllowedError, PasswordPolicyError, ValueError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
