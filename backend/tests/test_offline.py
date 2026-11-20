from app.security import (
    hash_password,
    new_session_token,
    token_hash_from_cookie,
    verify_password,
)
from app.timing import server_timing_header


def test_password_hash_is_argon2_and_verifies():
    stored = hash_password('correct horse')
    assert stored.startswith('$argon2id$')
    assert 'correct horse' not in stored
    assert verify_password(stored, 'correct horse')
    assert not verify_password(stored, 'wrong horse')


def test_missing_user_never_verifies():
    assert not verify_password(None, 'chessmaster-dummy-password')
    assert not verify_password(None, 'anything')


def test_session_token_round_trip():
    cookie, digest = new_session_token()
    assert len(digest) == 32
    assert token_hash_from_cookie(cookie) == digest


def test_bad_cookies_are_rejected():
    for value in (None, '', 'short', 'x' * 65, '!!!!', 'AAAA'):
        assert token_hash_from_cookie(value) is None


def test_server_timing_format():
    header = server_timing_header({'pg': 1.234, 'mongo': 0.0}, 5.0)
    assert header == 'pg;dur=1.2, mongo;dur=0.0, app;dur=5.0'


def test_unknown_route_uses_error_shape(offline_client):
    response = offline_client.get('/api/nope')
    assert response.status_code == 404
    assert response.json() == {'error': {'code': 'not_found', 'message': 'Not Found'}}
    assert 'Server-Timing' in response.headers


def test_malformed_game_id_for_pgn_is_404_without_database(offline_client):
    response = offline_client.get('/api/games/' + 'x' * 65 + '/pgn')
    assert response.status_code == 404
    assert response.json() == {'error': {'code': 'not_found', 'message': 'Game not found'}}


def test_validation_error_shape(offline_client):
    response = offline_client.post('/api/auth/register', json={'username': 'ab', 'password': 'short'})
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'validation'


def test_role_field_is_rejected(offline_client):
    body = {'username': 'valid_name', 'password': 'longenough', 'role': 'superuser'}
    response = offline_client.post('/api/auth/register', json=body)
    assert response.status_code == 422


def test_non_json_write_is_rejected(offline_client):
    response = offline_client.post(
        '/api/auth/login',
        content='username=a&password=b',
        headers={'content-type': 'application/x-www-form-urlencoded'},
    )
    assert response.status_code == 415
    assert response.json()['error']['code'] == 'unsupported_media_type'


def test_me_without_cookie_is_401_without_database(offline_client):
    response = offline_client.get('/api/auth/me')
    assert response.status_code == 401
    assert response.json()['error']['code'] == 'unauthenticated'


def test_health_reports_unavailable_postgres(offline_client):
    response = offline_client.get('/api/health')
    assert response.status_code == 503
    assert response.json()['postgres'] == 'unavailable'


def test_oversized_body_is_refused_before_it_is_read(offline_client):
    # Declared length over the limit: answered from the header alone, on any route and without signing in
    from app.main import MAX_BODY_BYTES
    big = b'{"username": "' + b'a' * MAX_BODY_BYTES + b'", "password": "x"}'
    response = offline_client.post('/api/auth/login', content=big, headers={'content-type': 'application/json'})
    assert response.status_code == 413
    assert response.json()['error']['code'] == 'payload_too_large'


def test_oversized_chunked_body_is_cut_off(offline_client):
    # No declared length: counted as it arrives
    from app.main import MAX_BODY_BYTES

    def chunks():
        yield b'{"username": "'
        for _ in range(MAX_BODY_BYTES // 65536 + 2):
            yield b'a' * 65536
        yield b'", "password": "x"}'

    response = offline_client.post('/api/auth/login', content=chunks(), headers={'content-type': 'application/json'})
    assert response.status_code == 413
    assert response.json()['error']['code'] == 'payload_too_large'


def test_ordinary_bodies_pass_the_size_check(offline_client):
    # Reaches validation as before (a bad username is a 422, not a 413)
    response = offline_client.post('/api/auth/register', json={'username': 'a b', 'password': 'longenough1'})
    assert response.status_code == 422
