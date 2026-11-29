"""Explicit L1 file binding with a common ancestor and host-supplied writer lock."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
from .client import ClientError
from .privacy import credential_like


def fingerprint(content):
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


class CacheFileBridge:
    """Never discovers files/caches or creates a replacement cache.

    lock must be the Agent's actual writer lock, held during the whole exchange.
    Editors ignoring that lock are outside this cooperative concurrency contract.
    """
    def __init__(self, client, *, cache_id, path, state_path, lock):
        self.client = client
        self.cache_id = cache_id
        self.path = Path(path).absolute()
        self.state_path = Path(state_path).absolute()
        if (not isinstance(cache_id,str) or not cache_id or not callable(lock)
                or self.path == self.state_path or self.path.resolve() != self.path
                or self.state_path.parent.resolve() != self.state_path.parent):
            raise ClientError('FILE_BINDING_INVALID')
        parent = self.state_path.parent.stat()
        if parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) != 0o700:
            raise ClientError('FILE_PRIVATE_DIRECTORY_REQUIRED')
        file_parent = self.path.parent.stat()
        if file_parent.st_uid != os.getuid() or file_parent.st_mode & 0o022:
            raise ClientError('FILE_PRIVATE_DIRECTORY_REQUIRED')
        self.lock = lock
        self.binding = fingerprint(json.dumps([client.binding_id,cache_id,str(self.path)],sort_keys=True))

    def _read(self, path, maximum):
        fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info = os.fstat(stream.fileno())
            mode = stat.S_IMODE(info.st_mode)
            private_parent = path.parent.stat()
            # Hermes creates 0644 memory files inside its 0700 memories directory.
            # State remains 0600; public parent directories never relax file mode.
            acceptable_mode = mode == 0o600 or (path == self.path and mode in (0o640,0o644)
                and private_parent.st_uid == os.getuid() and stat.S_IMODE(private_parent.st_mode) == 0o700)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or not acceptable_mode or info.st_nlink != 1 or info.st_size>maximum):
                raise ClientError('FILE_PRIVATE_FILE_REQUIRED')
            data = stream.read(maximum+1)
        if len(data)>maximum:
            raise ClientError('FILE_TOO_LARGE')
        try:
            return data.decode('utf-8')
        except UnicodeError:
            raise ClientError('FILE_ENCODING_INVALID') from None

    def _content(self, value):
        if (not isinstance(value,str) or len(value)>100000
                or len(json.dumps(value,ensure_ascii=False).encode())>220000):
            raise ClientError('FILE_TOO_LARGE')
        if credential_like(value):
            raise ClientError('FILE_CREDENTIAL')
        return value

    def _remote(self):
        row = self.client.call('memory_cache_get',{'cache_id':self.cache_id})
        if (not isinstance(row,dict) or row.get('cache_id') != self.cache_id
                or type(row.get('current_revision')) is not int or row['current_revision']<1
                or row.get('revision') != row['current_revision']):
            raise ClientError('CLIENT_RESPONSE_INVALID')
        return self._content(row.get('content')),row['current_revision']

    def _state(self):
        try:
            result = json.loads(self._read(self.state_path,4096))
        except FileNotFoundError:
            raise ClientError('FILE_UNBOUND') from None
        except (ValueError,UnicodeError):
            raise ClientError('FILE_STATE_INVALID') from None
        if (not isinstance(result,dict) or set(result) != {'binding','hash','revision'}
                or result['binding'] != self.binding or not isinstance(result['hash'],str)
                or len(result['hash']) != 64 or type(result['revision']) is not int or result['revision']<1):
            raise ClientError('FILE_STATE_INVALID')
        return result

    def _atomic_write(self, path, content):
        fd,name = tempfile.mkstemp(prefix='.seraph_',dir=path.parent)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(content.encode('utf-8'))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name,path)
            directory = os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def _save(self, content, revision):
        self._atomic_write(self.state_path,json.dumps({'binding':self.binding,'hash':fingerprint(content),'revision':revision},sort_keys=True))

    def baseline(self):
        with self.lock(self.path):
            state = self._state()
            return {'hash':state['hash'],'revision':state['revision']}

    def bind(self, *, expected_local_hash, expected_revision):
        """Explicitly establish a baseline only when both complete contents agree."""
        if (not isinstance(expected_local_hash,str) or len(expected_local_hash)!=64
                or type(expected_revision) is not int or expected_revision<1):
            raise ClientError('FILE_BINDING_INVALID')
        with self.lock(self.path):
            local = self._content(self._read(self.path,220000))
            remote,revision = self._remote()
            if fingerprint(local) != expected_local_hash or revision != expected_revision:
                raise ClientError('FILE_BINDING_STALE')
            if local != remote:
                raise ClientError('FILE_CONFLICT')
            if self.state_path.exists() or self.state_path.is_symlink():
                self._state()  # Never replace a state belonging to another binding.
            self._save(local,revision)
            return {'state':'bound','revision':revision,'hash':fingerprint(local)}

    def sync(self):
        with self.lock(self.path):
            state = self._state()
            local = self._content(self._read(self.path,220000))
            remote,revision = self._remote()
            local_hash,remote_hash = fingerprint(local),fingerprint(remote)
            if revision < state['revision']:
                raise ClientError('FILE_REMOTE_REWOUND')
            if local == remote:
                self._save(local,revision)
                return {'state':'unchanged','revision':revision}
            if local_hash != state['hash'] and remote_hash != state['hash']:
                raise ClientError('FILE_CONFLICT')
            if local_hash != state['hash']:
                operation = 'file-sync:' + fingerprint(json.dumps([self.binding,revision,local_hash]))
                result = self.client.call('memory_cache_write',{'cache_id':self.cache_id,'content':local,
                    'expected_revision':revision,'reason':'Explicit bound Agent file update','operation_id':operation})
                if (not isinstance(result,dict) or result.get('cache_id') != self.cache_id
                        or type(result.get('revision')) is not int or result['revision'] != revision+1):
                    raise ClientError('CLIENT_RESPONSE_INVALID')
                self._save(local,result['revision'])
                return {'state':'pushed','revision':result['revision']}
            # Remote changed, local still equals our common ancestor. The host lock
            # serializes this rename with the Agent's own writes.
            self._atomic_write(self.path,remote)
            self._save(remote,revision)
            return {'state':'pulled','revision':revision}
