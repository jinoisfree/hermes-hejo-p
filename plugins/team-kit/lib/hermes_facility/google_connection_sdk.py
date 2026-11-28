"""Scoped Google SDK transport. Business commands and approvals stay in packs."""
from contextlib import contextmanager
from contextvars import ContextVar

from hermes_facility import google_connection

_CURRENT = ContextVar('employee_google_sdk', default=None)
VERSIONS = {'gmail': 'v1', 'calendar': 'v3', 'drive': 'v3', 'people': 'v1', 'sheets': 'v4', 'docs': 'v1'}


class Scope:
    def __init__(self, factory, credentials, account):
        self.factory, self.credentials, self.account = factory, credentials, account
        self.active = True

    def check(self):
        if not self.active or _CURRENT.get() is not self:
            raise ValueError('ACCOUNT_CHANGED')


class Guarded:
    """An escaped discovery Resource/HttpRequest cannot execute after its lease."""
    def __init__(self, target, state):
        self._target, self._state = target, state

    def __getattr__(self, key):
        self._state.check()
        value = getattr(self._target, key)
        if not callable(value):
            return value if isinstance(value, (str, int, float, bool, bytes, dict, list, tuple, type(None))) else Guarded(value, self._state)
        def call(*args, **kwargs):
            self._state.check()
            answer = value(*args, **kwargs)
            return answer if isinstance(answer, (str, int, float, bool, bytes, dict, list, tuple, type(None))) else Guarded(answer, self._state)
        return call


def build_service(kind, version):
    state = _CURRENT.get()
    if state is None: raise ValueError('GOOGLE_SCOPE_REQUIRED')
    state.check()
    if VERSIONS.get(kind) != version: raise ValueError('GOOGLE_SERVICE_UNSUPPORTED')
    return Guarded(state.factory(kind, version, credentials=state.credentials, cache_discovery=False), state)


class BoundAPI:
    """A worker may retain an API handle, but never a credential or live lease.

    Rebuild the request under its original binding immediately before execute.
    This lets existing paged consumers retain their API shape while every page
    and every queued write rechecks the employee binding.
    """
    def __init__(self, root, profile, binding_id, kind, version, *, factory=None, calls=()):
        self.root, self.profile, self.binding_id = root, profile, binding_id
        self.kind, self.version, self.factory, self.calls = kind, version, factory, calls
        self.headers = {}

    def __getattr__(self, name):
        def method(*args, **kwargs):
            if name == 'execute':
                with scope(self.root, self.profile, binding_id=self.binding_id, factory=self.factory):
                    request = build_service(self.kind, self.version)
                    for key, positional, named in self.calls:
                        request = getattr(request, key)(*positional, **named)
                    if any(key.casefold() != 'if-match' for key in self.headers):
                        raise ValueError('GOOGLE_HEADERS_UNSAFE')
                    if self.headers: request.headers.update(self.headers)
                    return request.execute(*args, **kwargs)
            return BoundAPI(self.root, self.profile, self.binding_id, self.kind, self.version,
                            factory=self.factory, calls=(*self.calls, (name, args, kwargs)))
        return method


@contextmanager
def scope(root, profile, *, binding_id=None, factory=None):
    from hermes_facility import team_registry as team
    if not team.has_access(profile, 'personal'): raise ValueError('WRONG_OWNER')
    if factory is None:
        from googleapiclient.discovery import build
        factory = build
    with google_connection.sdk_credentials(root, profile, binding_id=binding_id) as (credentials, account):
        state = Scope(factory, credentials, account)
        token = _CURRENT.set(state)
        try:
            actual = build_service('gmail', 'v1').users().getProfile(userId='me').execute().get('emailAddress', '').casefold()
            if actual != account['email'].casefold(): raise ValueError('IDENTITY_INVALID')
            yield state
        finally:
            state.active = False
            _CURRENT.reset(token)


_OUTPUT = ContextVar('employee_google_output', default=None)


def emit(value, *, file=None):
    output = _OUTPUT.get()
    if output is None:
        print(value, **({'file': file} if file else {}))
    elif file is not None:
        raise ValueError('GOOGLE_REQUEST_FAILED')
    else:
        output.append(str(value))


@contextmanager
def output():
    rows = []
    token = _OUTPUT.set(rows)
    try: yield rows
    finally: _OUTPUT.reset(token)
