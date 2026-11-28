"""Original Workspace argument contract; employee scope is supplied by the host."""
import argparse
import os
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hermes_packs.mail.google_workspace import gmail_search, gmail_get, gmail_send, gmail_reply, gmail_labels, gmail_modify
from hermes_packs.calendar.google_workspace import calendar_list, calendar_create, calendar_delete
from hermes_packs.files_docs.google_workspace import drive_search, drive_get, drive_upload, drive_download, drive_create_folder, drive_share, drive_delete, sheets_get, sheets_update, sheets_append, sheets_create, docs_get, docs_create, docs_append
from hermes_packs.mac_apps.google_workspace import contacts_list

def build_parser():
    parser = argparse.ArgumentParser(description='Google Workspace API for Hermes Agent')
    sub = parser.add_subparsers(dest='service', required=True)
    gmail = sub.add_parser('gmail')
    gmail_sub = gmail.add_subparsers(dest='action', required=True)
    p = gmail_sub.add_parser('search')
    p.add_argument('query', help="Gmail search query (e.g. 'is:unread')")
    p.add_argument('--max', type=int, default=10)
    p.set_defaults(func=gmail_search)
    p = gmail_sub.add_parser('get')
    p.add_argument('message_id')
    p.set_defaults(func=gmail_get)
    p = gmail_sub.add_parser('send')
    p.add_argument('--to', required=True)
    p.add_argument('--subject', required=True)
    p.add_argument('--body', required=True)
    p.add_argument('--cc', default='')
    p.add_argument('--from', dest='from_header', default='', help='Custom From header')
    p.add_argument('--html', action='store_true', help='Send body as HTML')
    p.add_argument('--thread-id', default='', help='Thread ID for threading')
    p.set_defaults(func=gmail_send)
    p = gmail_sub.add_parser('reply')
    p.add_argument('message_id', help='Message ID to reply to')
    p.add_argument('--body', required=True)
    p.add_argument('--from', dest='from_header', default='', help='Custom From header')
    p.set_defaults(func=gmail_reply)
    p = gmail_sub.add_parser('labels')
    p.set_defaults(func=gmail_labels)
    p = gmail_sub.add_parser('modify')
    p.add_argument('message_id')
    p.add_argument('--add-labels', default='', help='Comma-separated label IDs to add')
    p.add_argument('--remove-labels', default='', help='Comma-separated label IDs to remove')
    p.set_defaults(func=gmail_modify)
    cal = sub.add_parser('calendar')
    cal_sub = cal.add_subparsers(dest='action', required=True)
    p = cal_sub.add_parser('list')
    p.add_argument('--start', default='', help='Start time (ISO 8601)')
    p.add_argument('--end', default='', help='End time (ISO 8601)')
    p.add_argument('--max', type=int, default=25)
    p.add_argument('--calendar', default='primary')
    p.set_defaults(func=calendar_list)
    p = cal_sub.add_parser('create')
    p.add_argument('--summary', required=True)
    p.add_argument('--start', required=True, help='Start (ISO 8601 with timezone)')
    p.add_argument('--end', required=True, help='End (ISO 8601 with timezone)')
    p.add_argument('--location', default='')
    p.add_argument('--description', default='')
    p.add_argument('--attendees', default='', help='Comma-separated email addresses')
    p.add_argument('--calendar', default='primary')
    p.set_defaults(func=calendar_create)
    p = cal_sub.add_parser('delete')
    p.add_argument('event_id')
    p.add_argument('--calendar', default='primary')
    p.set_defaults(func=calendar_delete)
    drv = sub.add_parser('drive')
    drv_sub = drv.add_subparsers(dest='action', required=True)
    p = drv_sub.add_parser('search')
    p.add_argument('query')
    p.add_argument('--max', type=int, default=10)
    p.add_argument('--raw-query', action='store_true', help='Use query as raw Drive API query')
    p.set_defaults(func=drive_search)
    p = drv_sub.add_parser('get')
    p.add_argument('file_id')
    p.set_defaults(func=drive_get)
    p = drv_sub.add_parser('upload')
    p.add_argument('path', help='Local file path to upload')
    p.add_argument('--name', default='', help='Override file name in Drive (defaults to local filename)')
    p.add_argument('--parent', default='', help='Parent folder ID')
    p.add_argument('--mime-type', default='', help='Override MIME type (auto-detected if omitted)')
    p.set_defaults(func=drive_upload)
    p = drv_sub.add_parser('download')
    p.add_argument('file_id')
    p.add_argument('--output', default='', help='Local output path (defaults to ./<name> in cwd)')
    p.add_argument('--export-mime', default='', help='Export MIME for Google-native files (overrides defaults: pdf for Docs/Slides, csv for Sheets, png for Drawings)')
    p.set_defaults(func=drive_download)
    p = drv_sub.add_parser('create-folder')
    p.add_argument('name')
    p.add_argument('--parent', default='', help='Parent folder ID (defaults to root)')
    p.set_defaults(func=drive_create_folder)
    p = drv_sub.add_parser('share')
    p.add_argument('file_id')
    p.add_argument('--role', default='reader', choices=['reader', 'commenter', 'writer', 'fileOrganizer', 'organizer', 'owner'])
    p.add_argument('--type', default='user', choices=['user', 'group', 'domain', 'anyone'])
    p.add_argument('--email', default='', help='Email address (required for type=user or type=group)')
    p.add_argument('--domain', default='', help='Domain (required for type=domain)')
    p.add_argument('--notify', action='store_true', help='Send notification email')
    p.set_defaults(func=drive_share)
    p = drv_sub.add_parser('delete')
    p.add_argument('file_id')
    p.add_argument('--permanent', action='store_true', help='Permanently delete (default is trash, which is reversible)')
    p.set_defaults(func=drive_delete)
    con = sub.add_parser('contacts')
    con_sub = con.add_subparsers(dest='action', required=True)
    p = con_sub.add_parser('list')
    p.add_argument('--max', type=int, default=50)
    p.set_defaults(func=contacts_list)
    sh = sub.add_parser('sheets')
    sh_sub = sh.add_subparsers(dest='action', required=True)
    p = sh_sub.add_parser('get')
    p.add_argument('sheet_id')
    p.add_argument('range')
    p.set_defaults(func=sheets_get)
    p = sh_sub.add_parser('update')
    p.add_argument('sheet_id')
    p.add_argument('range')
    p.add_argument('--values', required=True, help='JSON array of arrays')
    p.set_defaults(func=sheets_update)
    p = sh_sub.add_parser('append')
    p.add_argument('sheet_id')
    p.add_argument('range')
    p.add_argument('--values', required=True, help='JSON array of arrays')
    p.set_defaults(func=sheets_append)
    p = sh_sub.add_parser('create')
    p.add_argument('--title', required=True, help='Spreadsheet title')
    p.add_argument('--sheet-name', default='', help="Name of the first tab (defaults to 'Sheet1')")
    p.set_defaults(func=sheets_create)
    docs = sub.add_parser('docs')
    docs_sub = docs.add_subparsers(dest='action', required=True)
    p = docs_sub.add_parser('get')
    p.add_argument('doc_id')
    p.add_argument('--tab', default=None, help='Tab ID to read (tabbed Docs)')
    p.set_defaults(func=docs_get)
    p = docs_sub.add_parser('create')
    p.add_argument('--title', required=True, help='Document title')
    p.add_argument('--body', default='', help='Initial body text (optional)')
    p.set_defaults(func=docs_create)
    p = docs_sub.add_parser('append')
    p.add_argument('doc_id')
    p.add_argument('--text', required=True, help='Text to append to the end of the document')
    p.add_argument('--tab', default=None, help='Tab ID to append to (required for multi-tab Docs)')
    p.set_defaults(func=docs_append)
    return parser


