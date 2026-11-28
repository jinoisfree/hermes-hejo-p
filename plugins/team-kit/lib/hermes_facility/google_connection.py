"""Employee Google bindings in the owner vault; credentials never enter receipts.

The existing connection journal is a commit barrier, not a backup of the vault
or credentials. Missing employee entries are legacy; every present entry fails
closed until the binding, envelope and journal all agree.
"""
import json
import errno
import os
from pathlib import Path
import re
import stat
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

_REQUEST = ContextVar("employee_google_request_binding", default=None)

from hermes_facility.config_assembly import (
    CONFIG, atomic_write, checked_path, locked, yaml_bytes, yaml_load,
)

VERSION = 1
AUTH_SECONDS = 900


def _paths(root, profile):
    root = Path(root).resolve()
    if not isinstance(profile, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', profile):
        raise ValueError('UNSAFE_PATH')
    roster_path = checked_path(root, 'owner/team.yaml')
    roster = yaml_load(roster_path.read_bytes()).get('agents')
    if not isinstance(roster, dict) or profile not in roster:
        raise ValueError('PROFILE_MISSING')
    relative = Path('.') if profile == 'default' else Path('profiles') / profile
    home = checked_path(root, str(relative))
    token = checked_path(root, str(relative / 'hejo/google-token.json'))
    from hermes_facility.account_connect import record_path
    journal = checked_path(root, str(record_path(home, 'google-personal').relative_to(root)))
    vault = checked_path(root, 'owner/vault.yaml')
    lock = checked_path(root, 'owner/.app-connect.lock')
    config = checked_path(root, str(relative / 'config.yaml'))
    return root, home, token, journal, vault, lock, config


def _vault(path):
    raw = path.read_bytes() if path.exists() else b''
    return raw, yaml_load(raw)


def _entry(vault, profile):
    if 'google_connections' not in vault:
        return None
    section = vault['google_connections']
    if (not isinstance(section, dict) or type(section.get('version')) is not int
            or section['version'] != VERSION or not isinstance(section.get('profiles'), dict)):
        raise ValueError('CONNECTION_INVALID')
    profiles = section['profiles']
    if profile not in profiles:
        return None
    row = profiles[profile]
    if not isinstance(row, dict) or row.get('scope') != 'personal' or 'account' not in row:
        raise ValueError('CONNECTION_INVALID')
    account = row['account']
    if account is not None:
        if not isinstance(account, dict) or any(not isinstance(account.get(k), str) or not account[k]
                                               for k in ('email', 'subject', 'binding_id')):
            raise ValueError('CONNECTION_INVALID')
    return row


def _set(vault, profile, account):
    # Validate the entire versioned container before adding an entry.
    _entry(vault, profile)
    section = vault.setdefault('google_connections', {'version': VERSION, 'profiles': {}})
    section['profiles'][profile] = {'scope': 'personal', 'account': account}


def _save_vault(path, original, vault):
    body = yaml_bytes(vault)
    if (path.read_bytes() if path.exists() else b'') != original:
        raise ValueError('VAULT_CONFLICT')
    atomic_write(path, body)


def _read_job(path):
    if not path.exists(): return {}
    row = json.loads(path.read_bytes())
    if not isinstance(row, dict): raise ValueError('CONNECTION_INVALID')
    return row


def _use_lock(paths):
    return checked_path(paths[0], str((paths[1] / 'state/connections/google-use.lock').relative_to(paths[0])))


@contextmanager
def _mutation(paths):
    # The employee lock serializes request starts/refresh/disconnect. The vault
    # lock only covers disk commits, never a network wait.
    with locked(_use_lock(paths)):
        with locked(paths[5]): yield


@contextmanager
def access(root, profile, *, binding_id=None):
    """Consumers hold this lease until their Google request has finished."""
    paths = _paths(root, profile)
    with locked(_use_lock(paths)):
        with locked(paths[5]):
            value = _resolve(paths, profile)
            pending = _REQUEST.get()
            if pending and pending[:2] == (str(paths[0]), profile) and value['account']['binding_id'] != pending[2]:
                raise ValueError('ACCOUNT_CHANGED')
            if binding_id is not None and value['account']['binding_id'] != binding_id:
                raise ValueError('ACCOUNT_CHANGED')
        yield value


@contextmanager
def request_binding(root, profile, expected):
    """Pin a native approved invocation without holding a lock during human input."""
    require_job_binding(root, profile, expected)
    token = _REQUEST.set((str(Path(root).resolve()), profile, expected))
    try: yield
    finally: _REQUEST.reset(token)


def save_refresh(root, profile, binding_id, credentials):
    """A stale worker cannot resurrect or replace the current credentials."""
    paths = _paths(root, profile)
    with locked(paths[5]):
        value = _resolve(paths, profile)
        if value['account']['binding_id'] != binding_id: raise ValueError('ACCOUNT_CHANGED')
        if not isinstance(credentials, dict) or not credentials.get('token'):
            raise ValueError('CREDENTIALS_UNSAFE')
        envelope = {'version': VERSION, 'binding_id': binding_id, 'credentials': credentials}
        atomic_write(paths[2], json.dumps(envelope).encode())


@contextmanager
def sdk_credentials(root, profile, *, binding_id=None):
    """SDK consumers share the same request lease and refresh commit guard."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    with access(root, profile, binding_id=binding_id) as value:
        credentials = Credentials.from_authorized_user_info(value['credentials'])
        if not credentials.valid:
            credentials.refresh(Request())
            save_refresh(root, profile, value['account']['binding_id'], json.loads(credentials.to_json()))
        yield credentials, value['account']


def probe(root, profile):
    from googleapiclient.discovery import build
    with sdk_credentials(root, profile) as (credentials, account):
        api = build('gmail', 'v1', credentials=credentials, cache_discovery=False)
        actual = api.users().getProfile(userId='me').execute().get('emailAddress', '').casefold()
        if actual != account['email'].casefold(): raise ValueError('IDENTITY_INVALID')
    return 'connected', 'GOOGLE_VERIFIED', 'employee_google_check'


def _write_job(path, row):
    atomic_write(path, (json.dumps(row, sort_keys=True) + '\n').encode())


def _private_folder(path):
    if path.exists():
        if not path.is_dir() or stat.S_IMODE(path.stat().st_mode) != 0o700:
            raise ValueError('CREDENTIALS_UNSAFE')
    else:
        path.mkdir(mode=0o700, parents=True)


def _disable(config):
    from hermes_facility.config_assembly import disable_legacy_google
    value = yaml_load(config.read_bytes(), CONFIG)
    # Always compose from the owner binding, including after reconnect.
    disable_legacy_google(value)
    atomic_write(config, yaml_bytes(value, CONFIG))


def lookup(root, profile):
    """No file creation, migration, token refresh or account fallback on reads."""
    root = Path(root).resolve()
    row = _entry(_vault(checked_path(root, 'owner/vault.yaml'))[1], profile)
    if row is not None: _paths(root, profile)
    return row


def _resolve(paths, profile):
    _, _, token, journal, vault, _, _ = paths
    row = _entry(_vault(vault)[1], profile)
    if row is None: raise ValueError('LEGACY_CONNECTION')
    if row['account'] is None: raise ValueError('NOT_CONNECTED')
    job = _read_job(journal)
    if job.get('phase') != 'applied': raise ValueError('CONNECTION_PENDING')
    if not token.is_file() or stat.S_IMODE(token.stat().st_mode) != 0o600:
        raise ValueError('CREDENTIALS_UNSAFE')
    _private_folder(token.parent)
    envelope = json.loads(token.read_bytes())
    if (not isinstance(envelope, dict) or type(envelope.get('version')) is not int
            or envelope['version'] != VERSION
            or envelope.get('binding_id') != row['account']['binding_id']
            or job.get('binding_id') != envelope['binding_id']
            or not isinstance(envelope.get('credentials'), dict)):
        raise ValueError('CONNECTION_INVALID')
    pending = _REQUEST.get()
    if pending and pending[:2] == (str(paths[0]), profile) and row['account']['binding_id'] != pending[2]:
        raise ValueError('ACCOUNT_CHANGED')
    return {'account': row['account'], 'credentials': envelope['credentials']}


def resolve(root, profile):
    paths = _paths(root, profile)
    # Reading a binding must not create state, even for a malformed entry.
    return _resolve(paths, profile)


def job_binding(root, profile):
    """Capture an opaque binding for approval/undo/queued work, never a token."""
    if lookup(root, profile) is None: return None
    return resolve(root, profile)['account']['binding_id']


def require_job_binding(root, profile, expected):
    if job_binding(root, profile) != expected: raise ValueError('ACCOUNT_CHANGED')


def tool_available(root, profile, name, *, legacy_enabled):
    """Live capability probe for the existing PluginContext.check_fn contract."""
    from hermes_facility import team_registry as team
    try:
        if team.has_access(profile, 'personal') and lookup(root, profile) is not None:
            if name == 'google_reauth': return False
            resolve(root, profile)
            return True
        return legacy_enabled
    except (ValueError, OSError): return False


def _disconnect(paths, profile):
    _, _, token, journal, vault, _, config = paths
    original, value = _vault(vault)
    _entry(value, profile)
    _write_job(journal, {'phase': 'disconnecting'})
    _disable(config)
    _set(value, profile, None)
    _save_vault(vault, original, value)
    token.unlink(missing_ok=True)
    _write_job(journal, {'phase': 'disconnected'})


def disconnect(root, profile):
    paths = _paths(root, profile)
    with _mutation(paths):
        _disconnect(paths, profile)
    return {'outcome': 'done', 'reason': 'DISCONNECTED'}


def begin(root, profile, *, clock=time.time):
    paths = _paths(root, profile)
    with _mutation(paths):
        current = _entry(_vault(paths[4])[1], profile)
        previous = current['account']['binding_id'] if current and current['account'] else None
        prior = _read_job(paths[3])
        stable = ((prior.get('phase') == 'applied' and prior.get('binding_id') == previous)
                  or (prior.get('phase') == 'authorizing' and prior.get('previous_binding_id') == previous))
        if not stable: previous = None
        if previous:
            # Permission renewal is pinned to the existing verified identity.
            # Keep the old envelope in place until a successful replacement;
            # no credential backup or account copy goes into the journal.
            _disable(paths[6])
        else:
            _disconnect(paths, profile)
        session = str(uuid.uuid4())
        job = {'phase': 'authorizing', 'session_id': session, 'at': clock()}
        if previous: job['previous_binding_id'] = previous
        _write_job(paths[3], job)
    return {'outcome': 'pending', 'reason': 'AUTH_REQUIRED', 'session_id': session, 'expires_in': AUTH_SECONDS}


def _active(path, session, clock):
    row = _read_job(path)
    if (not isinstance(session, str) or row.get('session_id') != session
            or row.get('phase') != 'authorizing'):
        raise ValueError('NO_ACTIVE_JOB')
    if clock() - row['at'] >= AUTH_SECONDS: raise ValueError('TIMEOUT')
    return row


def complete(root, profile, session, identity, credentials, *, clock=time.time):
    if (not isinstance(identity, dict)
            or any(not isinstance(identity.get(k), str) or not identity[k] for k in ('email', 'subject'))
            or not isinstance(credentials, dict) or not credentials.get('token')):
        raise ValueError('IDENTITY_INVALID')
    paths = _paths(root, profile)
    # Reject foreign/expired jobs before even creating a per-employee lock file.
    # The same check under both locks remains the commit authorization.
    _active(paths[3], session, clock)
    with _mutation(paths):
        job = _active(paths[3], session, clock)
        original, value = _vault(paths[4])
        row = _entry(value, profile)
        if job.get('previous_binding_id'):
            account = row.get('account') if row else None
            if not account or account['binding_id'] != job['previous_binding_id']: raise ValueError('VAULT_CONFLICT')
            if account['subject'] != identity['subject'] or account['email'].casefold() != identity['email'].casefold():
                raise ValueError('IDENTITY_INVALID')
        elif row is None or row['account'] is not None:
            raise ValueError('CONNECTION_INVALID')
        binding = str(uuid.uuid4())
        job = dict(job, phase='committing', binding_id=binding)
        _write_job(paths[3], job)
        _private_folder(paths[2].parent)
        envelope = {'version': VERSION, 'binding_id': binding, 'credentials': credentials}
        atomic_write(paths[2], json.dumps(envelope).encode())
        _set(value, profile, {'email': identity['email'], 'subject': identity['subject'], 'binding_id': binding})
        _save_vault(paths[4], original, value)
        _write_job(paths[3], dict(job, phase='applied', binding_id=binding))
    return {'outcome': 'done', 'reason': 'CONNECTED'}


def cancel(root, profile, session):
    paths = _paths(root, profile)
    before = _read_job(paths[3])
    if before.get('phase') not in {'authorizing', 'committing'} or before.get('session_id') != session:
        return {'outcome': 'refused', 'reason': 'NO_ACTIVE_JOB'}
    with _mutation(paths):
        job = _read_job(paths[3])
        if job.get('phase') not in {'authorizing', 'committing'} or job.get('session_id') != session:
            return {'outcome': 'refused', 'reason': 'NO_ACTIVE_JOB'}
        _abort(paths, profile, job, 'CANCELLED')
    return {'outcome': 'done', 'reason': 'CANCELLED'}


def fail(root, profile, session, reason):
    if reason not in {'ACCESS_DENIED', 'SCOPE_MISSING', 'IDENTITY_INVALID', 'AUTH_FAILED', 'TIMEOUT'}:
        reason = 'AUTH_FAILED'
    paths = _paths(root, profile)
    with _mutation(paths):
        job = _read_job(paths[3])
        if job.get('phase') not in {'authorizing', 'committing'} or job.get('session_id') != session:
            return {'outcome': 'refused', 'reason': 'NO_ACTIVE_JOB'}
        _abort(paths, profile, job, reason)
    return {'outcome': 'failed', 'reason': reason}


def _abort(paths, profile, job, reason):
    current = _entry(_vault(paths[4])[1], profile)
    if current and current['account'] is not None:
        bound = current['account']['binding_id']
        if bound not in {job.get('binding_id'), job.get('previous_binding_id')}:
            raise ValueError('VAULT_CONFLICT')
        if bound == job.get('previous_binding_id'):
            try:
                mode = stat.S_IMODE(paths[2].stat().st_mode)
                envelope = json.loads(paths[2].read_bytes())
                reusable = mode == 0o600 and envelope.get('version') == VERSION and envelope.get('binding_id') == bound
            except (OSError, ValueError, AttributeError):
                reusable = False
            if reusable:
                _write_job(paths[3], dict(job, phase='applied', binding_id=bound, auth_outcome='failed', reason=reason))
                return
    _disconnect(paths, profile)
    _write_job(paths[3], dict(job, phase='cancelled' if reason == 'CANCELLED' else 'failed', reason=reason))


def worker_started(root, profile, session):
    paths = _paths(root, profile)
    with _mutation(paths):
        job = _active(paths[3], session, time.time)
        _write_job(paths[3], dict(job, worker_pid=os.getpid()))


def worker_alive(pid):
    if type(pid) is not int or pid <= 0: return False
    try: os.kill(pid, 0)
    except OSError as error: return error.errno == errno.EPERM
    # PID reuse can only extend a failed job's pending display until its fixed
    # deadline. Completion still needs the exact session and current binding.
    return True


def status(root, profile, session, *, clock=time.time):
    paths = _paths(root, profile)
    before = _read_job(paths[3])
    if not isinstance(session, str) or before.get('session_id') != session:
        return {'outcome': 'refused', 'reason': 'NO_ACTIVE_JOB'}
    with _mutation(paths):
        job = _read_job(paths[3])
        if not isinstance(session, str) or job.get('session_id') != session:
            return {'outcome': 'refused', 'reason': 'NO_ACTIVE_JOB'}
        phase = job.get('phase')
        if phase == 'applied':
            _resolve(paths, profile)
            if job.get('auth_outcome') == 'failed': return {'outcome': 'failed', 'reason': job['reason']}
            return {'outcome': 'done', 'reason': 'CONNECTED'}
        if phase in {'authorizing', 'committing'}:
            reason = ('TIMEOUT' if clock() - job['at'] >= AUTH_SECONDS else
                      'AUTH_FAILED' if phase == 'committing' and 'worker_pid' not in job else
                      'AUTH_FAILED' if 'worker_pid' in job and not worker_alive(job['worker_pid']) else None)
            if reason:
                _abort(paths, profile, job, reason)
                job.update(phase='failed', reason=reason)
                phase = 'failed'
        return {'outcome': 'pending' if phase == 'authorizing' else 'failed',
                'reason': job.get('reason', 'CANCELLED' if phase == 'cancelled' else 'AUTH_REQUIRED')}
