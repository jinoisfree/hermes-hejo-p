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

def _datetime_with_timezone(value: str) -> str:
    if not value:
        return value
    if 'T' not in value:
        return value
    if value.endswith('Z'):
        return value
    tail = value[10:]
    if '+' in tail or '-' in tail:
        return value
    return value + 'Z'

def calendar_list(args):
    now = datetime.now(timezone.utc)
    time_min = _datetime_with_timezone(args.start or now.isoformat())
    time_max = _datetime_with_timezone(args.end or (now + timedelta(days=7)).isoformat())
    service = build_service('calendar', 'v3')
    results = service.events().list(calendarId=args.calendar, timeMin=time_min, timeMax=time_max, maxResults=args.max, singleEvents=True, orderBy='startTime').execute()
    events = []
    for e in results.get('items', []):
        events.append({'id': e['id'], 'summary': e.get('summary', '(no title)'), 'start': e.get('start', {}).get('dateTime', e.get('start', {}).get('date', '')), 'end': e.get('end', {}).get('dateTime', e.get('end', {}).get('date', '')), 'location': e.get('location', ''), 'description': e.get('description', ''), 'status': e.get('status', ''), 'htmlLink': e.get('htmlLink', '')})
    emit(json.dumps(events, indent=2, ensure_ascii=False))

def calendar_create(args):
    event = {'summary': args.summary, 'start': {'dateTime': args.start}, 'end': {'dateTime': args.end}}
    if args.location:
        event['location'] = args.location
    if args.description:
        event['description'] = args.description
    if args.attendees:
        event['attendees'] = [{'email': e.strip()} for e in args.attendees.split(',') if e.strip()]
    service = build_service('calendar', 'v3')
    result = service.events().insert(calendarId=args.calendar, body=event).execute()
    emit(json.dumps({'status': 'created', 'id': result['id'], 'summary': result.get('summary', ''), 'htmlLink': result.get('htmlLink', '')}, indent=2))

def calendar_delete(args):
    service = build_service('calendar', 'v3')
    service.events().delete(calendarId=args.calendar, eventId=args.event_id).execute()
    emit(json.dumps({'status': 'deleted', 'eventId': args.event_id}))
