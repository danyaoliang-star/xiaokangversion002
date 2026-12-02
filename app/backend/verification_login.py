"""Sign in to the isolated TestClient servers used by the verification scripts."""

from unittest.mock import patch


def sign_in(client, username, password):
    code = 'ACD23'
    with patch('backend.login_challenges._new_code', return_value=code):
        challenge = client.post('/api/v1/login-challenges')
    challenge.raise_for_status()
    return client.post('/api/v1/sessions', json={
        'username': username, 'password': password,
        'captcha_id': challenge.json()['id'], 'captcha_code': code,
    })
