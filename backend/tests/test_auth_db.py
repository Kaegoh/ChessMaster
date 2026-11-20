from concurrent.futures import ThreadPoolExecutor

PASSWORD = 'longenough1'


def register(client, username, password=PASSWORD):
    return client.post('/api/auth/register', json={'username': username, 'password': password})


def test_register_signs_in_and_stores_hash(client, make_username, db_conn):
    name = make_username()
    response = register(client, name)
    assert response.status_code == 201
    user = response.json()['user']
    assert user['username'] == name and user['role'] == 'user'
    cookie = response.headers['set-cookie'].lower()
    assert 'httponly' in cookie and 'samesite=lax' in cookie and 'path=/api' in cookie

    stored = db_conn.execute('SELECT password_hash FROM users WHERE user_id = %s', (user['id'],)).fetchone()[0]
    assert stored.startswith('$argon2id$') and PASSWORD not in stored

    me = client.get('/api/auth/me')
    assert me.status_code == 200 and me.json()['user']['id'] == user['id']


def test_duplicate_username_ignoring_case(client, make_username):
    name = make_username()
    assert register(client, name).status_code == 201
    response = register(client, name.upper())
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'username_taken'


def test_simultaneous_registration_creates_one_account(client, make_username):
    name = make_username()
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(lambda _: register(client, name).status_code, range(2)))
    assert codes == [201, 409]


def test_login_wrong_password_and_unknown_user_look_the_same(client, make_username):
    name = make_username()
    register(client, name)
    client.cookies.clear()
    wrong = client.post('/api/auth/login', json={'username': name, 'password': 'not-the-password'})
    unknown = client.post('/api/auth/login', json={'username': name + 'x', 'password': PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_login_is_case_insensitive_and_logout_ends_session(client, make_username):
    name = make_username()
    register(client, name)
    client.cookies.clear()
    login = client.post('/api/auth/login', json={'username': name.upper(), 'password': PASSWORD})
    assert login.status_code == 200 and login.json()['user']['username'] == name
    assert client.get('/api/auth/me').status_code == 200

    cookie_value = client.cookies.get('cm_session')
    assert client.post('/api/auth/logout').status_code == 204
    client.cookies.set('cm_session', cookie_value, path='/api')
    assert client.get('/api/auth/me').status_code == 401


def test_expired_session_is_rejected(client, make_username, db_conn):
    name = make_username()
    user_id = register(client, name).json()['user']['id']
    db_conn.execute(
        "UPDATE app_session SET created_at = now() - interval '2 days', expires_at = now() - interval '1 day' "
        'WHERE user_id = %s',
        (user_id,),
    )
    assert client.get('/api/auth/me').status_code == 401


def test_database_rejects_bad_username_directly(db_conn):
    import psycopg
    import pytest

    with pytest.raises(psycopg.errors.CheckViolation):
        db_conn.execute("INSERT INTO users (username, password_hash) VALUES ('bad name!', 'x')")


def test_health_ok(client):
    response = client.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'postgres': 'ok', 'mongo': 'ok'}
    assert 'pg;dur=' in response.headers['Server-Timing']


def test_login_with_impossible_usernames_is_a_plain_401(client):
    # Characters no account can have, a NUL included, look like any unknown user and never reach the database
    for name in ('a\x00b', 'no spaces', 'x' * 20 + '!', '%'):
        response = client.post('/api/auth/login', json={'username': name, 'password': PASSWORD})
        assert response.status_code in (401, 422), name
        assert response.status_code != 500
    assert client.post('/api/auth/login', json={'username': 'a\x00b', 'password': PASSWORD}).json()['error'][
        'code'] == 'invalid_credentials'
