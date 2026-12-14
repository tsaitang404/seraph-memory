"""Private local outbox for explicitly opted-in session snapshots only."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import threading
from .client import ClientError
from .privacy import credential_like


_POSIX_SECURITY = os.name == 'posix'
_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_NONBLOCK = getattr(os, 'O_NONBLOCK', 0)


def _private(info, mode):
    return (not _POSIX_SECURITY
            or info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == mode)


class SessionDelivery:
    def __init__(self, path, client):
        path = Path(path).absolute()
        parent = path.parent.stat()
        if path.parent.resolve() != path.parent or not _private(parent, 0o700):
            raise ClientError('DELIVERY_PRIVATE_DIRECTORY_REQUIRED')
        fd = os.open(path, os.O_RDWR | os.O_CREAT | _NOFOLLOW | _NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not _private(info, 0o600) or info.st_nlink != 1:
                raise ClientError('DELIVERY_PRIVATE_FILE_REQUIRED')
        finally:
            os.close(fd)
        self._client = client
        self.binding_id = client.binding_id
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
        try:
            self._db.execute('PRAGMA synchronous=FULL')
            self._db.execute('PRAGMA secure_delete=ON')
            self._db.execute('BEGIN IMMEDIATE')
            tables = {r[0] for r in self._db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not tables:
                self._db.execute('CREATE TABLE delivery_metadata(version INTEGER NOT NULL, binding TEXT NOT NULL)')
                self._db.execute('INSERT INTO delivery_metadata VALUES (1,?)', (client.binding_id,))
                self._db.execute('''CREATE TABLE deliveries(
                    operation_id TEXT PRIMARY KEY, payload TEXT, payload_hash TEXT NOT NULL,
                    receipt TEXT, attempts INTEGER NOT NULL DEFAULT 0, error TEXT,
                    CHECK((payload IS NULL) != (receipt IS NULL)))''')
            elif tables != {'delivery_metadata', 'deliveries'}:
                raise ClientError('DELIVERY_DATABASE_INVALID')
            metadata = self._db.execute('SELECT version,binding FROM delivery_metadata').fetchall()
            if metadata not in ([(1, client.binding_id)], [(2, client.binding_id)]):
                raise ClientError('DELIVERY_BINDING_MISMATCH')
            if metadata[0][0] == 1:
                self._db.execute("ALTER TABLE deliveries ADD COLUMN kind TEXT NOT NULL DEFAULT 'source'")
                self._db.execute('UPDATE delivery_metadata SET version=2')
            self._db.execute('COMMIT')
        except Exception:
            self._db.rollback()
            self._db.close()
            raise

    def close(self):
        with self._lock:
            self._db.close()

    def enqueue(self, arguments):
        if (not isinstance(arguments, dict) or set(arguments) != {
                'system','external_id','content','external_revision','operation_id'}
                or arguments['system'] != 'memory.l1/1'
                or not all(isinstance(v, str) for v in arguments.values())
                or not arguments['operation_id'] or len(arguments['operation_id']) > 200
                or arguments['external_id'] != arguments['operation_id']
                or hashlib.sha256(arguments['content'].encode()).hexdigest() != arguments['external_revision']
                or credential_like(arguments['content'])):
            raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        payload = json.dumps(arguments, sort_keys=True, ensure_ascii=False, allow_nan=False)
        if len(payload.encode()) > 250000:
            raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        return self._enqueue(arguments['operation_id'],payload,'source')

    def enqueue_snapshot(self, *, external_key, content):
        if (not isinstance(external_key,str) or not external_key or len(external_key)>200
                or not isinstance(content,str) or not content or len(content.encode())>8388608
                or len(content)>32000*256 or credential_like(content)):
            raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        payload = json.dumps({'external_key':external_key,'content':content},sort_keys=True,ensure_ascii=False)
        key = 'multipart:' + hashlib.sha256(payload.encode()).hexdigest()
        return self._enqueue(key,payload,'multipart')

    def _enqueue(self, key, payload, kind):
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with self._lock:
            self._db.execute('BEGIN IMMEDIATE')
            try:
                existing = self._db.execute('SELECT payload_hash,kind FROM deliveries WHERE operation_id=?', (key,)).fetchone()
                if existing and (existing[0] != digest or existing[1] != kind):
                    raise ClientError('DELIVERY_OPERATION_REUSED')
                if not existing:
                    self._db.execute('INSERT INTO deliveries(operation_id,payload,payload_hash,kind) VALUES (?,?,?,?)', (key,payload,digest,kind))
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
        return key

    def deliver(self, key):
        with self._lock:
            row = self._db.execute('SELECT payload,receipt,kind FROM deliveries WHERE operation_id=?', (key,)).fetchone()
            if row is None:
                raise ClientError('DELIVERY_NOT_FOUND')
            if row[1] is not None:
                return json.loads(row[1])
            self._db.execute('UPDATE deliveries SET attempts=attempts+1 WHERE operation_id=?', (key,))
            payload = json.loads(row[0])
        # Concurrent senders may send the same operation; server receipt dedupes it.
        try:
            if row[2] == 'multipart':
                receipt = self._deliver_snapshot(payload,key)
            else:
                receipt = self._client.call('source_record', payload)
            if row[2] != 'multipart' and (not isinstance(receipt, dict) or set(receipt) != {'source_id','revision'}
                    or not isinstance(receipt['source_id'], str) or not receipt['source_id']
                    or type(receipt['revision']) is not int or receipt['revision'] != 1):
                raise ClientError('CLIENT_RESPONSE_INVALID')
        except ClientError as exc:
            with self._lock:
                self._db.execute('UPDATE deliveries SET error=? WHERE operation_id=? AND receipt IS NULL', (exc.code,key))
            raise
        with self._lock:
            self._db.execute('UPDATE deliveries SET payload=NULL,receipt=?,error=NULL WHERE operation_id=?',
                             (json.dumps(receipt,sort_keys=True),key))
        return receipt

    def _deliver_snapshot(self, payload, key):
        content = payload['content']
        parts = [content[i:i+32000] for i in range(0,len(content),32000)]
        encoded = content.encode()
        content_hash = hashlib.sha256(encoded).hexdigest()
        snapshot_id = None
        for ordinal, part in enumerate(parts):
            result = self._client.call('session_stage', {
                'external_key':payload['external_key'], 'content_hash':content_hash,
                'total_bytes':len(encoded),'part_count':len(parts),'ordinal':ordinal,
                'content':part,'operation_id':key+':part:'+str(ordinal)})
            if (not isinstance(result,dict) or not isinstance(result.get('snapshot_id'),str)
                    or not result['snapshot_id'] or (snapshot_id is not None and snapshot_id != result['snapshot_id'])):
                raise ClientError('CLIENT_RESPONSE_INVALID')
            snapshot_id = result['snapshot_id']
        result = self._client.call('session_finalize', {'snapshot_id':snapshot_id,'operation_id':key+':finish'})
        if (not isinstance(result,dict) or result.get('snapshot_id') != snapshot_id
                or result.get('state') != 'complete' or not isinstance(result.get('sources'),list)
                or len(result['sources']) != len(parts)):
            raise ClientError('CLIENT_RESPONSE_INVALID')
        if any(not isinstance(s,dict) or set(s) != {'source_id','revision'}
               or not isinstance(s['source_id'],str) or not s['source_id']
               or type(s['revision']) is not int or s['revision'] != 1 for s in result['sources']):
            raise ClientError('CLIENT_RESPONSE_INVALID')
        if len({s['source_id'] for s in result['sources']}) != len(parts):
            raise ClientError('CLIENT_RESPONSE_INVALID')
        return result

    def retry_pending(self, *, limit=20):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        with self._lock:
            keys = [r[0] for r in self._db.execute('SELECT operation_id FROM deliveries WHERE receipt IS NULL ORDER BY rowid LIMIT ?', (limit,))]
        result = {'stored':0, 'failed':0}
        for key in keys:
            try:
                self.deliver(key)
                result['stored'] += 1
            except ClientError:
                result['failed'] += 1
        return result

    def status(self):
        with self._lock:
            row = self._db.execute('SELECT COUNT(*),SUM(receipt IS NULL),SUM(attempts) FROM deliveries').fetchone()
            return {'total':row[0], 'pending':row[1] or 0, 'attempts':row[2] or 0}