def run(root, profile, binding_id, argv, *, factory=None):
    from hermes_facility.google_connection_sdk import scope
    args = build_parser().parse_args(argv)
    with scope(root, profile, binding_id=binding_id, factory=factory):
        args.func(args)


def main(argv=None):
    from hermes_facility import team_registry as team
    from hermes_facility.google_connection_sdk import scope
    parser = build_parser()
    parser.add_argument('--profile', required=True)
    parser.add_argument('--binding', required=True)
    args = parser.parse_args(argv)
    root = team.root_home()
    if team.profile_of_home(os.environ.get('HERMES_HOME')) != args.profile:
        print('WRONG_OWNER', file=sys.stderr)
        return 1
    try:
        with scope(root, args.profile, binding_id=args.binding): args.func(args)
        return 0
    except Exception:
        # Discovery/HTTP errors may contain access tokens or request bodies.
        print('GOOGLE_REQUEST_FAILED', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())


# Official native compatibility tools. Command schemas come from the original
# parser; caller input never selects an employee, credential or executable.
TOOLS = {'google_mail_workspace': 'mail', 'google_calendar_workspace': 'calendar',
         'google_files_workspace': 'files-docs', 'google_contacts_workspace': 'mac-apps'}
SERVICES = {'gmail': 'google_mail_workspace', 'calendar': 'google_calendar_workspace',
            'drive': 'google_files_workspace', 'sheets': 'google_files_workspace',
            'docs': 'google_files_workspace', 'contacts': 'google_contacts_workspace'}
