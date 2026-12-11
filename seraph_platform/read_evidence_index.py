"""Trusted derived evidence identity maintenance, never recall or source validity."""
from pathlib import Path
import sqlite3
from .core import fail,PlatformError,revision
from .read_evidence_metadata import EvidenceMetadata,prepare_evidence_metadata

COLUMNS=('scope_id','assertion_id','assertion_revision','edge_count','source_id','source_revision')
_VIEW='CREATE VIEW active_assertion_evidence AS'+Path(__file__).with_name('migration_v86.sql').read_text().split('CREATE VIEW active_assertion_evidence AS',1)[1].split(';',1)[0]
_VIEW=_VIEW.strip().removesuffix(';')


def tracking_triggers():
    for table in ('assertion_revisions','assertion_evidence','evidence_contributions','evidence_contribution_withdrawals','evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals','evidence_coalescence_derivations','evidence_coalescence_roots','evidence_coalescence_seals','operations'):
        for operation in ('INSERT','UPDATE','DELETE'):
            name='read_evidence_track_'+table+'_'+operation.lower()
            condition=''
            if table=='operations':
                refs=('NEW',) if operation=='INSERT' else ('OLD',) if operation=='DELETE' else ('OLD','NEW')
                condition=' WHEN '+' OR '.join(f"(json_valid({r}.result_json) AND json_extract({r}.result_json,'$.schema') IN ('seraph.evidence-identity-registration/1','seraph.evidence-coalescence-registration/1'))" for r in refs)
            yield name,f'''CREATE TRIGGER {name} AFTER {operation} ON {table}{condition} BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END'''
    for table,suffix in (('read_evidence_payloads','payload'),('read_evidence_generation','generation')):
        for operation in ('INSERT','UPDATE','DELETE'):
            name='read_evidence_'+suffix+'_'+operation.lower()+'_dirty'
            yield name,f'''CREATE TRIGGER {name} AFTER {operation} ON {table} BEGIN
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END'''


class ReadEvidenceIndex:
    def __init__(self,store):self.store=store;self.db=store.db

    def _tracking_intact(self):
        from .evidence_coalescence import verify_schema
        try:verify_schema(self.store,code='READ_EVIDENCE_TRACKING')
        except PlatformError:return False
        actual=dict(self.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'read_evidence_%'"))
        view=self.db.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='active_assertion_evidence'").fetchone()
        return actual==dict(tracking_triggers()) and view is not None and view[0]==_VIEW

    def _generation(self):
        row=self.db.execute('SELECT generation FROM read_evidence_generation WHERE id=1').fetchone()
        if not row or type(row[0]) is not int or row[0]<0:fail('READ_EVIDENCE_UNAVAILABLE','Evidence generation is unavailable.')
        return row[0]

    def _head(self):
        row=self.db.execute('SELECT format,state,generation FROM read_evidence_meta WHERE id=1').fetchone()
        return tuple(row) if row else None

    def _expected(self):
        try:
            for item in prepare_evidence_metadata(self.store):yield tuple(getattr(item,name) for name in COLUMNS)
        except ValueError:fail('READ_EVIDENCE_INPUT','Evidence identity preparation failed.')

    def _indexed(self):
        for row in self.db.execute('SELECT '+','.join(COLUMNS)+' FROM read_evidence_payloads ORDER BY scope_id,assertion_id,assertion_revision'):
            try:EvidenceMetadata(*row)
            except ValueError:fail('READ_EVIDENCE_INPUT','A derived evidence identity is malformed.')
            yield row

    def _audit(self):
        expected_count=indexed_count=mismatches=0;sentinel=object()
        rows=iter(self._indexed())
        indexed=next(rows,sentinel)
        for expected in self._expected():
            expected_count+=1
            while indexed is not sentinel and tuple(indexed[:3])<expected[:3]:
                indexed_count+=1;mismatches+=1;indexed=next(rows,sentinel)
            if indexed is sentinel or tuple(indexed[:3])!=expected[:3]:mismatches+=1
            else:
                indexed_count+=1;mismatches+=tuple(indexed)!=expected;indexed=next(rows,sentinel)
        while indexed is not sentinel:
            indexed_count+=1;mismatches+=1;indexed=next(rows,sentinel)
        generation=self._generation();tracking=self._tracking_intact();checkpoint=self._head()==(1,'ready',generation)
        return {'schema':'seraph.read-evidence-audit/1','read_only':True,'canonical_generation':generation,
                'expected_rows':expected_count,'indexed_rows':indexed_count,'mismatched_rows':mismatches,
                'coverage_matches':mismatches==0,'tracking_intact':tracking,'checkpoint_current':checkpoint,
                'certified':mismatches==0 and tracking and checkpoint,'serves_agent_reads':False,'certifies_source_eligibility':False}

    def audit(self):
        with self.store.transaction(read_only=True):return self._audit()

    def rebuild(self):
        if getattr(self.store,'_reader',False):fail('READ_EVIDENCE_READ_ONLY','Rebuild requires the trusted writer host.')
        with self.store.transaction():
            head=self._head()
            if not head or head[0]!=1:fail('READ_EVIDENCE_FORMAT','Evidence metadata format is unavailable.')
            if not self._tracking_intact():fail('READ_EVIDENCE_TRACKING','Evidence invalidation or view definition is incomplete.')
            self.db.execute("UPDATE read_evidence_meta SET state='building' WHERE id=1")
            self.db.execute('DELETE FROM read_evidence_payloads')
            for row in self._expected():self.db.execute('INSERT INTO read_evidence_payloads VALUES (?,?,?,?,?,?)',row)
            report=self._audit()
            if not report['coverage_matches']:fail('READ_EVIDENCE_COVERAGE','Evidence coverage is incomplete.')
            self.db.execute("UPDATE read_evidence_meta SET state='ready',generation=? WHERE id=1",(report['canonical_generation'],))
            return {**report,'read_only':False,'checkpoint_current':True,'certified':True}

    def verify_startup(self):
        with self.store.transaction():
            head=self._head()
            if not head or head[1]!='ready':return {'state':'unready','code':None}
            try:
                if not self._audit()['certified']:fail('READ_EVIDENCE_COVERAGE','Evidence metadata certification failed.')
            except (PlatformError,sqlite3.DatabaseError) as error:
                if isinstance(error,PlatformError) and error.code not in ('READ_EVIDENCE_INPUT','READ_EVIDENCE_UNAVAILABLE','READ_EVIDENCE_COVERAGE'):raise
                self.db.execute("UPDATE read_evidence_meta SET state='building' WHERE id=1")
                return {'state':'quarantined','code':error.code if isinstance(error,PlatformError) else 'READ_EVIDENCE_UNAVAILABLE'}
            return {'state':'verified','code':None}

    def ready_in_snapshot(self):
        if not self.db.in_transaction or self.store._transaction_token is None:return False
        try:return self._tracking_intact() and self._head()==(1,'ready',self._generation())
        except (PlatformError,sqlite3.DatabaseError):return False

    def get(self,session,scope_id,assertion_id,assertion_revision):
        revision(assertion_revision)
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            if not self.ready_in_snapshot():return None
            row=self.db.execute('SELECT '+','.join(COLUMNS)+' FROM read_evidence_payloads WHERE scope_id=? AND assertion_id=? AND assertion_revision=?',(scope_id,assertion_id,assertion_revision)).fetchone()
            return EvidenceMetadata(*row) if row else None
