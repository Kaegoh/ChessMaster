import re

from fastapi import APIRouter, Depends, Request, Response
from psycopg import errors as pg_errors
from pydantic import BaseModel, ConfigDict, Field

from ..db import Databases, pg_execute, pg_one
from ..deps import SESSION_COOKIE, CurrentUser, get_db, require_user
from ..errors import ApiError
from ..security import (
    hash_password,
    needs_rehash,
    new_session_token,
    token_hash_from_cookie,
    verify_password,
)

router = APIRouter(prefix='/api/auth', tags=['auth'])

USERNAME_PATTERN = r'^[A-Za-z0-9_-]{3,20}$'


class RegisterBody(BaseModel):
    # Unknown fields such as role are rejected
    model_config = ConfigDict(extra='forbid')
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=8, max_length=128)


class LoginBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=128)


def _set_session_cookie(request: Request, response: Response, cookie_value: str) -> None:
    settings = request.app.state.settings
    response.set_cookie(
        SESSION_COOKIE,
        cookie_value,
        max_age=settings.session_days * 86400,
        path='/api',
        httponly=True,
        samesite='lax',
        secure=settings.cookie_secure,
    )


def _create_session(conn, user_id: int, days: int) -> str:
    cookie_value, token_hash = new_session_token()
    pg_execute(
        conn,
        """
        INSERT INTO app_session (token_hash, user_id, expires_at)
        VALUES (%s, %s, CURRENT_TIMESTAMP + make_interval(days => %s))
        """,
        (token_hash, user_id, days),
    )
    return cookie_value


@router.post('/register', status_code=201)
def register(body: RegisterBody, request: Request, response: Response, db: Databases = Depends(get_db)):
    password_hash = hash_password(body.password)
    days = request.app.state.settings.session_days
    try:
        # Account and first session commit together
        with db.transaction() as conn:
            row = pg_one(
                conn,
                """
                INSERT INTO users (username, password_hash)
                VALUES (%s, %s)
                RETURNING user_id, username, role
                """,
                (body.username, password_hash),
            )
            cookie_value = _create_session(conn, row['user_id'], days)
    except pg_errors.UniqueViolation as exc:
        if exc.diag.constraint_name == 'users_username_unique':
            raise ApiError(409, 'username_taken', 'That username is already taken') from exc
        raise
    _set_session_cookie(request, response, cookie_value)
    user = CurrentUser(id=row['user_id'], username=row['username'], role=row['role'])
    return {'user': user.public()}


@router.post('/login')
def login(body: LoginBody, request: Request, response: Response, db: Databases = Depends(get_db)):
    row = None
    # A name no account can have (other characters, a NUL) is answered like an unknown one, without a query
    if re.fullmatch(USERNAME_PATTERN, body.username):
        with db.transaction() as conn:
            row = pg_one(
                conn,
                'SELECT user_id, username, role, password_hash FROM users WHERE lower(username) = lower(%s)',
                (body.username,),
            )
    # Verify outside the transaction so the slow hash does not hold a connection
    stored_hash = row['password_hash'] if row else None
    if not verify_password(stored_hash, body.password):
        raise ApiError(401, 'invalid_credentials', 'Wrong username or password')

    days = request.app.state.settings.session_days
    new_hash = hash_password(body.password) if needs_rehash(stored_hash) else None
    with db.transaction() as conn:
        pg_execute(
            conn,
            'DELETE FROM app_session WHERE user_id = %s AND expires_at <= CURRENT_TIMESTAMP',
            (row['user_id'],),
        )
        if new_hash:
            pg_execute(conn, 'UPDATE users SET password_hash = %s WHERE user_id = %s', (new_hash, row['user_id']))
        cookie_value = _create_session(conn, row['user_id'], days)
    _set_session_cookie(request, response, cookie_value)
    user = CurrentUser(id=row['user_id'], username=row['username'], role=row['role'])
    return {'user': user.public()}


@router.post('/logout', status_code=204)
def logout(request: Request, db: Databases = Depends(get_db)):
    token_hash = token_hash_from_cookie(request.cookies.get(SESSION_COOKIE))
    if token_hash is not None:
        with db.transaction() as conn:
            pg_execute(conn, 'DELETE FROM app_session WHERE token_hash = %s', (token_hash,))
    response = Response(status_code=204)
    settings = request.app.state.settings
    response.delete_cookie(SESSION_COOKIE, path='/api', httponly=True, samesite='lax', secure=settings.cookie_secure)
    return response


@router.get('/me')
def me(user: CurrentUser = Depends(require_user)):
    return {'user': user.public()}