READ_COMMANDS = {'gmail search', 'gmail get', 'gmail labels', 'calendar list',
                 'drive search', 'drive get', 'sheets get', 'docs get', 'contacts list'}


def commands():
    root = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    result = {}
    for service, parser in root.choices.items():
        actions = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        for action, command in actions.choices.items():
            fields = {}
            for field in command._actions:
                if isinstance(field, argparse._HelpAction): continue
                name = next((v[2:] for v in field.option_strings if v.startswith('--')), field.dest)
                fields[name] = field
            result[service + ' ' + action] = (command, fields)
    return result


def argument_schema(fields):
    props, required = {}, []
    for name, field in fields.items():
        kind = 'boolean' if isinstance(field, argparse._StoreTrueAction) else 'integer' if field.type is int else 'string'
        row = {'type': kind}
        if field.choices is not None: row['enum'] = list(field.choices)
        if field.default is not None and field.default is not argparse.SUPPRESS: row['default'] = field.default
        props[name] = row
        if field.required or not field.option_strings: required.append(name)
    return {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': False}


def schema(name):
    choices = {key: value for key, value in commands().items() if SERVICES[key.split()[0]] == name}
    return {'name': name, 'description': 'Employee Google Workspace commands using current owner, account and native approvals.',
            'parameters': {'type': 'object', 'properties': {'command': {'type': 'string', 'enum': list(choices)},
                'arguments': {'type': 'object'}}, 'required': ['command', 'arguments'], 'additionalProperties': False,
                'oneOf': [{'properties': {'command': {'const': key}, 'arguments': argument_schema(value[1])}}
                          for key, value in choices.items()]}}


def normalize(name, request):
    if name not in TOOLS or not isinstance(request, dict) or set(request) - {'command', 'arguments', 'request_plan'}:
        raise ValueError('GOOGLE_INVALID_ARGUMENTS')
    command, values = request.get('command'), request.get('arguments')
    if not isinstance(command, str) or command not in commands() or SERVICES[command.split()[0]] != name:
        raise ValueError('GOOGLE_INVALID_COMMAND')
    if not isinstance(values, dict): raise ValueError('GOOGLE_INVALID_ARGUMENTS')
    parser, fields = commands()[command]
    if set(values) - fields.keys(): raise ValueError('GOOGLE_INVALID_ARGUMENTS')
    normalized, attributes = {}, {}
    for key, field in fields.items():
        if key not in values and (field.required or not field.option_strings): raise ValueError('GOOGLE_INVALID_ARGUMENTS')
        value = values.get(key, field.default)
        expected = bool if isinstance(field, argparse._StoreTrueAction) else int if field.type is int else str
        if (key in values or value is not None) and type(value) is not expected: raise ValueError('GOOGLE_INVALID_ARGUMENTS')
        if field.choices is not None and value not in field.choices: raise ValueError('GOOGLE_INVALID_ARGUMENTS')
        normalized[key], attributes[field.dest] = value, value
    return {'command': command, 'arguments': normalized}, argparse.Namespace(**attributes, func=parser.get_default('func'))


def authority(command, values):
    service, action = command.split()
    if service == 'gmail':
        if action == 'modify':
            add = {v for v in values.get('add-labels', '').split(',') if v}
            remove = {v for v in values.get('remove-labels', '').split(',') if v}
            if add & remove: raise ValueError('GOOGLE_INVALID_ARGUMENTS')
            payload = {'action': 'modify', 'ids': [values['message_id']]}
            for label, field, inverse in (('UNREAD', 'read', True), ('STARRED', 'starred', False), ('INBOX', 'archive', True), ('SPAM', 'spam', False)):
                if label in add: payload[field] = not inverse; add.remove(label)
                elif label in remove: payload[field] = inverse; remove.remove(label)
            payload.update(add_label_ids=sorted(add), remove_label_ids=sorted(remove))
            return 'gmail_direct', payload
        return 'gmail_direct', dict(values, action={'search': 'lookup', 'get': 'read', 'reply': 'send', 'labels': 'lookup'}.get(action, action))
    if service == 'calendar':
        return ('calendar_direct_lookup' if action == 'list' else 'calendar_direct_mutation'), dict(values,
            action=action, title=values.get('summary'), notes=values.get('description'), event_id='google:' + str(values.get('event_id', '')), _skip_common_work=True)
    if service == 'contacts': return 'contacts_direct_lookup', {'action': 'lookup'}
    mapped = {'upload': 'file_link', 'share': 'file_link', 'create-folder': 'folder_create', 'delete': 'file_trash',
              'update': 'doc_edit', 'append': 'doc_edit', 'create': 'doc_edit'}.get(action, 'doc_read')
    return mapped, {'action': action}


def access_problem(td, name, request, *, registration=None):
    from hermes_facility import team_registry as team, google_connection as google, pack_selection, app_registry
    from hermes_governance import selected_skills
    try: normalized, _ = normalize(name, request)
    except ValueError as error: return str(error)
    try:
        profile = td.personal_roles.profile(td)
        context = registration or td._PLUGIN_CONTEXT
        if str(getattr(context, 'profile_name', '') or profile) != profile: return 'WRONG_OWNER'
        declared = getattr(getattr(context, 'manifest', None), 'provides_tools', None)
        if declared is not None and name not in declared: return 'GOOGLE_CAPABILITY_UNAVAILABLE'
        configured = context.get_config('packs', None) if context else None
        if configured not in (None, {}):
            if not isinstance(configured, dict) or not isinstance(configured.get('enabled'), list): return 'GOOGLE_PACK_NOT_SELECTED'
            if TOOLS[name] not in pack_selection.selected(configured['enabled']): return 'GOOGLE_PACK_NOT_SELECTED'
        if not selected_skills.enabled(td) or not selected_skills.owner_chat(td): return 'GOOGLE_OWNER_CHAT_REQUIRED'
        if not team.has_access(profile, 'personal'): return 'WRONG_OWNER'
        root = td._gmail_root()
        if google.lookup(root, profile) is None: return 'GOOGLE_EMPLOYEE_CONNECTION_REQUIRED'
        binding = google.resolve(root, profile)['account']
        command, values = normalized['command'], normalized['arguments']
        if command.startswith('calendar ') and values.get('calendar', 'primary') not in ('primary', binding['email']): return 'WRONG_OWNER'
        native, payload = authority(command, values)
        home = team.home_of(profile, root)
        if app_registry.tool_granted(home, native) is False: return 'APP_NOT_CONNECTED'
        if problem := td.personal_roles.problem(td, native, payload): return problem
        if native in ('gmail_direct', 'calendar_direct_lookup', 'calendar_direct_mutation'):
            if problem := td.personal_scopes.role_problem(td, native, payload): return problem
        if command in {'drive upload', 'drive download'}:
            file_preparation(td, normalized)
        return None
    except (ValueError, OSError) as error:
        code = str(error)
        if code.startswith('GOOGLE_FILE') or code.startswith('GOOGLE_OUTPUT'): return code
        return 'GOOGLE_NOT_CONNECTED' if code == 'NOT_CONNECTED' else 'GOOGLE_CONNECTION_INVALID'


def available(td, name, context):
    from hermes_facility import team_registry as team, google_connection as google
    from hermes_governance import selected_skills
    try:
        profile = str(getattr(context, 'profile_name', '') or td.personal_roles.profile(td))
        return selected_skills.enabled(td) and team.has_access(profile, 'personal') and google.lookup(td._gmail_root(), profile) is not None and bool(google.resolve(td._gmail_root(), profile))
    except (ValueError, OSError): return False


def approval(td, name, request, context):
    from hermes_facility import google_connection as google
    from hermes_governance import request_approvals, app_tools
    import hashlib
    import json
    if problem := access_problem(td, name, request): return {'action': 'block', 'message': problem}
    normalized, _ = normalize(name, request)
    if normalized['command'] in READ_COMMANDS: return None
    found, prepared = request_approvals.plan_prepared(td, name, request, context)
    if not found: prepared = prepare_metadata(td, name, request, context)
    elif normalized['command'] in {'drive upload', 'drive download'} and file_preparation(td, normalized) != prepared:
        return {'action': 'block', 'message': 'GOOGLE_FILE_CHANGED'}
    if prepared is not None: request_approvals.remember_prepared(td, name, request, context, prepared)
    if request_approvals.allowed(td, name, request, context): return None
    binding = google.job_binding(td._gmail_root(), td.personal_roles.profile(td))
    digest = hashlib.sha256(json.dumps([normalized, binding, app_tools.conversation()], sort_keys=True).encode()).hexdigest()
    decision = {'action': 'approve', 'rule_key': 'google-workspace:' + digest,
                'message': '승인하면 이 Google 작업을 한 번 실행합니다.\n' + json.dumps(normalized, ensure_ascii=False)}
    return request_approvals.gate(td, name, request, decision, context)


def handle(td, name, request, *, registration=None):
    from hermes_governance import app_tools
    from hermes_facility.google_connection_sdk import scope, output
    from hermes_facility import google_connection as google
    import json
    try:
        if problem := access_problem(td, name, request, registration=registration):
            code = problem if all(ch.isupper() or ch.isdigit() or ch == '_' for ch in problem) else 'GOOGLE_PERMISSION_DENIED'
            return json.dumps({'ok': False, 'error': code})
        if not app_tools.authorized(name, request): raise ValueError('GOOGLE_NATIVE_DISPATCH_REQUIRED')
        normalized, args = normalize(name, request)
        if normalized['command'] in {'drive upload', 'drive download'}:
            return file_execute(td, name, request, normalized, args)
        if normalized['command'] in {'gmail modify', 'calendar create', 'calendar delete'}:
            return native_write(td, name, request, normalized)
        profile = td.personal_roles.profile(td)
        binding = google.job_binding(td._gmail_root(), profile)
        with scope(td._gmail_root(), profile, binding_id=binding), output() as rows: args.func(args)
        if len(rows) != 1: raise ValueError('GOOGLE_INVALID_RESPONSE')
        value = json.loads(rows[0])
        if not isinstance(value, (dict, list)): raise ValueError('GOOGLE_INVALID_RESPONSE')
        return json.dumps(value, ensure_ascii=False)
    except ValueError as error:
        code = str(error)
        if not code or not all(ch.isupper() or ch.isdigit() or ch == '_' for ch in code): code = 'GOOGLE_PERMISSION_OR_REQUEST_FAILED'
        return json.dumps({'ok': False, 'error': code})
    except Exception:
        return json.dumps({'ok': False, 'error': 'GOOGLE_PROVIDER_FAILED'})


def register(td, context, register_tool):
    for name in TOOLS:
        check = lambda name=name: available(td, name, context)
        try:
            from tools.registry import no_cache_check_fn
            check = no_cache_check_fn(check)
        except ImportError: pass
        register_tool(name=name, toolset='team-delegation', schema=schema(name), check_fn=check,
                      handler=lambda args, name=name, **kw: handle(td, name, args, registration=context))


def file_path(td, value, *, write=False):
    from hermes_facility import team_registry as team
    root = Path(td._gmail_root()).resolve()
    home = team.home_of(td.personal_roles.profile(td), root).resolve()
    base = home / 'workspace'
    path = Path(value) if value else base
    if '..' in path.parts: raise ValueError('GOOGLE_FILE_OUT_OF_SCOPE')
    if not path.is_absolute(): path = base / path
    for part in (path, *path.parents):
        if part.is_symlink(): raise ValueError('GOOGLE_FILE_OUT_OF_SCOPE')
    path = path.absolute()
    protected = (root / 'owner', root / 'plugin-store', root / 'hermes-agent', home / 'hejo', home / 'state')
    if any(path == folder or folder in path.parents for folder in protected): raise ValueError('GOOGLE_FILE_OUT_OF_SCOPE')
    if any(p.casefold() in {'.env', 'auth.json', 'google_token.json', 'google-token.json', 'google_client_secret.json'}
           or p.startswith('.google-token.json-') for p in path.parts): raise ValueError('GOOGLE_FILE_OUT_OF_SCOPE')
    if td._lead_file_problem('write_file' if write else 'read_file', {'path': str(path)}):
        raise ValueError('GOOGLE_FILE_OUT_OF_SCOPE')
    return path


def file_identity(path, *, content=False):
    import hashlib
    import stat
    try: info = path.stat(follow_symlinks=False)
    except FileNotFoundError: return None
    if not stat.S_ISREG(info.st_mode) and not stat.S_ISDIR(info.st_mode): raise ValueError('GOOGLE_FILE_OUT_OF_SCOPE')
    value = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
    if content and stat.S_ISREG(info.st_mode):
        with os.fdopen(open_path(path, os.O_RDONLY), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino, opened.st_mtime_ns, opened.st_size) != value:
                raise ValueError('GOOGLE_FILE_CHANGED')
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        value += (digest,)
    return value


def file_preparation(td, normalized):
    values = normalized['arguments']
    upload = normalized['command'] == 'drive upload'
    value = values['path'] if upload else values.get('output')
    if upload:
        path = file_path(td, value)
        if not path.is_file(): raise ValueError('GOOGLE_FILE_NOT_FOUND')
        return {'path': str(path), 'identity': file_identity(path, content=True)}
    path = file_path(td, value or 'download', write=True)
    parent = path.parent
    if not parent.is_dir(): raise ValueError('GOOGLE_OUTPUT_FOLDER_REQUIRED')
    if value and path.is_dir(): raise ValueError('GOOGLE_OUTPUT_FILE_REQUIRED')
    return {'path': str(path) if value else None, 'parent': str(parent),
            'directory': file_identity(parent)[:2], 'identity': file_identity(path, content=True) if value else None}


def file_execute(td, name, request, normalized, args):
    from hermes_governance.request_approvals import prepared_google
    from hermes_facility import google_connection as google
    from hermes_facility.google_connection_sdk import scope, output
    from contextlib import ExitStack
    import io
    import json
    prepared = prepared_google()
    if prepared is None or file_preparation(td, normalized) != prepared: raise ValueError('GOOGLE_FILE_CHANGED')
    root, profile = td._gmail_root(), td.personal_roles.profile(td)
    binding = google.job_binding(root, profile)
    with ExitStack() as stack:
        if normalized['command'] == 'drive upload':
            import stat
            fd = open_path(Path(prepared['path']), os.O_RDONLY)
            stream = stack.enter_context(os.fdopen(fd, 'rb'))
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size) != prepared['identity'][:4]:
                raise ValueError('GOOGLE_FILE_CHANGED')
            import hashlib
            if hashlib.file_digest(stream, 'sha256').hexdigest() != prepared['identity'][4]: raise ValueError('GOOGLE_FILE_CHANGED')
            stream.seek(0)
            args.path = prepared['path']
            args._upload_stream = stream
        else:
            args._download_sink = lambda metadata, download: download_output(td, prepared, metadata, download)
        with scope(root, profile, binding_id=binding), output() as rows: args.func(args)
        if len(rows) != 1: raise ValueError('GOOGLE_INVALID_RESPONSE')
        return json.dumps(json.loads(rows[0]), ensure_ascii=False)


