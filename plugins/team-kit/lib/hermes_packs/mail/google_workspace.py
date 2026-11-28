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

def _headers_dict(msg: dict) -> dict[str, str]:
    return {h['name'].lower(): h['value'] for h in msg.get('payload', {}).get('headers', []) if h.get('name')}

def _extract_message_body(msg: dict) -> str:
    body = ''
    payload = msg.get('payload', {})
    if payload.get('body', {}).get('data'):
        body = base64.urlsafe_b64decode(payload['body']['data']).decode('utf-8', errors='replace')
    elif payload.get('parts'):
        for part in payload['parts']:
            if part.get('mimeType') == 'text/plain' and part.get('body', {}).get('data'):
                body = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='replace')
                break
        if not body:
            for part in payload['parts']:
                if part.get('mimeType') == 'text/html' and part.get('body', {}).get('data'):
                    body = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='replace')
                    break
    return body

def gmail_search(args: argparse.Namespace) -> None:
    service = build_service('gmail', 'v1')
    results = service.users().messages().list(userId='me', q=args.query, maxResults=args.max).execute()
    messages = results.get('messages', [])
    output = []
    for msg_meta in messages:
        msg = service.users().messages().get(userId='me', id=msg_meta['id'], format='metadata', metadataHeaders=['From', 'To', 'Subject', 'Date']).execute()
        headers = _headers_dict(msg)
        output.append({'id': msg['id'], 'threadId': msg['threadId'], 'from': headers.get('from', ''), 'to': headers.get('to', ''), 'subject': headers.get('subject', ''), 'date': headers.get('date', ''), 'snippet': msg.get('snippet', ''), 'labels': msg.get('labelIds', [])})
    emit(json.dumps(output, indent=2, ensure_ascii=False))

def gmail_get(args):
    service = build_service('gmail', 'v1')
    msg = service.users().messages().get(userId='me', id=args.message_id, format='full').execute()
    headers = _headers_dict(msg)
    result = {'id': msg['id'], 'threadId': msg['threadId'], 'from': headers.get('from', ''), 'to': headers.get('to', ''), 'subject': headers.get('subject', ''), 'date': headers.get('date', ''), 'labels': msg.get('labelIds', []), 'body': _extract_message_body(msg)}
    emit(json.dumps(result, indent=2, ensure_ascii=False))

def gmail_send(args):
    service = build_service('gmail', 'v1')
    message = MIMEText(args.body, 'html' if args.html else 'plain')
    message['To'] = args.to
    message['Subject'] = args.subject
    if args.cc:
        message['Cc'] = args.cc
    if args.from_header:
        message['From'] = args.from_header
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    body = {'raw': raw}
    if args.thread_id:
        body['threadId'] = args.thread_id
    result = service.users().messages().send(userId='me', body=body).execute()
    emit(json.dumps({'status': 'sent', 'id': result['id'], 'threadId': result.get('threadId', '')}, indent=2))

def gmail_reply(args):
    service = build_service('gmail', 'v1')
    original = service.users().messages().get(userId='me', id=args.message_id, format='metadata', metadataHeaders=['From', 'Subject', 'Message-ID']).execute()
    headers = _headers_dict(original)
    subject = headers.get('subject', '')
    if not subject.startswith('Re:'):
        subject = f'Re: {subject}'
    message = MIMEText(args.body)
    message['To'] = headers.get('from', '')
    message['Subject'] = subject
    if args.from_header:
        message['From'] = args.from_header
    if headers.get('message-id'):
        message['In-Reply-To'] = headers['message-id']
        message['References'] = headers['message-id']
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    body = {'raw': raw, 'threadId': original['threadId']}
    result = service.users().messages().send(userId='me', body=body).execute()
    emit(json.dumps({'status': 'sent', 'id': result['id'], 'threadId': result.get('threadId', '')}, indent=2))

def gmail_labels(args):
    service = build_service('gmail', 'v1')
    results = service.users().labels().list(userId='me').execute()
    labels = [{'id': l['id'], 'name': l['name'], 'type': l.get('type', '')} for l in results.get('labels', [])]
    emit(json.dumps(labels, indent=2))

def gmail_modify(args):
    body = {}
    if args.add_labels:
        body['addLabelIds'] = args.add_labels.split(',')
    if args.remove_labels:
        body['removeLabelIds'] = args.remove_labels.split(',')
    service = build_service('gmail', 'v1')
    result = service.users().messages().modify(userId='me', id=args.message_id, body=body).execute()
    emit(json.dumps({'id': result['id'], 'labels': result.get('labelIds', [])}, indent=2))
