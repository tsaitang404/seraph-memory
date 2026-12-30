"""Keyed commitments for new queries; legacy plain hashes remain immutable.

The secret lives beside the explicitly selected database in a private directory.
Only an authorized recorder holding the database writer lock calls this module.
Reads, normal retrieval and schema migration never provision a secret. Preserve
this directory separately when backing up a database that contains observations.
"""
import hashlib
import hmac
import os
import secrets
import stat

from .core import encode, fail

SCHEME = 'keyed-query/1'


def _recorded_key_id(store):
    row = store.db.execute('''SELECT json_extract(o.result_json,'$._observation_key_id')
        FROM recall_observation_runs r
        JOIN principals p ON p.id=r.principal_id
        JOIN operations o ON o.workspace_id=p.workspace_id AND o.principal_id=r.principal_id
                         AND o.operation_id=r.operation_id
        WHERE r.origin='workbench' AND json_extract(o.result_json,'$._observation_key_id') IS NOT NULL
        LIMIT 1''').fetchone()
    return row[0] if row else None


def load_key(store):
    """Create once under the writer lock; missing/replaced keys fail closed."""
    if store._reader or not store.db.in_transaction or store._depth != 1:
        fail('OBSERVATION_CONTEXT', 'Query commitments require the recorder writer transaction.')
    expected = _recorded_key_id(store)
    directory = store.path.with_name(store.path.name+'.observations')
    key = b''
    try:
        # If a keyed receipt already exists, never replace a lost secret.
        if expected is None:
            try:
                directory.mkdir(mode=0o700)
            except FileExistsError:
                pass
        root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(root)
            if (directory.resolve() != directory or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o700):
                raise ValueError('private directory required')
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
            try:
                fd = os.open('query.key', flags, dir_fd=root)
            except FileNotFoundError:
                if expected is not None:
                    raise ValueError('recorded secret missing')
                # Publish only complete, synced bytes. A pre-publication crash
                # can leave an unused private temporary file, never a truncated
                # final key. A retry can still create the first valid secret.
                pending = '.query.pending-'+secrets.token_hex(16)
                fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=root)
                try:
                    with os.fdopen(fd, 'wb') as stream:
                        stream.write(secrets.token_bytes(32))
                        stream.flush()
                        os.fsync(stream.fileno())
                    # SQLite serializes recorders and the directory is private;
                    # rename leaves exactly one link even if the process dies.
                    os.rename(pending, 'query.key', src_dir_fd=root, dst_dir_fd=root)
                finally:
                    try:
                        os.unlink(pending, dir_fd=root)
                    except FileNotFoundError:
                        pass
                os.fsync(root)
                fd = os.open('query.key', flags, dir_fd=root)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != 32):
                    raise ValueError('private regular secret required')
                key = os.read(fd, 33)
                if len(key) != 32:
                    raise ValueError('incomplete secret')
            finally:
                os.close(fd)
        finally:
            os.close(root)
    except (OSError, ValueError):
        fail('OBSERVATION_KEY_UNAVAILABLE', 'Query observation secret is missing or invalid; restore the original private secret.')
    key_id = hashlib.sha256(key).hexdigest()
    if expected is not None and not hmac.compare_digest(expected, key_id):
        fail('OBSERVATION_KEY_UNAVAILABLE', 'Query observation secret identity changed; restore the original private secret.')
    return key, key_id


def commitment(key, *, principal_id, scope_id, instance_id, purpose, value):
    # Separate purposes and caller/scope/instance boundaries; query text is
    # transient input to the standard HMAC implementation, never a stored hash.
    message = encode(dict(schema=SCHEME, principal_id=principal_id, scope_id=scope_id,
                          instance_id=instance_id, purpose=purpose, value=value)).encode()
    return SCHEME+':'+hmac.new(key, message, hashlib.sha256).hexdigest()