def download_output(td, prepared, metadata, download):
    import io
    import stat
    import uuid
    parent = Path(prepared['parent'])
    filename = Path(prepared['path']).name if prepared['path'] else metadata.get('name', '')
    for value in (filename, metadata.get('_original_name', filename)):
        if not isinstance(value, str) or not value or value in ('.', '..') or Path(value).name != value or '/' in value or '\\' in value or '\x00' in value:
            raise ValueError('GOOGLE_REMOTE_FILENAME_UNSAFE')
    target = file_path(td, str(parent / filename), write=True)
    expected = prepared['identity']
    if file_identity(target, content=True) != expected: raise ValueError('GOOGLE_FILE_CHANGED')
    if file_identity(parent)[:2] != prepared['directory']: raise ValueError('GOOGLE_FILE_CHANGED')
    directory = open_path(parent, os.O_RDONLY | os.O_DIRECTORY)
    temporary = '.google-download-' + uuid.uuid4().hex
    created = False
    try:
        if (os.fstat(directory).st_dev, os.fstat(directory).st_ino) != prepared['directory']: raise ValueError('GOOGLE_FILE_CHANGED')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        created = True
        with os.fdopen(fd, 'wb') as stream:
            download(stream)
            stream.flush(); os.fsync(stream.fileno())
        if file_path(td, str(target), write=True) != target or file_identity(parent)[:2] != prepared['directory'] or file_identity(target, content=True) != expected:
            raise ValueError('GOOGLE_FILE_CHANGED')
        os.replace(temporary, filename, src_dir_fd=directory, dst_dir_fd=directory)
        created = False
        os.fsync(directory)
        return str(target)
    finally:
        if created: os.unlink(temporary, dir_fd=directory)
        os.close(directory)



