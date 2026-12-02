"""Explicit trusted maintenance for derived read payloads, never Agent recall.

No result or truth decisions live here. Metadata lookup authorizes scope but
still requires current source/review/acceptance/time checks before serving any
knowledge. Ready state requires exact canonical revision coverage and values.
"""
from dataclasses import fields
import sqlite3
from .core import fail, PlatformError, revision
from .lexical_payload import PreparedBody, prepare_body
from .lexical_index import NORMALIZATION_VERSION

PAYLOAD_FIELDS=tuple(field.name for field in fields(PreparedBody))
COLUMNS=('scope_id','assertion_id','assertion_revision',*PAYLOAD_FIELDS)


def tracking_triggers():
    yield 'read_payload_canonical_dirty', """CREATE TRIGGER read_payload_canonical_dirty AFTER UPDATE OF generation ON lexical_canonical_generation WHEN new.generation!=old.generation BEGIN
 UPDATE read_payload_meta SET state='building' WHERE id=1;
END"""
    for operation in ('INSERT','UPDATE','DELETE'):
        name='read_payload_'+operation.lower()+'_dirty'
        yield name,f"""CREATE TRIGGER {name} AFTER {operation} ON read_body_payloads BEGIN
 UPDATE read_payload_meta SET state='building' WHERE id=1;
END"""


class ReadPayloadIndex:
    def __init__(self, store):self.store=store;self.db=store.db

    def _tracking_intact(self):
        actual=dict(self.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'read_payload_%'"))
        from .lexical_canonical import CanonicalLexicalIndex
        return actual==dict(tracking_triggers()) and CanonicalLexicalIndex(self.store)._tracking_intact()

    def _generation(self):
        row=self.db.execute('SELECT generation FROM lexical_canonical_generation WHERE id=1').fetchone()
        if not row or type(row[0]) is not int or row[0]<0:fail('READ_PAYLOAD_UNAVAILABLE','Canonical generation is unavailable.')
        return row[0]

    def _head(self):
        row=self.db.execute('SELECT format,state,generation,normalization FROM read_payload_meta WHERE id=1').fetchone()
        return tuple(row) if row else None

    def _expected(self):
        for scope,key,version,raw in self.db.execute('SELECT scope_id,assertion_id,revision,body_json FROM assertion_revisions ORDER BY scope_id,assertion_id,revision'):
            try:payload=prepare_body(raw)
            except ValueError:fail('READ_PAYLOAD_INPUT','A canonical body cannot be prepared.')
            yield (scope,key,version,*(getattr(payload,name) for name in PAYLOAD_FIELDS))

    def _audit(self):
        expected_count=indexed_count=mismatches=protected=0;sentinel=object()
        rows=iter(self.db.execute('SELECT '+','.join(COLUMNS)+' FROM read_body_payloads ORDER BY scope_id,assertion_id,assertion_revision'))
        indexed=next(rows,sentinel)
        for expected in self._expected():
            expected_count+=1;protected+=bool(expected[6])
            while indexed is not sentinel and tuple(indexed[:3])<expected[:3]:
                indexed_count+=1;mismatches+=1;indexed=next(rows,sentinel)
            if indexed is sentinel or tuple(indexed[:3])!=expected[:3]:mismatches+=1
            else:
                indexed_count+=1;mismatches+=expected!=tuple(indexed);indexed=next(rows,sentinel)
        while indexed is not sentinel:
            indexed_count+=1;mismatches+=1;indexed=next(rows,sentinel)
        generation=self._generation();tracking=self._tracking_intact()
        checkpoint=self._head()==(1,'ready',generation,NORMALIZATION_VERSION)
        return {'schema':'seraph.read-payload-audit/1','read_only':True,'canonical_generation':generation,
                'expected_rows':expected_count,'indexed_rows':indexed_count,'mismatched_rows':mismatches,
                'protected_rows':protected,'coverage_matches':mismatches==0,'tracking_intact':tracking,
                'checkpoint_current':checkpoint,'certified':mismatches==0 and tracking and checkpoint,
                'serves_agent_reads':False}

    def audit(self):
        with self.store.transaction(read_only=True):return self._audit()

    def rebuild(self):
        # Trusted host operation, deliberately not an Agent tool or implicit read.
        if getattr(self.store,'_reader',False):fail('READ_PAYLOAD_READ_ONLY','Rebuild requires the trusted writer host.')
        with self.store.transaction():
            head=self._head()
            if not head or head[0]!=1:fail('READ_PAYLOAD_FORMAT','Read payload format is unavailable.')
            if not self._tracking_intact():fail('READ_PAYLOAD_TRACKING','Read payload invalidation is incomplete.')
            self.db.execute("UPDATE read_payload_meta SET state='building' WHERE id=1")
            self.db.execute('DELETE FROM read_body_payloads')
            sql='INSERT INTO read_body_payloads ('+','.join(COLUMNS)+') VALUES ('+','.join('?' for _ in COLUMNS)+')'
            for row in self._expected():self.db.execute(sql,row)
            checked=self._audit()
            if not checked['coverage_matches']:fail('READ_PAYLOAD_COVERAGE','Read payload coverage is incomplete.')
            self.db.execute("UPDATE read_payload_meta SET state='ready',generation=?,normalization=? WHERE id=1",(checked['canonical_generation'],NORMALIZATION_VERSION))
            return {**checked,'read_only':False,'checkpoint_current':True,'certified':True}

    def verify_startup(self):
        with self.store.transaction():
            head=self._head()
            if not head or head[1]!='ready':return {'state':'unready','code':None}
            try:
                report=self._audit()
                if not report['certified']:fail('READ_PAYLOAD_COVERAGE','Read payload certification failed.')
            except (PlatformError,sqlite3.DatabaseError) as error:
                if isinstance(error,PlatformError) and error.code not in ('READ_PAYLOAD_INPUT','READ_PAYLOAD_UNAVAILABLE','READ_PAYLOAD_COVERAGE'):raise
                self.db.execute("UPDATE read_payload_meta SET state='building' WHERE id=1")
                return {'state':'quarantined','code':error.code if isinstance(error,PlatformError) else 'READ_PAYLOAD_UNAVAILABLE'}
            return {'state':'verified','code':None}

    def ready_in_snapshot(self):
        """Internal gate only, after caller authorization in a native transaction."""
        if not self.db.in_transaction:return False
        return self._tracking_intact() and self._head()==(1,'ready',self._generation(),NORMALIZATION_VERSION)

    def get(self, session, scope_id, assertion_id, assertion_revision):
        revision(assertion_revision)
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            if not self._tracking_intact() or self._head()!=(1,'ready',self._generation(),NORMALIZATION_VERSION):return None
            row=self.db.execute('SELECT '+','.join(PAYLOAD_FIELDS)+' FROM read_body_payloads WHERE scope_id=? AND assertion_id=? AND assertion_revision=?',(scope_id,assertion_id,assertion_revision)).fetchone()
            if row is None:return None
            values=list(row);values[3]=bool(values[3])
            return PreparedBody(*values)
