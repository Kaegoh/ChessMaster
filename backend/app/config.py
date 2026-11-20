import os
from dataclasses import dataclass


class ConfigError(RuntimeError):
    pass


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    value = raw.strip().lower()
    if value in ('1', 'true', 'yes'):
        return True
    if value in ('0', 'false', 'no'):
        return False
    raise ConfigError(f'{name} must be true or false')


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f'{name} must be a whole number') from exc
    if value <= 0:
        raise ConfigError(f'{name} must be positive')
    return value


@dataclass(frozen=True)
class Settings:
    pg_dsn: str
    mongo_uri: str
    mongo_db: str
    session_days: int
    cookie_secure: bool
    pg_pool_max: int
    pg_wait_seconds: float = 10.0


def load_settings() -> Settings:
    # Connection settings come from the environment so no credential is in the code
    pg_dsn = os.environ.get('CHESSMASTER_PG_DSN', '').strip()
    if not pg_dsn:
        raise ConfigError('CHESSMASTER_PG_DSN is not set. Copy backend/.env.example to backend/.env')
    return Settings(
        pg_dsn=pg_dsn,
        mongo_uri=os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017').strip(),
        mongo_db=os.environ.get('CHESSMASTER_MONGO_DB', 'chessmaster').strip(),
        session_days=_positive_int('CHESSMASTER_SESSION_DAYS', 7),
        cookie_secure=_flag('CHESSMASTER_COOKIE_SECURE', False),
        pg_pool_max=_positive_int('CHESSMASTER_PG_POOL_MAX', 10),
    )
