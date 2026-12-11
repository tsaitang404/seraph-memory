"""Privileged source/identity attestations. Independence is not inferred from UUID count."""
import json
import re
from urllib.parse import urlsplit
from .core import fail,text,revision,encode,digest
from .privacy import credential_like
from .queue import JobQueue


class EvidenceTrust:
    def __init__(self,store):
        self.store=store
        self._presence_snapshot=None
        self._presence={}

    def _scope_has_rows(self,table,scope):
        """Only absence facts, bounded to one unchanged managed read snapshot.

        A populated optional table never certifies a source: native exact-row
        lookups and all provenance checks still run. Writers and unmanaged
        transactions always use the original lookups.
        """
        if table not in ('forgetting_source_blocks','session_snapshot_parts',
                         'trilium_sync_sources','l1_archives','cache_compressions',
                         'source_attestations','legacy_fact_withdrawal_sources',
                         'legacy_fact_superseded_sources','legacy_http_revisions',
                         'migration_review_holds'):
            raise ValueError('Unknown optional lineage table.')
        snapshot=self.store._read_authority
        if snapshot is None or not snapshot.valid(self.store):
            self._presence_snapshot=None;self._presence.clear()
            return True
        if self._presence_snapshot is not snapshot:
            self._presence_snapshot=snapshot;self._presence.clear()
        key=(table,scope)
        if key not in self._presence:
            exists=self.store.db.execute('SELECT 1 FROM '+table+' WHERE scope_id=? LIMIT 1',(scope,)).fetchone() is not None
            if len(self._presence)<64:self._presence[key]=exists
            return exists
        return self._presence[key]

    def _head(self,kind,scope,key):
        table,heads,column=('source_attestations','source_attestation_heads','source_id') if kind=='source' else ('identity_attestations','identity_attestation_heads','entity_id')
        return self.store.db.execute(f'SELECT r.* FROM {heads} h JOIN {table} r ON r.{column}=h.{column} AND r.revision=h.revision WHERE h.scope_id=? AND h.{column}=?',(scope,key)).fetchone()

    def source_get(self,session,scope_id,source_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            return self._source_get_in_snapshot(scope_id,source_id)

    def _source_get_in_snapshot(self,scope_id,source_id):
        if not self.store.db.in_transaction or self.store._transaction_token is None:
            fail('INTERPRETATION_CONTEXT','Read source state in an authorized managed snapshot.')
        row=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(source_id,scope_id)).fetchone()
        if not row:fail('NOT_FOUND','Source is unavailable.')
        head=self._head('source',scope_id,source_id)
        result={'source_id':source_id,'current_source_revision':row[0],'attestation_revision':head['revision'] if head else 0,'status':'unverified'}
        if head:
            result.update(source_revision=head['source_revision'],status=head['status'] if head['source_revision']==row[0] else 'stale',origin_family=head['origin_family'],origin_ref=head['origin_ref'],parents=json.loads(head['parents_json']))
        lineage=self.lineage(scope_id,source_id,row[0])
        result['lineage']={'roots':sorted(lineage['roots']),'families':sorted(lineage['families']),'model_derived':lineage['derived'],'invalid_ancestor':lineage['invalid_ancestor']}
        return result

    def source_attest(self,session,scope_id,source_id,*,source_revision,expected_attestation_revision,status,origin_family,origin_ref,reason,operation_id,parents=None):
        revision(source_revision);revision(expected_attestation_revision,zero=True)
        if status not in ('verified','disputed','retracted'):fail('INPUT_INVALID','Unknown source attestation status.')
        origin_family=text(origin_family,'origin_family',200).casefold();origin_ref=text(origin_ref,'origin_ref',500);reason=text(reason,'reason',2000)
        if not re.fullmatch(r'[a-z0-9][a-z0-9._:/-]*',origin_family) or credential_like(origin_ref):fail('INPUT_INVALID','Use a stable non-secret origin identity.')
        if origin_ref.startswith(('https://','http://')):
            try:url=urlsplit(origin_ref)
            except ValueError:fail('INPUT_INVALID','Invalid origin reference.')
            if url.username is not None or url.password is not None or url.query or url.fragment:fail('INPUT_INVALID','Origin references must not contain credentials or authorization parameters.')
        parents=None if parents is None else json.loads(encode(parents))
        if parents is not None and (not isinstance(parents,list) or len(parents)>16):fail('INPUT_INVALID','At most 16 explicit parent sources are supported.')
        payload=dict(source_id=source_id,source_revision=source_revision,expected_attestation_revision=expected_attestation_revision,status=status,origin_family=origin_family,origin_ref=origin_ref,parents=parents,reason=reason)
        def action():
            self.store.get_source(session,scope_id,source_id,source_revision)
            current=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(source_id,scope_id)).fetchone()
            if current[0]!=source_revision:fail('REVISION_CONFLICT','Source content changed.')
            head=self._head('source',scope_id,source_id)
            if (head['revision'] if head else 0)!=expected_attestation_revision:fail('REVISION_CONFLICT','Source attestation changed.')
            effective_parents=(json.loads(head['parents_json']) if head else []) if parents is None else json.loads(encode(parents))
            seen=set()
            for parent in effective_parents:
                if not isinstance(parent,dict) or set(parent)!={'source_id','source_revision'}:fail('INPUT_INVALID','Invalid parent source reference.')
                parent['source_id']=text(parent['source_id'],'parent source ID')
                revision(parent['source_revision']);self.store.get_source(session,scope_id,parent['source_id'],parent['source_revision'])
                key=(parent['source_id'],parent['source_revision'])
                if key in seen or parent['source_id']==source_id:fail('PROVENANCE_CYCLE','Parent provenance is repeated or cyclic.')
                seen.add(key)
                if source_id in self.lineage(scope_id,*key)['visited']:fail('PROVENANCE_CYCLE','Parent provenance would create a cycle.')
            rev=expected_attestation_revision+1
            self.store.db.execute('INSERT INTO source_attestations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (source_id,scope_id,rev,source_revision,status,origin_family,origin_ref,encode(effective_parents),reason,session.principal_id,operation_id,self.store.clock()))
            self.store.db.execute('INSERT INTO source_attestation_heads VALUES (?,?,?) ON CONFLICT(source_id) DO UPDATE SET revision=excluded.revision',(source_id,scope_id,rev))
            self.lineage(scope_id,source_id,source_revision)
            self.store._event(scope_id,'source_attestation',source_id,rev,'source.attested',operation_id)
            JobQueue(self.store)._enqueue(scope_id,kind='promotion.source',dedupe_key=f'promotion-source:{source_id}:{rev}',payload={'source_id':source_id,'after':''},
                input_versions=[{'type':'source_attestation','id':source_id,'revision':rev}])
            return self.source_get(session,scope_id,source_id)
        return self.store._command(session,scope_id,'accept',operation_id,'source.attest',payload,action)

    def _identity_state(self,session,scope_id,entity_id):
        """Read attested identity state in the caller's transaction.

        Keep canonical authorization and entity/type integrity checks; callers
        that only need state do not scan the display-only external key list.
        """
        with self.store._lock:
            self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute("""SELECT e.current_revision,e.type_key AS head_type,
                r.revision AS entity_revision,t.revision AS type_revision,t.type_key AS history_type,
                a.revision AS attestation_revision,a.entity_revision AS attested_revision,a.status
                FROM entities e
                LEFT JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision
                LEFT JOIN entity_type_revisions t ON t.entity_id=e.id AND t.scope_id=e.scope_id
                  AND t.revision=(SELECT MAX(v.revision) FROM entity_type_revisions v
                    WHERE v.entity_id=e.id AND v.scope_id=e.scope_id AND v.revision<=e.current_revision)
                LEFT JOIN identity_attestation_heads h ON h.entity_id=e.id AND h.scope_id=e.scope_id
                LEFT JOIN identity_attestations a ON a.entity_id=h.entity_id AND a.revision=h.revision
                WHERE e.id=? AND e.scope_id=?""",(entity_id,scope_id)).fetchone()
            if not row:fail('NOT_FOUND','Entity is unavailable.')
            if row['entity_revision'] is None:fail('NOT_FOUND','Entity revision is unavailable.')
            if row['type_revision'] is None:fail('MAPPING_INTEGRITY','Entity type history is unavailable.')
            if row['history_type']!=row['head_type']:fail('MAPPING_INTEGRITY','Entity type head differs from its immutable history.')
            return {'entity_id':entity_id,'current_entity_revision':row['current_revision'],
                    'attestation_revision':row['attestation_revision'] or 0,
                    'status':row['status'] if row['attestation_revision'] is not None and row['attested_revision']==row['current_revision'] else 'unverified'}

    def identity_get(self,session,scope_id,entity_id):
        with self.store.transaction():
            state=self._identity_state(session,scope_id,entity_id)
            keys=[dict(row) for row in self.store.db.execute('SELECT namespace,external_key FROM entity_keys WHERE scope_id=? AND entity_id=? ORDER BY namespace,external_key',(scope_id,entity_id))]
            return {**state,'keys':keys}

    def identity_attest(self,session,scope_id,entity_id,*,entity_revision,expected_attestation_revision,status,namespace,external_key,reason,operation_id):
        revision(entity_revision);revision(expected_attestation_revision,zero=True)
        if status not in ('verified','disputed','retracted'):fail('INPUT_INVALID','Unknown identity attestation status.')
        namespace=text(namespace,'namespace');external_key=text(external_key,'external_key',500);reason=text(reason,'reason',2000)
        payload=dict(entity_id=entity_id,entity_revision=entity_revision,expected_attestation_revision=expected_attestation_revision,status=status,namespace=namespace,external_key=external_key,reason=reason)
        def action():
            entity=self.store.get_entity(session,scope_id,entity_id)
            if entity['current_revision']!=entity_revision:fail('REVISION_CONFLICT','Entity changed before identity review.')
            if not self.store.db.execute('SELECT 1 FROM entity_keys WHERE scope_id=? AND entity_id=? AND namespace=? AND external_key=?',(scope_id,entity_id,namespace,external_key)).fetchone():fail('NOT_FOUND','Verified external identity key is unavailable.')
            head=self._head('entity',scope_id,entity_id)
            if (head['revision'] if head else 0)!=expected_attestation_revision:fail('REVISION_CONFLICT','Identity review changed.')
            rev=expected_attestation_revision+1
            self.store.db.execute('INSERT INTO identity_attestations VALUES (?,?,?,?,?,?,?,?,?,?,?)',(entity_id,scope_id,rev,entity_revision,status,namespace,external_key,reason,session.principal_id,operation_id,self.store.clock()))
            self.store.db.execute('INSERT INTO identity_attestation_heads VALUES (?,?,?) ON CONFLICT(entity_id) DO UPDATE SET revision=excluded.revision',(entity_id,scope_id,rev))
            self.store._event(scope_id,'identity_attestation',entity_id,rev,'entity.identity_attested',operation_id)
            JobQueue(self.store)._enqueue(scope_id,kind='promotion.entity',dedupe_key=f'promotion-entity:{entity_id}:{rev}',payload={'entity_id':entity_id,'after':''},
                input_versions=[{'type':'identity_attestation','id':entity_id,'revision':rev}])
            return self.identity_get(session,scope_id,entity_id)
        return self.store._command(session,scope_id,'accept',operation_id,'entity.identity_attest',payload,action)

    def lineage(self,scope,source_id,source_revision,*,_head_dependencies=None,_version_dependencies=None):
        if _head_dependencies is not None and type(_head_dependencies) is not set:raise ValueError('Use a source-head dependency set.')
        if _version_dependencies is not None and type(_version_dependencies) is not set:raise ValueError('Use a source-version dependency set.')
        visited=set();active=set();memo={}
        def visit(key,depth):
            sid,ver=key
            if key in active:fail('PROVENANCE_CYCLE','Cyclic source provenance.')
            if key in memo:
                roots,derived,invalid,families=memo[key];return set(roots),derived,invalid,set(families)
            if depth>40 or len(visited)>1000:fail('PROVENANCE_LIMIT','Source provenance exceeds review limits.')
            active.add(key);visited.add(key)
            if _head_dependencies is not None:_head_dependencies.add(sid)
            if _version_dependencies is not None:_version_dependencies.add(key)
            source=self.store.db.execute('SELECT system,current_revision FROM sources WHERE id=? AND scope_id=?',(sid,scope)).fetchone()
            if not source:fail('NOT_FOUND','Provenance source is unavailable.')
            roots={sid};derived=False;families=set();invalid=source['system'] not in ('memory.l1/1','memory.archive/1') and source['current_revision']!=ver
            from .source_blocks import blocked
            invalid=invalid or (self._scope_has_rows('forgetting_source_blocks',scope) and blocked(self.store,scope,sid,ver))
            snapshot=self.store.db.execute('SELECT s.principal_id,s.external_key FROM session_snapshot_parts p JOIN session_snapshots s ON s.id=p.snapshot_id WHERE p.scope_id=? AND p.source_id=?',(scope,sid)).fetchone() if self._scope_has_rows('session_snapshot_parts',scope) else None
            if snapshot:
                roots={'agent-session:'+digest([scope,snapshot['principal_id'],snapshot['external_key']])}
            trilium=self.store.db.execute('SELECT m.instance_id,m.note_id FROM trilium_sync_sources p JOIN trilium_sync_maps m ON m.id=p.mapping_id WHERE p.scope_id=? AND p.source_id=?',(scope,sid)).fetchone() if self._scope_has_rows('trilium_sync_sources',scope) else None
            if trilium:
                roots={'trilium-note:'+digest([scope,trilium['instance_id'],trilium['note_id']])}
            archived=self.store.db.execute('SELECT source_id,source_revision FROM l1_archives WHERE archived_source_id=? AND scope_id=?',(sid,scope)).fetchone() if self._scope_has_rows('l1_archives',scope) else None
            if archived:roots,derived,invalid,families=visit((archived[0],archived[1]),depth+1)
            compressed=self.store.db.execute('SELECT c.archived_source_id FROM cache_compressions c JOIN memory_caches m ON m.id=c.cache_id AND m.scope_id=c.scope_id WHERE m.source_id=? AND c.scope_id=? AND c.to_source_revision=?',(sid,scope,ver)).fetchone() if self._scope_has_rows('cache_compressions',scope) else None
            if compressed:
                roots,_,invalid,families=visit((compressed[0],1),depth+1);derived=True
            from .cache_lineage import lookup
            restored=lookup(self.store,scope,sid,ver,_head_dependencies=_head_dependencies)
            if restored:
                roots,parent_derived,invalid,families=visit((restored['parent_source_id'],restored['parent_source_revision']),depth+1);derived=derived or parent_derived or restored.get('kind') not in ('original','append')
            if source['system']=='legacy.record/1':
                batch=self.store.db.execute('SELECT instance_id FROM import_batches WHERE scope_id=?',(scope,)).fetchone()
                if batch:roots={'legacy-instance:'+batch[0]}
            head=self.store.db.execute('SELECT parents_json,status,origin_family FROM source_attestations WHERE scope_id=? AND source_id=? AND source_revision=? ORDER BY revision DESC LIMIT 1',(scope,sid,ver)).fetchone() if self._scope_has_rows('source_attestations',scope) else None
            if head:
                families.add(head['origin_family'])
                invalid=invalid or head['status'] in ('disputed','retracted')
                for parent in json.loads(head[0]):
                    other,was_derived,parent_invalid,parent_families=visit((parent['source_id'],parent['source_revision']),depth+1)
                    roots|=other;families|=parent_families;derived=derived or was_derived;invalid=invalid or parent_invalid
            invalid=invalid or (self._scope_has_rows('legacy_fact_withdrawal_sources',scope) and bool(self.store.db.execute('SELECT 1 FROM legacy_fact_withdrawal_sources WHERE scope_id=? AND source_id=?',(scope,sid)).fetchone()))
            invalid=invalid or (self._scope_has_rows('legacy_fact_superseded_sources',scope) and bool(self.store.db.execute('SELECT 1 FROM legacy_fact_superseded_sources WHERE scope_id=? AND source_id=?',(scope,sid)).fetchone()))
            ingress=self.store.db.execute('''SELECT r.* FROM legacy_http_revisions r
                WHERE r.scope_id=? AND r.source_id=? AND r.source_revision=? ORDER BY r.revision DESC LIMIT 1''',(scope,sid,ver)).fetchone() if self._scope_has_rows('legacy_http_revisions',scope) else None
            if ingress:
                latest=self.store.db.execute('''SELECT r.source_revision FROM legacy_http_heads h JOIN legacy_http_revisions r
                    ON r.scope_id=h.scope_id AND r.instance_id=h.instance_id AND r.note_id=h.note_id AND r.revision=h.revision
                    WHERE h.scope_id=? AND h.instance_id=? AND h.note_id=?''',(scope,ingress['instance_id'],ingress['note_id'])).fetchone()
                roots={'trilium-note:'+digest([scope,ingress['instance_id'],ingress['note_id']])}
                invalid=invalid or not latest or latest['source_revision']!=ver
                if ingress['parent_source_id']:
                    _,parent_derived,parent_invalid,parent_families=visit((ingress['parent_source_id'],ingress['parent_source_revision']),depth+1)
                    derived=derived or parent_derived;invalid=invalid or parent_invalid;families|=parent_families
            from .migration_quarantine import source_held
            invalid=invalid or (self._scope_has_rows('migration_review_holds',scope) and source_held(self.store,scope,sid))
            # Labels and personal viewport geometry are UI metadata, not evidence.
            # This propagates through archives and explicit provenance parents too.
            invalid=invalid or source['system'] in ('platform.evidence-append-policy/1','platform.entity-tags/1','platform.entity-aliases/1','platform.graph-view/1','platform.cache-processing/1','platform.cache-lineage/1','platform.cache-compression-policy/1','platform.adjustment-policy/1','platform.knowledge-lock/1','platform.cache-append-spans/1','platform.reviewed-evidence-spans/1')
            active.remove(key)
            memo[key]=(frozenset(roots),derived,invalid,frozenset(families))
            return roots,derived,invalid,families
        roots,derived,invalid,families=visit((source_id,source_revision),0)
        return {'roots':roots,'derived':derived,'invalid_ancestor':invalid,'families':families,'visited':{sid for sid,_ in visited}}
