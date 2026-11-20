from dataclasses import dataclass

from fastapi import Depends, Request

from .db import Databases, pg_one
from .errors import ApiError
from .security import token_hash_from_cookie

SESSION_COOKIE = 'cm_session'


@dataclass(frozen=True)
class CurrentUser:
    id: int
    username: str
    role: str

    def public(self) -> dict:
        return {'id': self.id, 'username': self.username, 'role': self.role}


def get_db(request: Request) -> Databases:
    return request.app.state.db


def optional_user(request: Request, db: Databases = Depends(get_db)) -> CurrentUser | None:
    token_hash = token_hash_from_cookie(request.cookies.get(SESSION_COOKIE))
    if token_hash is None:
        return None
    # Expired sessions are treated as absent
    with db.transaction() as conn:
        row = pg_one(
            conn,
            """
            SELECT u.user_id, u.username, u.role
            FROM app_session s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > CURRENT_TIMESTAMP
            """,
            (token_hash,),
        )
    if row is None:
        return None
    return CurrentUser(id=row['user_id'], username=row['username'], role=row['role'])


def require_user(user: CurrentUser | None = Depends(optional_user)) -> CurrentUser:
    if user is None:
        raise ApiError(401, 'unauthenticated', 'Sign in to continue')
    return user


def require_superuser(user: CurrentUser = Depends(require_user)) -> CurrentUser:
    if user.role != 'superuser':
        raise ApiError(403, 'forbidden', 'Superuser access is required')
    return user
