"""Load this service's credential without putting it on the command line."""

import argparse
import os
from pathlib import Path
import re


def credential(directory, name, pattern):
    with (directory / name).open(encoding='ascii') as stream:
        value = stream.read(1024).removesuffix('\n')
    if not re.fullmatch(pattern, value):
        raise ValueError(f'Invalid {name} format')
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='service', required=True)
    commands.add_parser('magpie')
    edge = commands.add_parser('caddy')
    edge.add_argument('action', choices=('validate', 'run'))
    edge.add_argument('config')
    args = parser.parse_args()
    try:
        directory = Path(os.environ['CREDENTIALS_DIRECTORY'])
        env = os.environ.copy()
        if args.service == 'magpie':
            env['SERAPH_PILOT_UPSTREAM_TOKEN'] = credential(directory, 'upstream-token', r'srp_[A-Za-z0-9_-]{64}')
            command = ['/usr/bin/magpie', 'serve']
        else:
            env['SERAPH_PILOT_EDGE_TOKEN'] = credential(directory, 'edge-token', r'[0-9a-f]{64}')
            command = ['/usr/bin/caddy', args.action, '--adapter', 'caddyfile', '--config', args.config]
        os.execve(command[0], command, env)
    except (OSError, ValueError, KeyError):
        parser.exit(1, 'Pilot launcher could not read its credential or execute its service.\n')


if __name__ == '__main__':
    main()
