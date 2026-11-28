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

def contacts_list(args):
    service = build_service('people', 'v1')
    results = service.people().connections().list(resourceName='people/me', pageSize=args.max, personFields='names,emailAddresses,phoneNumbers').execute()
    contacts = []
    for person in results.get('connections', []):
        names = person.get('names', [{}])
        emails = person.get('emailAddresses', [])
        phones = person.get('phoneNumbers', [])
        contacts.append({'name': names[0].get('displayName', '') if names else '', 'emails': [e.get('value', '') for e in emails], 'phones': [p.get('value', '') for p in phones]})
    emit(json.dumps(contacts, indent=2, ensure_ascii=False))
