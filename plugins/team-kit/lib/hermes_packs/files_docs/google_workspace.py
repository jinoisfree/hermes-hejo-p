"""Workspace compatibility commands; host supplies scope and approval.

Derived from the MIT-licensed Hermes Google Workspace SDK implementation.
Source fingerprint and command contracts: the Google disconnect change record.
See GOOGLE-WORKSPACE-LICENSE in this pack directory.
"""
import argparse
import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from pathlib import Path
from hermes_facility.google_connection_sdk import build_service, emit

def _extract_body_text(body: dict) -> str:
    text_parts = []
    for element in body.get('content', []):
        paragraph = element.get('paragraph', {})
        for pe in paragraph.get('elements', []):
            text_run = pe.get('textRun', {})
            if text_run.get('content'):
                text_parts.append(text_run['content'])
    return ''.join(text_parts)

def _extract_doc_text(doc: dict) -> str:
    return _extract_body_text(doc.get('body', {}))

def _flatten_doc_tabs(doc: dict) -> list[dict]:
    """Flatten Google's recursive ``tabs``/``childTabs`` tree (preorder).

    A tabbed Doc keeps each tab's content in its own body with an independent
    index space; the legacy top-level ``body`` only carries the first tab, so
    reads and writes that ignore ``tabs`` silently drop or mistarget content.
    Returns [] for the legacy single-body response shape (no ``tabs`` field).
    """
    flat: list[dict] = []

    def visit(tabs, level):
        for tab in tabs or []:
            props = tab.get('tabProperties') or {}
            doc_tab = tab.get('documentTab') or {}
            flat.append({'tabId': props.get('tabId', ''), 'title': props.get('title', ''), 'level': level, 'body': doc_tab.get('body') or {}})
            visit(tab.get('childTabs'), level + 1)
    visit(doc.get('tabs'), 0)
    return flat

