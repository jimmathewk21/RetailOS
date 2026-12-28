import json
import os
import sqlite3
from contextlib import closing
from getpass import GetPassWarning, getpass
from warnings import catch_warnings, simplefilter

from .auth import enrolled, hash_password
from .device_vault import Vault
from .synthetic_workspace import safe_path


FILENAME = 'owner-setup.dpapi' if os.name == 'nt' else 'owner-setup.json'


def binding(directory, mode):
    return {'directory': os.path.normcase(str(directory.resolve())), 'mode': mode}


def write_verifier(directory, mode, secret):
    record = {**binding(directory, mode), 'verifier': hash_password(secret)}
    if os.name == 'nt':
        Vault(directory, filename=FILENAME).save(record)
    else:
        scratch = directory / 'owner-setup.pending'
        with os.fdopen(os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as stream:
            json.dump(record, stream)
        os.replace(scratch, directory / FILENAME)


def read_verifier(directory, mode):
    try:
        path = directory / FILENAME
        if not safe_path(path) or path.stat().st_size > 8192:
            return None
        record = (Vault(directory, filename=FILENAME).load() if os.name == 'nt'
                  else json.loads(path.read_text(encoding='utf-8')))
        if not isinstance(record, dict) or any(record.get(key) != value for key, value in binding(directory, mode).items()):
            return None
        encoded = record.get('verifier')
        return encoded if isinstance(encoded, str) and encoded.startswith('$argon2id$') else None
    except (ValueError, OSError):
        return None


def provision(settings, *, demo):
    if settings.mode == 'store':
        raise ValueError('Fresh Stores use Master-issued enrollment and their own local credentials')
    directory = settings.data_dir.resolve()
    if any(part.lower() == 'synthetic-workspaces' for part in directory.parts):
        raise ValueError('Provision setup for a primary workspace only')
    database = directory / 'operations.sqlite3'
    if safe_path(database):
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
            if enrolled(db):
                raise ValueError('Owner setup is already complete')
    with catch_warnings():
        simplefilter('error', GetPassWarning)
        try:
            secret = getpass('Owner setup code: ')
            confirmation = getpass('Confirm owner setup code: ')
        except (GetPassWarning, EOFError):
            raise ValueError('Use an interactive terminal that can hide input') from None
    if secret != confirmation or not (3 if demo else 24) <= len(secret) <= 128:
        raise ValueError('The setup code did not match or does not meet the required length')
    write_verifier(directory, settings.mode, secret)
    print('Owner setup verifier provisioned for this workspace.')
