import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .config import Settings, load_settings
from .db import Databases
from . import explorer as explorer_counts
from .errors import error_body, install_handlers
from .routers import auth, endgames, explorer, games, health, players, playlists, uploads
from .timing import server_timing_header, start_request

log = logging.getLogger('chessmaster')
UNSAFE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}
# Largest request body accepted. The biggest legitimate one is an upload of 2 MB of PGN, which grows when
# its quotes and line breaks are escaped as JSON; everything else is a few hundred bytes.
MAX_BODY_BYTES = 4 * 1024 * 1024


class BodyLimit:
    # Refuses oversized bodies before they are buffered and parsed. Field limits such as max_length only
    # apply after the whole body is in memory, so without this any client could make the server hold
    # hundreds of megabytes. Works on the declared length and, for chunked bodies, on the bytes received.
    def __init__(self, app, limit: int = MAX_BODY_BYTES):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        declared = dict(scope['headers']).get(b'content-length')
        if declared is not None and (not declared.isdigit() or int(declared) > self.limit):
            response = JSONResponse(error_body('payload_too_large', self._message()), status_code=413,
                                    headers={'Connection': 'close'})
            await response(scope, receive, send)
            return
        received = 0
        refused = False

        async def limited_receive():
            # Counts the body as it arrives. Once over the limit this answers 413 itself and hands the
            # application an empty, finished body, so nothing more is buffered or parsed.
            nonlocal received, refused
            if refused:
                return {'type': 'http.request', 'body': b'', 'more_body': False}
            message = await receive()
            if message['type'] == 'http.request':
                received += len(message.get('body', b''))
                if received > self.limit:
                    refused = True
                    response = JSONResponse(error_body('payload_too_large', self._message()), status_code=413,
                                            headers={'Connection': 'close'})
                    await response(scope, receive, send)
                    return {'type': 'http.request', 'body': b'', 'more_body': False}
            return message

        async def guarded_send(message):
            # After a refusal the application's own answer (to the empty body) is dropped
            if not refused:
                await send(message)

        await self.app(scope, limited_receive, guarded_send)

    def _message(self) -> str:
        return f'Request body over {self.limit // (1024 * 1024)} MB'


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Databases(settings)
        db.open()
        app.state.db = db
        # Explorer count changes recorded by a request that never finished are applied now
        try:
            explorer_counts.drain(db)
        except Exception:
            log.exception('Pending explorer count changes were not applied at start')
        try:
            yield
        finally:
            db.close()

    app = FastAPI(title='ChessMaster API', lifespan=lifespan)
    app.state.settings = settings
    install_handlers(app)

    @app.middleware('http')
    async def json_only_and_timing(request: Request, call_next):
        started = time.perf_counter()
        durations = start_request()
        # Writes with a body must be JSON, which blocks plain cross-site form posts
        has_body = request.headers.get('content-length', '0') != '0' or 'transfer-encoding' in request.headers
        if request.method in UNSAFE_METHODS and has_body:
            content_type = request.headers.get('content-type', '')
            if not content_type.split(';')[0].strip().lower() == 'application/json':
                response = JSONResponse(error_body('unsupported_media_type', 'Send JSON'), status_code=415)
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        total_ms = (time.perf_counter() - started) * 1000
        response.headers['Server-Timing'] = server_timing_header(durations, total_ms)
        return response

    app.add_middleware(BodyLimit)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(games.router)
    app.include_router(playlists.router)
    app.include_router(uploads.router)
    app.include_router(players.router)
    app.include_router(explorer.router)
    app.include_router(endgames.router)
    return app


logging.basicConfig(level=logging.INFO)