def native_write(td, name, request, normalized):
    from hermes_governance import app_tools, calendar_undo, request_approvals
    from hermes_facility import team_registry as team
    from hermes_facility.google_connection_sdk import BoundAPI
    from hermes_facility import google_connection as google
    from hermes_packs.mail import full_mail_tools
    import json
    native, payload = authority(normalized['command'], normalized['arguments'])
    payload['account'] = google.resolve(td._gmail_root(), td.personal_roles.profile(td))['account']['email']
    if normalized['command'] == 'gmail modify':
        with full_mail_tools.execution(td, payload):
            result = json.loads(td._gmail_direct(payload))
        if result.get('ok') is not True: return json.dumps(result)
        profile = td.personal_roles.profile(td)
        root = td._gmail_root()
        api = BoundAPI(root, profile, google.job_binding(root, profile), 'gmail', 'v1')
        identifier = normalized['arguments']['message_id']
        after = api.users().messages().get(userId='me', id=identifier, format='minimal').execute()
        if after.get('id') != identifier: raise ValueError('GOOGLE_INVALID_RESPONSE')
        return json.dumps({'id': identifier, 'labels': after.get('labelIds', [])})
    if normalized['command'] == 'calendar delete':
        prepared = request_approvals.prepared_google()
        if not prepared or 'calendar' not in prepared: raise ValueError('GOOGLE_APPROVAL_REQUIRED')
        payload = prepared['calendar']
    home = team.home_of(td.personal_roles.profile(td), td._gmail_root())
    from hermes_governance import google_calendar_undo
    from hermes_packs.calendar import google_calendar_accounts as calendar
    with app_tools.native(native, payload):
        if normalized['command'] == 'calendar create':
            result = json.loads(google_calendar_undo.execute(home, td, payload, lambda args: calendar.mutation(td, args, {}), {}))
        else:
            result = json.loads(calendar.mutation(td, payload, {}))
    if result.get('ok') is not True: return json.dumps(result)
    if normalized['command'] == 'calendar delete':
        return json.dumps({'status': 'deleted', 'eventId': normalized['arguments']['event_id']})
    after = result.get('result', {}).get('after') or {}
    return json.dumps({'status': 'created', 'id': after['google_event_id'], 'summary': after['title'], 'htmlLink': after['url']})



