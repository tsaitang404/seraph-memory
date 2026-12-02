"""Conservative source-revision shape checks, not query-cache admission.

All other ordinary mutations and physical FTS changes reject this candidate.
Source validity, ancestor impact, time and result ordering still need rechecking.
"""
from collections import Counter
from dataclasses import dataclass,field
import hashlib,sqlite3
from .core import PlatformError,encode,text
from .read_mutation_checkpoint import OrdinaryMutationCheckpoint
from .read_fts_snapshot import FtsShadowSnapshot
from .read_source_heads import SourceHeads


@dataclass(frozen=True,slots=True)
class SourceRevisionChanges:
    revised: tuple
    revision_steps: int


@dataclass(frozen=True,slots=True)
class SourceRevisionObservation:
    mutations: OrdinaryMutationCheckpoint = field(repr=False)
    postings: FtsShadowSnapshot = field(repr=False)
    heads: SourceHeads = field(repr=False)
    outbox_high: int
    operations_high: int

    @classmethod
    def capture(cls,store,session,scope_id,*,max_history_rows=200000):
        if type(max_history_rows) is not int or not 1<=max_history_rows<=1000000:raise ValueError('Use a bounded source-history budget.')
        mutations=OrdinaryMutationCheckpoint.capture(store,session,scope_id)
        if mutations is None:return None
        postings=FtsShadowSnapshot.capture(store,session,scope_id);heads=SourceHeads.capture(store,session,scope_id)
        if postings is None or heads is None:return None
        if not postings.version.matches_prior(mutations.version) or not heads.version.matches_prior(mutations.version):return None
        if sum(revision for _,revision,_ in heads.rows)>max_history_rows:return None
        try:
            # A complete integer prefix rules out pre-existing unused future
            # revisions or missing rows later filled without a head change.
            for source,revision,_ in heads.rows:
                cursor=store.db.execute('SELECT revision FROM source_revisions WHERE source_id=? AND scope_id=? ORDER BY revision LIMIT ?',
                                        (source,scope_id,revision+1))
                next_revision=1
                try:
                    for row in cursor:
                        if type(row[0]) is not int or row[0]!=next_revision or row[0]>revision:return None
                        next_revision+=1
                finally:cursor.close()
                if next_revision!=revision+1:return None
            outbox=store.db.execute('SELECT coalesce(max(sequence),0) FROM outbox').fetchone()[0]
            operations=store.db.execute('SELECT coalesce(max(rowid),0) FROM operations').fetchone()[0]
            return cls(mutations,postings,heads,outbox,operations)
        except sqlite3.DatabaseError:return None

    def changes_since(self,prior,session,*,max_revisions=128,max_payload_bytes=1024*1024):
        if (type(max_revisions) is not int or not 1<=max_revisions<=4096
            or type(max_payload_bytes) is not int or not 512<=max_payload_bytes<=16*1024*1024):raise ValueError('Use bounded source revision checks.')
        if type(prior) is not SourceRevisionObservation:return None
        interval=self.mutations.since(prior.mutations,session)
        if interval is None or not self.postings.matches_prior(prior.postings,session):return None
        try:changes=self.heads.changes_from(prior.heads,session)
        except ValueError:return None
        if changes.added or changes.removed or changes.identity_changed:return None
        if any(not 0<before<after for _,before,after in changes.revised):return None
        steps=sum(after-before for _,before,after in changes.revised)
        if steps>max_revisions or self.outbox_high<prior.outbox_high or self.operations_high<prior.operations_high:return None
        if not interval.events:
            if steps or self.outbox_high!=prior.outbox_high or self.operations_high!=prior.operations_high:return None
            return SourceRevisionChanges((),0)
        expected=Counter({('sources','UPDATE'):steps,('source_revisions','INSERT'):steps,('outbox','INSERT'):steps,('operations','INSERT'):steps})
        if not steps or Counter((table,operation) for _,table,operation in interval.events)!=expected:return None
        store=self.mutations.version.store;scope=self.mutations.scope_id
        try:
            events=store.db.execute('SELECT scope_id,aggregate_type,aggregate_id,aggregate_revision,event_type,CASE WHEN length(CAST(operation_id AS BLOB))<=800 THEN operation_id END FROM outbox WHERE sequence>? AND sequence<=? ORDER BY sequence LIMIT ?',
                                    (prior.outbox_high,self.outbox_high,steps+1)).fetchall()
            wanted={(source,revision) for source,before,after in changes.revised for revision in range(before+1,after+1)}
            operations={}
            if len(events)!=steps:return None
            for event_scope,kind,source,revision,event,operation in events:
                if event_scope!=scope or kind!='source' or event!='source.recorded' or type(revision) is not int or (source,revision) not in wanted or type(operation) is not str:return None
                if (source,revision) in operations:return None
                operations[(source,revision)]=operation
            if set(operations)!=wanted:return None
            workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
            receipts={};cost=0
            for source,before,after in changes.revised:
                header=store.db.execute('SELECT system,external_id FROM sources WHERE id=? AND scope_id=?',(source,scope)).fetchone()
                if header is None:return None
                if text(header[0],'source system')!=header[0] or text(header[1],'external identity',500)!=header[1]:return None
                cursor=store.db.execute('SELECT revision,CASE WHEN length(CAST(external_revision AS BLOB))<=800 THEN external_revision END,CASE WHEN length(CAST(content AS BLOB))<=? THEN content END,CASE WHEN length(CAST(content_hash AS BLOB))=64 THEN content_hash END,CASE WHEN length(CAST(observed_at AS BLOB))<=400 THEN observed_at END,CASE WHEN length(CAST(operation_id AS BLOB))<=800 THEN operation_id END FROM source_revisions WHERE source_id=? AND scope_id=? AND revision>? AND revision<=? AND (external_revision IS NULL OR length(CAST(external_revision AS BLOB))<=800) AND (observed_at IS NULL OR length(CAST(observed_at AS BLOB))<=400) ORDER BY revision',
                                        (min(500000,max_payload_bytes),source,scope,before,after))
                try:
                    for revision,external,content,content_hash,observed,operation in cursor:
                        if type(content) is not str or operation!=operations.get((source,revision)) or hashlib.sha256(content.encode()).hexdigest()!=content_hash:return None
                        if external is not None and text(external,'external revision')!=external:return None
                        store._time(observed)
                        payload=dict(system=header[0],external_id=header[1],content=content,expected_revision=revision-1,external_revision=external,observed_at=observed)
                        encoded=encode({'kind':'source.record','scope_id':scope,'payload':payload}).encode()
                        result=encode({'source_id':source,'revision':revision})
                        cost+=len(encoded)+len(result.encode())
                        if cost>max_payload_bytes:return None
                        fingerprint=hashlib.sha256(encoded).hexdigest()
                        if fingerprint in receipts:return None
                        receipts[fingerprint]=(operation,result)
                finally:cursor.close()
            if len(receipts)!=steps:return None
            count=store.db.execute('SELECT count(*) FROM operations WHERE rowid>? AND rowid<=?',(prior.operations_high,self.operations_high)).fetchone()[0]
            if count!=steps:return None
            rows=store.db.execute('SELECT input_digest,operation_id,CASE WHEN length(CAST(result_json AS BLOB))<=65536 THEN result_json END FROM operations WHERE rowid>? AND rowid<=? AND workspace_id=? AND input_digest IN ('+','.join('?' for _ in receipts)+')',
                                  (prior.operations_high,self.operations_high,workspace,*receipts)).fetchall()
            if len(rows)!=steps or len({row[0] for row in rows})!=steps:return None
            if any(receipts.get(fingerprint)!=(operation,result) for fingerprint,operation,result in rows):return None
            return SourceRevisionChanges(changes.revised,steps)
        except (sqlite3.DatabaseError,PlatformError,ValueError,TypeError,KeyError):return None
