"""Create the first application superuser.

Run from the backend folder with the environment loaded:
    .venv/bin/python scripts/create_superuser.py
Accounts are never seeded; whoever administers the database runs this once.
"""
import getpass
import re
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import load_settings  # noqa: E402
from app.security import hash_password  # noqa: E402

USERNAME_RE = re.compile(r'^[A-Za-z0-9_-]{3,20}$')


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[1] / '.env')
    settings = load_settings()

    username = input('Superuser username: ').strip()
    if not USERNAME_RE.fullmatch(username):
        print('Username must be 3 to 20 letters, digits, _ or -', file=sys.stderr)
        return 1
    password = getpass.getpass('Password (8 to 128 characters): ')
    if not 8 <= len(password) <= 128:
        print('Password must be 8 to 128 characters', file=sys.stderr)
        return 1
    if getpass.getpass('Confirm password: ') != password:
        print('Passwords do not match', file=sys.stderr)
        return 1

    try:
        with psycopg.connect(settings.pg_dsn) as conn:
            row = conn.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (%s, %s, 'superuser')
                RETURNING user_id
                """,
                (username, hash_password(password)),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        print('That username is already taken', file=sys.stderr)
        return 1
    print(f'Created superuser {username} with user_id {row[0]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
