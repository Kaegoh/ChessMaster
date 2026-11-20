import time
from contextlib import contextmanager
from contextvars import ContextVar

# Per request database time in milliseconds, keyed by store name
_durations: ContextVar[dict | None] = ContextVar('durations', default=None)


def start_request() -> dict:
    durations = {'pg': 0.0, 'mongo': 0.0}
    _durations.set(durations)
    return durations


@contextmanager
def timed(store: str):
    started = time.perf_counter()
    try:
        yield
    finally:
        durations = _durations.get()
        if durations is not None:
            durations[store] = durations.get(store, 0.0) + (time.perf_counter() - started) * 1000


def server_timing_header(durations: dict, total_ms: float) -> str:
    parts = [f'{name};dur={value:.1f}' for name, value in durations.items()]
    parts.append(f'app;dur={total_ms:.1f}')
    return ', '.join(parts)
