import argparse
import asyncio
import getpass

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_migration_settings
from app.security.passwords import PasswordPolicyError
from app.services.authentication import AuthenticationService, BootstrapNotAllowedError


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create the initial platform super-admin account exactly once."
    )
    parser.add_argument("--email", required=True, help="Initial administrator email address")
    return parser.parse_args()


async def create_account(email: str, password: str) -> None:
    settings = get_migration_settings()
    engine = create_async_engine(settings.require_migration_database_url(), pool_pre_ping=True)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False).begin() as session:
            user_id = await AuthenticationService(session, None).bootstrap_initial_super_admin(
                email=email, password=password
            )
    finally:
        await engine.dispose()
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
