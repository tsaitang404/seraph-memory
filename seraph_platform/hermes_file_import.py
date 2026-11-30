"""Explicit two-file L1 import; no Agent writes, model calls or implicit adoption."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .cache import MemoryCache
from .core import digest, fail
from .privacy import credential_like

FILES = {'memory': 'MEMORY.md', 'user': 'USER.md'}


def read_files(directory):
    directory = Path(directory).absolute()
    info = directory.stat()
    if (directory.resolve() != directory or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        fail('FILE_PRIVATE_DIRECTORY_REQUIRED', 'Use the explicit canonical private memories directory.')
    contents = {}
    for target, name in FILES.items():
        fd = os.open(directory/name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) not in (0o600, 0o640, 0o644)
                    or info.st_size > 220000):
                fail('FILE_PRIVATE_FILE_REQUIRED', 'Memory inputs must be bounded owned regular files.')
            data = stream.read(220001)
            after = os.fstat(stream.fileno())
            current = (directory/name).lstat()
            if ((info.st_ino, info.st_dev, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                    != (after.st_ino, after.st_dev, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                    or (current.st_ino, current.st_dev) != (info.st_ino, info.st_dev)):
                fail('FILE_IMPORT_STALE', 'Memory input changed while reading; establish a frozen input first.')
        if len(data) > 220000:
            fail('FILE_TOO_LARGE', 'Memory input exceeds the import limit.')
        try:
            contents[target] = data.decode('utf-8')
        except UnicodeError:
            fail('FILE_ENCODING_INVALID', 'Memory inputs must be UTF-8.')
    return contents


class HermesFileImport:
    def __init__(self, store):
        self.store = store
        self.cache = MemoryCache(store)

    def _inputs(self, instance, contents, bindings):
        if not isinstance(instance, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}', instance):
            fail('INPUT_INVALID', 'Use one stable host/profile instance identity.')
        if not isinstance(contents, dict) or set(contents) != set(FILES):
            fail('INPUT_INVALID', 'Both complete memory and user files are required.')
        if not isinstance(bindings, dict) or set(bindings)-set(FILES):
            fail('INPUT_INVALID', 'Only explicit memory/user cache bindings are supported.')
        if any(not isinstance(value, str) or not value for value in bindings.values()) or len(set(bindings.values())) != len(bindings):
            fail('INPUT_INVALID', 'Existing bindings must identify distinct caches.')
        for content in contents.values():
            if (not isinstance(content, str) or len(content) > 100000
                    or len(json.dumps(content, ensure_ascii=False).encode()) > 220000):
                fail('FILE_TOO_LARGE', 'Complete memory input exceeds the cache bridge limit.')
            if credential_like(content):
                fail('FILE_CREDENTIAL', 'Review credential-like content before importing; original files are unchanged.')
        return {target: hashlib.sha256(content.encode()).hexdigest() for target, content in contents.items()}

    def preview(self, session, scope_id, *, instance, contents, bindings=None):
        bindings = {} if bindings is None else bindings
        hashes = self._inputs(instance, contents, bindings)
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'read')
            files = {}
            for target, filename in FILES.items():
                name = f'hermes/{instance}/{filename}'
                existing = self.store.db.execute('SELECT id FROM memory_caches WHERE scope_id=? AND name=?', (scope_id, name)).fetchone()
                cache_id = bindings.get(target)
                if existing and cache_id != existing['id']:
                    fail('CACHE_ADOPTION_REQUIRED', 'A cache already has this source name; explicitly verify and bind its identity.')
                row = None if cache_id is None else self.cache.get(session, scope_id, cache_id)
                if row is not None and row['content'] != contents[target]:
                    fail('FILE_CONFLICT', 'Existing cache and complete input differ; no cache or file is overwritten.')
                files[target] = {'name': name if row is None else row['name'], 'cache_id': cache_id,
                    'revision': None if row is None else row['current_revision'], 'sha256': hashes[target],
                    'characters': len(contents[target]), 'bytes': len(contents[target].encode()),
                    'action': 'create' if row is None else 'reuse',
                    'capacity_chars': max(8000, len(contents[target])) if row is None else row['capacity_chars'],
                    'auto_compress': False if row is None else row['auto_compress']}
            plan = {'schema': 'seraph.hermes-file-import/1', 'scope_id': scope_id, 'instance': instance, 'files': files}
            return {**plan, 'plan_digest': digest(plan)}

    def apply(self, session, scope_id, *, instance, contents, expected_plan_digest, operation_id, bindings=None):
        bindings = {} if bindings is None else bindings
        hashes = self._inputs(instance, contents, bindings)
        if not isinstance(expected_plan_digest, str) or not re.fullmatch('[a-f0-9]{64}', expected_plan_digest):
            fail('INPUT_INVALID', 'An explicitly reviewed preview digest is required.')
        payload = dict(instance=instance, hashes=hashes, bindings=bindings, expected_plan_digest=expected_plan_digest)
        def action():
            plan = self.preview(session, scope_id, instance=instance, contents=contents, bindings=bindings)
            if plan['plan_digest'] != expected_plan_digest:
                fail('FILE_IMPORT_STALE', 'Cache identity or revision changed after preview.')
            result = {}
            for target, item in plan['files'].items():
                cache_id = item['cache_id']
                if item['action'] == 'create':
                    created = self.cache.create(session, scope_id, name=item['name'], content=contents[target],
                        auto_compress=False, capacity_chars=item['capacity_chars'],
                        operation_id='hermes-file:' + digest([operation_id, target]))
                    cache_id = created['cache_id']
                row = self.cache.get(session, scope_id, cache_id)
                if row['content'] != contents[target]:
                    fail('FILE_CONFLICT', 'Imported cache failed the complete-content check.')
                result[target] = {'cache_id': cache_id, 'initial_hash': hashes[target],
                    'initial_revision': row['current_revision']}
            return {'schema': plan['schema'], 'plan_digest': expected_plan_digest, 'file_bindings': result,
                'agent_files_modified': False, 'model_called': False, 'binding_requires_fresh_verification': True}
        return self.store._command(session, scope_id, 'write', operation_id, 'hermes.files.import', payload, action)
