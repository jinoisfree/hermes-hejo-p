"""Bounded employee OAuth worker. URLs, state and PKCE stay out of disk journals."""
import contextlib
import json
import logging
import os
from pathlib import Path
import select
import subprocess
import sys
import time
from urllib.parse import urlsplit

from hermes_facility import google_connection as connection

# Keep the existing service scopes: role and approval checks remain independent.
SCOPES = [
    'openid', 'https://www.googleapis.com/auth/userinfo.email',
    'https://www.googleapis.com/auth/gmail.readonly',
    'https://www.googleapis.com/auth/gmail.send',
    'https://www.googleapis.com/auth/calendar.events',
    'https://www.googleapis.com/auth/calendar.calendarlist',
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/gmail.settings.basic',
    'https://mail.google.com/', 'https://www.googleapis.com/auth/calendar',
    'https://www.googleapis.com/auth/drive', 'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/documents', 'https://www.googleapis.com/auth/presentations',
    'https://www.googleapis.com/auth/contacts.readonly',
]


def authorization_url(value):
    if not isinstance(value, str) or len(value) > 16384 or any(ord(c) < 32 for c in value):
        raise ValueError('AUTH_FAILED')
    parts = urlsplit(value)
    if (parts.scheme != 'https' or parts.hostname != 'accounts.google.com'
            or parts.username or parts.password or parts.port not in (None, 443)
            or not parts.path.startswith('/o/oauth2/')):
        raise ValueError('AUTH_FAILED')
    return value


def start(root, profile, *, clock=time.time):
    job = connection.begin(root, profile, clock=clock)
    process = None
    try:
        process = subprocess.Popen(
            [sys.executable, '-B', '-m', __name__, str(Path(root).resolve()), profile, job['session_id']],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, 'HERMES_HOME': str(Path(root).resolve()),
                 'PYTHONPATH': str(Path(__file__).resolve().parents[1]) + os.pathsep + os.environ.get('PYTHONPATH', ''),
                 'HERMES_DISABLE_LAZY_INSTALLS': '1', 'PYTHONUNBUFFERED': '1'})
        # The one response is an authorization URL in a pipe, never a state file.
        # Read bounded bytes; a missing newline cannot block the CLI indefinitely.
        deadline = time.monotonic() + 15
        raw = bytearray()
        while b'\n' not in raw:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                raise ValueError('AUTH_FAILED')
            part = os.read(process.stdout.fileno(), 4096)
            if not part or len(raw) + len(part) > 16384: raise ValueError('AUTH_FAILED')
            raw.extend(part)
        url = authorization_url(raw.decode().strip())
        return dict(job, verification_url=url,
                    instruction='서버 Mac의 브라우저에서 Google 계정을 선택해 주세요. 다른 Mac의 브라우저에서는 완료할 수 없습니다.')
    except (OSError, ValueError, UnicodeError):
        if process is not None and process.poll() is None:
            process.terminate()
        connection.fail(root, profile, job['session_id'], 'AUTH_FAILED')
        return {'outcome': 'failed', 'reason': 'AUTH_FAILED'}
    finally:
        if process is not None and process.stdout is not None: process.stdout.close()


def verify(credentials):
    from google.auth.transport.requests import Request
    from google.oauth2.id_token import verify_oauth2_token
    from googleapiclient.discovery import build
    granted = credentials.granted_scopes if credentials.granted_scopes is not None else credentials.scopes
    if not set(SCOPES).issubset(set(granted or [])): raise ValueError('SCOPE_MISSING')
    claims = verify_oauth2_token(credentials.id_token, Request(), credentials.client_id)
    if not claims.get('email_verified') or not claims.get('sub') or not claims.get('email'):
        raise ValueError('IDENTITY_INVALID')
    account = claims['email'].casefold()
    gmail = build('gmail', 'v1', credentials=credentials, cache_discovery=False)
    observed = gmail.users().getProfile(userId='me').execute().get('emailAddress', '').casefold()
    calendar = build('calendar', 'v3', credentials=credentials, cache_discovery=False)
    primary = calendar.calendarList().get(calendarId='primary').execute()
    if observed != account or primary.get('id', '').casefold() != account or primary.get('accessRole') != 'owner':
        raise ValueError('IDENTITY_INVALID')
    return {'email': account, 'subject': claims['sub']}


def authorize(root, publish, *, factory=None, verifier=verify):
    if factory is None:
        from google_auth_oauthlib.flow import InstalledAppFlow
        factory = InstalledAppFlow.from_client_secrets_file
    client = connection.checked_path(Path(root).resolve(), 'google_client_secret.json')
    flow = factory(str(client), SCOPES, autogenerate_code_verifier=True)
    # Capture only the library's prompt. It must not reach stdout/log handlers.
    class Prompt:
        def write(self, text):
            text = text.strip()
            if text: publish(authorization_url(text))
        def flush(self): pass
    with contextlib.redirect_stdout(Prompt()):
        credentials = flow.run_local_server(
            host='localhost', bind_addr='127.0.0.1', port=0, open_browser=False,
            timeout_seconds=connection.AUTH_SECONDS, authorization_prompt_message='{url}',
            access_type='offline', prompt='select_account consent')
    identity = verifier(credentials)
    return identity, json.loads(credentials.to_json())


def worker(root, profile, session):
    # google-auth-oauthlib logs its authorization URL; urllib may log callbacks.
    # This dedicated worker has no user logging or stderr output.
    logging.disable(logging.CRITICAL)
    try:
        connection.worker_started(root, profile, session)
        paths = connection._paths(root, profile)
        with connection.locked(paths[5]): connection._active(paths[3], session, time.time)
        pipe = sys.stdout
        def publish(url):
            pipe.write(url + '\n'); pipe.flush()
        def active_verifier(credentials):
            with connection.locked(connection._use_lock(paths)):
                with connection.locked(paths[5]):
                    connection._active(paths[3], session, time.time)
                return verify(credentials)
        identity, credentials = authorize(root, publish, verifier=active_verifier)
        connection.complete(root, profile, session, identity, credentials)
        return 0
    except Exception as error:
        reason = str(error) if isinstance(error, ValueError) else 'AUTH_FAILED'
        if type(error).__name__ == 'WSGITimeoutError': reason = 'TIMEOUT'
        if type(error).__name__ == 'AccessDeniedError': reason = 'ACCESS_DENIED'
        try: connection.fail(root, profile, session, reason)
        except (OSError, ValueError): pass
        return 1


if __name__ == '__main__':
    raise SystemExit(worker(*sys.argv[1:]) if len(sys.argv) == 4 else 2)
