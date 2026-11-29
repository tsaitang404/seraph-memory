"""Bounded multipart session staging; only complete snapshots become L1 sources."""
import hashlib
import json
import re
from .core import fail, text, digest
from .privacy import credential_like
from .models import strict_json


class SessionSnapshots:
    def __init__(self, store):
        self.store = store

    def _get(self, session, scope_id, snapshot_id):
        self.store._authorize(session, scope_id, 'read')
        row = self.store.db.execute('SELECT * FROM session_snapshots WHERE id=? AND scope_id=? AND principal_id=?',
                                    (snapshot_id,scope_id,session.principal_id)).fetchone()
        if row is None:
            fail('NOT_FOUND','Session snapshot is unavailable.')
        return row

    def stage(self, session, scope_id, *, external_key, content_hash, total_bytes,
              part_count, ordinal, content, operation_id):
        external_key = text(external_key,'external_key',200)
        if (not isinstance(content_hash,str) or not re.fullmatch('[0-9a-f]{64}',content_hash)
                or type(total_bytes) is not int or not 1 <= total_bytes <= 8388608
                or type(part_count) is not int or not 1 <= part_count <= 256
                or type(ordinal) is not int or not 0 <= ordinal < part_count
                or not isinstance(content,str) or not 1 <= len(content) <= 32000):
            fail('INPUT_INVALID','Invalid bounded session part.')
        if credential_like(content):
            fail('SESSION_CREDENTIAL','Credential-like session content cannot be staged.')
        snapshot_id = digest([scope_id,session.principal_id,external_key,content_hash])
        payload = dict(external_key=external_key,content_hash=content_hash,total_bytes=total_bytes,
                       part_count=part_count,ordinal=ordinal,content=content)
        def action():
            row = self.store.db.execute('SELECT * FROM session_snapshots WHERE id=?',(snapshot_id,)).fetchone()
            if row is None:
                self.store.db.execute('INSERT INTO session_snapshots VALUES (?,?,?,?,?,?,?,\'staging\',?)',
                    (snapshot_id,scope_id,session.principal_id,external_key,content_hash,total_bytes,part_count,self.store.clock()))
            elif row['total_bytes'] != total_bytes or row['part_count'] != part_count:
                fail('SESSION_CONFLICT','Snapshot declaration changed.')
            old = self.store.db.execute('SELECT content FROM session_snapshot_parts WHERE snapshot_id=? AND ordinal=?',
                                       (snapshot_id,ordinal)).fetchone()
            if old is not None and old['content'] != content:
                fail('SESSION_CONFLICT','Snapshot part changed.')
            if old is None:
                self.store.db.execute('INSERT INTO session_snapshot_parts VALUES (?,?,?,?,?,NULL)',
                    (snapshot_id,scope_id,ordinal,content,hashlib.sha256(content.encode()).hexdigest()))
            parts = self.store.db.execute('SELECT content FROM session_snapshot_parts WHERE snapshot_id=?',(snapshot_id,)).fetchall()
            if sum(len(p['content'].encode()) for p in parts) > total_bytes:
                fail('SESSION_CONFLICT','Parts exceed declared size.')
            return {'snapshot_id':snapshot_id,'received_parts':len(parts)}
        return self.store._command(session,scope_id,'write',operation_id,'session.stage',payload,action)

    def finalize(self, session, scope_id, *, snapshot_id, operation_id):
        def action():
            row = self._get(session,scope_id,snapshot_id)
            parts = self.store.db.execute('SELECT * FROM session_snapshot_parts WHERE snapshot_id=? ORDER BY ordinal',(snapshot_id,)).fetchall()
            if len(parts) != row['part_count']:
                fail('SESSION_INCOMPLETE','Session parts are incomplete.')
            content = ''.join(p['content'] for p in parts)
            if len(content.encode()) != row['total_bytes'] or hashlib.sha256(content.encode()).hexdigest() != row['content_hash']:
                fail('SESSION_CONFLICT','Session integrity check failed.')
            try:
                parsed = strict_json(content)
                if (not isinstance(parsed,dict) or set(parsed) != {'schema','messages'}
                        or parsed['schema'] != 'seraph.session/1' or not isinstance(parsed['messages'],list)):
                    raise ValueError('schema')
            except (ValueError,UnicodeError):
                fail('SESSION_INVALID','Invalid session document.')
            if credential_like(content):
                fail('SESSION_CREDENTIAL','Credential-like session content cannot be finalized.')
            sources = []
            for part in parts:
                key = 'session-part:' + snapshot_id + ':' + str(part['ordinal'])
                source = self.store.record_source(session,scope_id,system='memory.l1/1', external_id=key,
                    content=part['content'],external_revision=part['content_hash'],operation_id=key)
                self.store.db.execute('UPDATE session_snapshot_parts SET source_id=? WHERE snapshot_id=? AND ordinal=?',
                                     (source['source_id'],snapshot_id,part['ordinal']))
                sources.append(source)
            self.store.db.execute("UPDATE session_snapshots SET state='complete' WHERE id=?",(snapshot_id,))
            return {'snapshot_id':snapshot_id,'state':'complete','sources':sources}
        return self.store._command(session,scope_id,'write',operation_id,'session.finalize',{'snapshot_id':snapshot_id},action)

    def get(self, session, scope_id, *, snapshot_id):
        with self.store.transaction():
            row = self._get(session,scope_id,snapshot_id)
            parts = self.store.db.execute('SELECT ordinal,content_hash,source_id FROM session_snapshot_parts WHERE snapshot_id=? ORDER BY ordinal',(snapshot_id,)).fetchall()
            return {**dict(row),'parts':[dict(p) for p in parts]}

    def part(self, session, scope_id, *, snapshot_id, ordinal):
        with self.store.transaction():
            self._get(session,scope_id,snapshot_id)
            if type(ordinal) is not int:
                fail('INPUT_INVALID','Invalid part ordinal.')
            row = self.store.db.execute('SELECT ordinal,content,content_hash,source_id FROM session_snapshot_parts WHERE snapshot_id=? AND ordinal=?',(snapshot_id,ordinal)).fetchone()
            if row is None:
                fail('NOT_FOUND','Session part is unavailable.')
            return dict(row)
