"""Review non-secret pilot parameters and optionally render a staging tree."""

import argparse
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import re
from uuid import UUID

TEMPLATES = Path(__file__).resolve().parents[1] / 'deploy/magpie-pilot'
PRIVATE = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
IDS = ('scope_id', 'instance_id', 'principal_id', 'credential_id')
FIELDS = {
    *IDS, 'slug', 'bind_ipv4', 'client_cidr', 'tls_name', 'tls_port', 'gateway_port',
    'upstream_port', 'dsh_host', 'dsh_profile',
}
ROLES = ('upstream', 'magpie', 'ingress', 'edge')
CONFIG = Path('etc/seraph-magpie-pilot')


def unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError('Duplicate JSON field')
    return value


def match(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def hostname(value):
    label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    return isinstance(value, str) and len(value) <= 253 and match(value, rf'(?:{label}\.)+{label}') and not value.rsplit('.', 1)[1].isdigit()


def canonical_uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value and UUID(value).int != 0
    except ValueError:
        return False


def validate(row):
    if not isinstance(row, dict) or row.keys() != FIELDS:
        raise ValueError('Each instance must use exactly the fields in pilot.example.json')
    if not match(row['slug'], r'[a-z][a-z0-9-]{0,14}[a-z0-9]|[a-z]'):
        raise ValueError('Invalid slug')
    for field in IDS:
        if not canonical_uuid(row[field]):
            raise ValueError(f'Invalid {field}')
    if not hostname(row['tls_name']) or not hostname(row['dsh_host']):
        raise ValueError('TLS and DSH hosts must be explicit DNS names')
    if not match(row['dsh_profile'], r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}'):
        raise ValueError('Invalid DSH profile')
    for field in ('bind_ipv4', 'client_cidr'):
        if not isinstance(row[field], str):
            raise ValueError(f'Invalid {field}')
    address = IPv4Address(row['bind_ipv4'])
    clients = IPv4Network(row['client_cidr'])
    if str(clients) != row['client_cidr'] or not any(clients.subnet_of(block) for block in PRIVATE):
        raise ValueError('client_cidr must be a canonical RFC 1918 IPv4 CIDR')
    if not any(address in block for block in PRIVATE):
        raise ValueError('bind_ipv4 must be an RFC 1918 IPv4 address')
    for field in ('tls_port', 'gateway_port', 'upstream_port'):
        value = row[field]
        if type(value) is not int or not 1024 <= value <= 65535:
            raise ValueError(f'Invalid {field}')
    if row['gateway_port'] == row['upstream_port']:
        raise ValueError('Backend loopback ports must differ within an instance')


def load_plan(path):
    with path.open(encoding='utf-8') as stream:
        document = json.load(stream, object_pairs_hook=unique_object)
    if not isinstance(document, dict) or document.keys() != {'instances'}:
        raise ValueError('Expected an instances list')
    rows = document['instances']
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected at least one pilot instance')
    for row in rows:
        validate(row)
    # Equal loopback ports across instances are intentional. Equal scopes would
    # let both credentials read the same L3 and invalidate this pilot's matrix.
    for fields in (('slug',), ('scope_id',), ('instance_id',), ('principal_id',), ('credential_id',), ('tls_name',),
                   ('bind_ipv4', 'tls_port'), ('dsh_host', 'dsh_profile')):
        if len({tuple(row[field] for field in fields) for row in rows}) != len(rows):
            raise ValueError('Duplicate binding for ' + '/'.join(fields))
    return rows


def render_plan(rows):
    outputs = {CONFIG / filename: (TEMPLATES / filename).read_text()
               for filename in ('routes.caddy', 'launch.py')}
    for row in rows:
        slug = row['slug']
        stem = f'seraph-pilot-{slug}'
        destinations = {f'{role}.service.in': Path(f'etc/systemd/system/{stem}-{role}.service') for role in ROLES}
        destinations['sysusers.conf.in'] = Path(f'etc/sysusers.d/{stem}.conf')
        destinations['Caddyfile.in'] = CONFIG / slug / 'Caddyfile'
        for source, destination in destinations.items():
            template = (TEMPLATES / source).read_text()
            outputs[destination] = re.sub(r'@([A-Z_0-9]+)@', lambda found: str(row[found[1].lower()]), template)
    return outputs


def stage_files(directory, outputs):
    # Never overlay another tree. The private parent is supplied by the caller.
    parent = directory.parent.stat()
    if parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
        raise ValueError('Staging parent must be private and owned by the current user')
    directory.mkdir(mode=0o700)
    for name, value in outputs.items():
        destination = directory / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('x', encoding='utf-8') as stream:
            stream.write(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='validate and render in memory (default)')
    mode.add_argument('--stage', type=Path, metavar='NEW_DIR', help='write only into a new private staging directory')
    args = parser.parse_args()
    try:
        rows = load_plan(args.plan)
        outputs = render_plan(rows)
        if args.stage is not None:
            stage_files(args.stage, outputs)
    except (OSError, ValueError, KeyError, RecursionError) as err:
        # Invalid addresses and duplicate keys in untrusted JSON may contain secrets.
        if type(err) is ValueError:
            detail = str(err)
        elif isinstance(err, json.JSONDecodeError):
            detail = 'Invalid JSON'
        else:
            detail = 'Could not read inputs or create the private staging tree'
        parser.exit(1, f'Pilot plan rejected: {detail}.\n')
    mode_name = 'Staged' if args.stage else 'Dry run'
    print(f'{mode_name}: {len(rows)} instance(s), {len(outputs)} files, credential slots still empty')


if __name__ == '__main__':
    main()