def open_path(path, flags):
    """Walk with directory descriptors; no component may become a symlink."""
    parts = Path(path).parts
    if not Path(path).is_absolute() or '..' in parts: raise ValueError('GOOGLE_FILE_OUT_OF_SCOPE')
    current = os.open(parts[0], os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in parts[1:-1]:
            next_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            os.close(current); current = next_fd
        return os.open(parts[-1], flags | os.O_NOFOLLOW, dir_fd=current)
    finally: os.close(current)



def prepare_metadata(td, name, request, context):
    from hermes_facility import google_connection as google
    normalized, _ = normalize(name, request)
    if problem := access_problem(td, name, request): raise ValueError(problem)
    prepared = file_preparation(td, normalized) if normalized['command'] in {'drive upload', 'drive download'} else None
    native, payload = authority(normalized['command'], normalized['arguments'])
    if native in ('gmail_direct', 'calendar_direct_mutation'):
        payload['account'] = google.resolve(td._gmail_root(), td.personal_roles.profile(td))['account']['email']
    if normalized['command'] == 'calendar delete':
        from hermes_packs.calendar import google_calendar_accounts as calendar
        api, account, _ = calendar.service(td, {}, write=True)
        before = api.events().get(calendarId=account, eventId=normalized['arguments']['event_id']).execute()
        payload = dict(payload, expected_title=before.get('summary', ''),
                       expected_start=before.get('start', {}).get('dateTime') or before.get('start', {}).get('date'),
                       _workspace_before=before)
        prepared = {'calendar': payload}
    if normalized['command'] not in READ_COMMANDS and native in ('gmail_direct', 'calendar_direct_mutation'):
        decision = td._personal_mutation_approval(native, payload, **dict(context, **({'_workspace_google': True} if native == 'calendar_direct_mutation' else {})))
        if decision and decision.get('action') == 'block': raise ValueError(decision['message'])
    return prepared
