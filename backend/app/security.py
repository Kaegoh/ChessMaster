import base64
import binascii
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()
# Used when the username does not exist so both paths cost one verify
_DUMMY_HASH = _hasher.hash('chessmaster-dummy-password')

TOKEN_BYTES = 32


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


def new_session_token() -> tuple[str, bytes]:
    # Cookie gets the random token; the database keeps only its SHA-256
    raw = secrets.token_bytes(TOKEN_BYTES)
    cookie_value = base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')
    return cookie_value, hashlib.sha256(raw).digest()


def token_hash_from_cookie(cookie_value: str | None) -> bytes | None:
    if not cookie_value or len(cookie_value) > 64:
        return None
    try:
        raw = base64.urlsafe_b64decode(cookie_value + '=' * (-len(cookie_value) % 4))
    except (binascii.Error, ValueError):
        return None
    if len(raw) != TOKEN_BYTES:
        return None
    return hashlib.sha256(raw).digest()