def _resolve_write_tab(doc: dict, tab_arg: str | None) -> tuple[str | None, dict]:
    """Pick exactly one tab body for a write; never merge index spaces.

    Legacy docs (no ``tabs``) return (None, body) — the write carries no tabId.
    A multi-tab doc requires an explicit --tab; an unknown ID errors instead of
    quietly falling back to the first tab.
    """
    tabs = _flatten_doc_tabs(doc)
    if not tabs:
        return (None, doc.get('body', {}))
    if tab_arg:
        for tab in tabs:
            if tab['tabId'] == tab_arg:
                return (tab['tabId'], tab['body'])
        emit(json.dumps({'error': f'unknown tab ID {tab_arg!r}', 'tabs': [{'tabId': t['tabId'], 'title': t['title']} for t in tabs]}, indent=2, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
    if len(tabs) == 1:
        return (tabs[0]['tabId'], tabs[0]['body'])
    emit(json.dumps({'error': f'document has {len(tabs)} tabs; pass --tab <tabId> to pick one', 'tabs': [{'tabId': t['tabId'], 'title': t['title']} for t in tabs]}, indent=2, ensure_ascii=False), file=sys.stderr)
    sys.exit(1)

def drive_search(args):
    query = args.query if args.raw_query else f"fullText contains '{args.query}'"
    service = build_service('drive', 'v3')
    results = service.files().list(q=query, pageSize=args.max, fields='files(id, name, mimeType, modifiedTime, webViewLink)').execute()
    files = results.get('files', [])
    emit(json.dumps(files, indent=2, ensure_ascii=False))

def drive_get(args):
    """Get metadata for a single Drive file by ID."""
    fields = 'id, name, mimeType, modifiedTime, size, webViewLink, parents, owners(emailAddress)'
    service = build_service('drive', 'v3')
    result = service.files().get(fileId=args.file_id, fields=fields).execute()
    emit(json.dumps(result, indent=2, ensure_ascii=False))

def drive_upload(args):
    """Upload a local file to Drive. Falls through to Python client even when gws
    is installed, because gws doesn't do multipart uploads."""
    import mimetypes
    from googleapiclient.http import MediaFileUpload, MediaIoBaseUpload
    local_path = Path(args.path).expanduser()
    stream = getattr(args, '_upload_stream', None)
    if stream is None and not local_path.exists():
        emit(f'ERROR: file not found: {local_path}', file=sys.stderr)
        sys.exit(1)
    mime = args.mime_type or mimetypes.guess_type(str(local_path))[0] or 'application/octet-stream'
    metadata = {'name': args.name or local_path.name}
    if args.parent:
        metadata['parents'] = [args.parent]
    service = build_service('drive', 'v3')
    media = MediaIoBaseUpload(stream, mimetype=mime, resumable=True) if stream is not None else MediaFileUpload(str(local_path), mimetype=mime, resumable=True)
    result = service.files().create(body=metadata, media_body=media, fields='id, name, mimeType, webViewLink').execute()
    emit(json.dumps({'status': 'uploaded', 'id': result['id'], 'name': result.get('name', ''), 'mimeType': result.get('mimeType', ''), 'webViewLink': result.get('webViewLink', '')}, indent=2, ensure_ascii=False))

def drive_download(args):
    """Download a Drive file to a local path. Google-native files (Docs/Sheets/Slides)
    must be exported; binary files are downloaded as-is."""
    import io
    from googleapiclient.http import MediaIoBaseDownload
    service = build_service('drive', 'v3')
    meta = service.files().get(fileId=args.file_id, fields='id, name, mimeType').execute()
    mime = meta.get('mimeType', '')
    name = meta.get('name', args.file_id)
    native_export_map = {'application/vnd.google-apps.document': ('application/pdf', '.pdf'), 'application/vnd.google-apps.spreadsheet': ('text/csv', '.csv'), 'application/vnd.google-apps.presentation': ('application/pdf', '.pdf'), 'application/vnd.google-apps.drawing': ('image/png', '.png')}
    out_path = Path(args.output).expanduser() if args.output else Path.cwd() / name
    if mime in native_export_map:
        export_mime = args.export_mime or native_export_map[mime][0]
        default_ext = native_export_map[mime][1]
        if not args.output and (not out_path.suffix):
            out_path = out_path.with_suffix(default_ext)
        request = service.files().export_media(fileId=args.file_id, mimeType=export_mime)
    else:
        request = service.files().get_media(fileId=args.file_id)
    def transfer(stream):
        downloader = MediaIoBaseDownload(stream, request)
        done = False
        while not done: _, done = downloader.next_chunk()
    sink = getattr(args, '_download_sink', None)
    if sink is not None:
        # The host pins the approved directory and replaces only its approved file.
        out_path = Path(sink(dict(meta, name=out_path.name if not args.output else name, _original_name=name), transfer))
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with io.FileIO(str(out_path), 'wb') as fh: transfer(fh)
    emit(json.dumps({'status': 'downloaded', 'id': args.file_id, 'name': name, 'path': str(out_path), 'mimeType': mime}, indent=2, ensure_ascii=False))

def drive_create_folder(args):
    body = {'name': args.name, 'mimeType': 'application/vnd.google-apps.folder'}
    if args.parent:
        body['parents'] = [args.parent]
    service = build_service('drive', 'v3')
    result = service.files().create(body=body, fields='id, name, webViewLink').execute()
    emit(json.dumps({'status': 'created', 'id': result['id'], 'name': result.get('name', ''), 'webViewLink': result.get('webViewLink', '')}, indent=2, ensure_ascii=False))

def drive_share(args):
    permission = {'type': args.type, 'role': args.role}
    if args.type in {'user', 'group'}:
        if not args.email:
            emit('ERROR: --email is required for type=user or type=group', file=sys.stderr)
            sys.exit(1)
        permission['emailAddress'] = args.email
    elif args.type == 'domain':
        if not args.domain:
            emit('ERROR: --domain is required for type=domain', file=sys.stderr)
            sys.exit(1)
        permission['domain'] = args.domain
    service = build_service('drive', 'v3')
    result = service.permissions().create(fileId=args.file_id, body=permission, sendNotificationEmail=args.notify, fields='id').execute()
    emit(json.dumps({'status': 'shared', 'permissionId': result.get('id', ''), 'fileId': args.file_id, 'role': permission['role'], 'type': permission['type']}, indent=2, ensure_ascii=False))

def drive_delete(args):
    """Trash or permanently delete a Drive file. Defaults to trash (reversible)."""
    if args.permanent:
        service = build_service('drive', 'v3')
        service.files().delete(fileId=args.file_id).execute()
        emit(json.dumps({'status': 'deleted', 'fileId': args.file_id, 'permanent': True}))
        return
    body = {'trashed': True}
    service = build_service('drive', 'v3')
    service.files().update(fileId=args.file_id, body=body).execute()
    emit(json.dumps({'status': 'trashed', 'fileId': args.file_id, 'permanent': False}))

def sheets_get(args):
    service = build_service('sheets', 'v4')
    result = service.spreadsheets().values().get(spreadsheetId=args.sheet_id, range=args.range).execute()
    emit(json.dumps(result.get('values', []), indent=2, ensure_ascii=False))

def sheets_update(args):
    values = json.loads(args.values)
    body = {'values': values}
    service = build_service('sheets', 'v4')
    result = service.spreadsheets().values().update(spreadsheetId=args.sheet_id, range=args.range, valueInputOption='USER_ENTERED', body=body).execute()
    emit(json.dumps({'updatedCells': result.get('updatedCells', 0), 'updatedRange': result.get('updatedRange', '')}, indent=2))

def sheets_append(args):
    values = json.loads(args.values)
    body = {'values': values}
    service = build_service('sheets', 'v4')
    result = service.spreadsheets().values().append(spreadsheetId=args.sheet_id, range=args.range, valueInputOption='USER_ENTERED', insertDataOption='INSERT_ROWS', body=body).execute()
    emit(json.dumps({'updatedCells': result.get('updates', {}).get('updatedCells', 0)}, indent=2))

def sheets_create(args):
    """Create a new spreadsheet. Returns the new spreadsheet ID and URL."""
    body = {'properties': {'title': args.title}}
    if args.sheet_name:
        body['sheets'] = [{'properties': {'title': args.sheet_name}}]
    service = build_service('sheets', 'v4')
    result = service.spreadsheets().create(body=body, fields='spreadsheetId,properties,spreadsheetUrl').execute()
    emit(json.dumps({'status': 'created', 'spreadsheetId': result.get('spreadsheetId', ''), 'title': result.get('properties', {}).get('title', ''), 'spreadsheetUrl': result.get('spreadsheetUrl', '')}, indent=2, ensure_ascii=False))

def docs_get(args):
    tab_arg = getattr(args, 'tab', None)
    params = {'documentId': args.doc_id, 'includeTabsContent': True}
    service = build_service('docs', 'v1')
    doc = service.documents().get(documentId=args.doc_id, includeTabsContent=True).execute()
    result = {'title': doc.get('title', ''), 'documentId': doc.get('documentId', '')}
    tabs = _flatten_doc_tabs(doc)
    if not tabs:
        result['body'] = _extract_doc_text(doc)
    elif tab_arg:
        _, body = _resolve_write_tab(doc, tab_arg)
        result['tab'] = tab_arg
        result['body'] = _extract_body_text(body)
    else:
        result['tabs'] = [{'tabId': t['tabId'], 'title': t['title'], 'level': t['level'], 'body': _extract_body_text(t['body'])} for t in tabs]
        if len(tabs) == 1:
            result['body'] = result['tabs'][0]['body']
    emit(json.dumps(result, indent=2, ensure_ascii=False))

def docs_create(args):
    """Create a new Doc. Optionally seed it with initial body text."""
    body = {'title': args.title}
    service = build_service('docs', 'v1')
    doc = service.documents().create(body=body).execute()
    doc_id = doc.get('documentId', '')
    if args.body and doc_id:
        _docs_insert_text(doc_id, args.body, index=1)
    emit(json.dumps({'status': 'created', 'documentId': doc_id, 'title': doc.get('title', ''), 'url': f'https://docs.google.com/document/d/{doc_id}/edit' if doc_id else ''}, indent=2, ensure_ascii=False))

def docs_append(args):
    """Append text to the end of an existing Doc (one tab of it, if tabbed)."""
    service = build_service('docs', 'v1')
    doc = service.documents().get(documentId=args.doc_id, includeTabsContent=True).execute()
    tab_id, body = _resolve_write_tab(doc, getattr(args, 'tab', None))
    content = body.get('content', [])
    end_index = 1
    for element in content:
        ei = element.get('endIndex')
        if isinstance(ei, int) and ei > end_index:
            end_index = ei
    insert_index = max(end_index - 1, 1)
    text = args.text if args.text.endswith('\n') else args.text + '\n'
    _docs_insert_text(args.doc_id, text, index=insert_index, tab_id=tab_id)
    result = {'status': 'appended', 'documentId': args.doc_id, 'inserted_at': insert_index, 'characters': len(text)}
    if tab_id:
        result['tab'] = tab_id
    emit(json.dumps(result, indent=2, ensure_ascii=False))

def _docs_insert_text(doc_id: str, text: str, index: int, tab_id: str | None=None) -> None:
    """Send a batchUpdate with a single insertText request."""
    location: dict = {'index': index}
    if tab_id:
        location['tabId'] = tab_id
    requests = [{'insertText': {'location': location, 'text': text}}]
    service = build_service('docs', 'v1')
    service.documents().batchUpdate(documentId=doc_id, body={'requests': requests}).execute()
