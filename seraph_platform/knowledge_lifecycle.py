"""Explicit per-assertion withdrawal; preserve audit, sources and stable identities.

This is not forgetting or deletion. Existing acceptance history is authoritative;
models, jobs and normal graph projections must respect the same current state.
"""
from .core import fail,text,digest,revision
from .privacy import credential_like

JOB_KINDS=('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')


def withdrawn(store,scope,assertion):
    return bool(store.db.execute("SELECT 1 FROM acceptances WHERE scope_id=? AND assertion_id=? AND status='retracted'",(scope,assertion)).fetchone())


def supersede_jobs(store,scope,assertion):
    # Trusted Core effect in the acceptance transaction, not a second command
    # or permission to cancel unrelated shared-source/bulk operations.
    return store.db.execute("""UPDATE jobs SET state='superseded',fencing_token=fencing_token+1,lease_until=NULL,updated_at=?
        WHERE scope_id=? AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')
        AND state IN ('queued','running','retry_wait') AND json_extract(payload_json,'$.assertion_id')=?""",(store.clock(),scope,assertion)).rowcount


def supersede_revision_jobs(store,scope,assertion,version):
    """Internal exact-version fence; unversioned direct jobs cannot prove safety."""
    if not store.db.in_transaction or store._transaction_token is None:
        fail('JOB_FENCE_CONTEXT','Fence knowledge work inside its authorized transaction.')
    revision(version)
    return store.db.execute("""UPDATE jobs SET state='superseded',fencing_token=fencing_token+1,lease_until=NULL,updated_at=?
        WHERE scope_id=? AND state IN ('queued','running','retry_wait')
        AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')
        AND json_extract(payload_json,'$.assertion_id')=?
        AND (CASE WHEN kind='knowledge.embed' THEN coalesce(json_extract(payload_json,'$.assertion_revision'),json_extract(payload_json,'$.expected_assertion_revision'))
             ELSE json_extract(payload_json,'$.assertion_revision') END = ?
          OR CASE WHEN kind='knowledge.embed' THEN coalesce(json_extract(payload_json,'$.assertion_revision'),json_extract(payload_json,'$.expected_assertion_revision'))
             ELSE json_extract(payload_json,'$.assertion_revision') END IS NULL)""",(store.clock(),scope,assertion,version)).rowcount


class KnowledgeLifecycle:
    def __init__(self,store):self.store=store
    def _state(self,session,scope,assertion):
        self.store._authorize(session,scope,'read')
        row=self.store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,assertion)).fetchone()
        if row is None:fail('NOT_FOUND','Knowledge is unavailable in this space')
        old=self.store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,assertion)).fetchone()
        return {'assertion_id':assertion,'assertion_revision':row['current_revision'],
                'accepted_revision':None if old is None else old['accepted_revision'],
                'acceptance_revision':0 if old is None else old['revision'],
                'acceptance_status':None if old is None else old['status']}
    def _plan(self,session,scope,assertion):
        self.store._authorize(session,scope,'accept');state=self._state(session,scope,assertion)
        record=self.store.get_assertion(session,scope,assertion)
        target=state['accepted_revision'] or state['assertion_revision']
        accepted=record if target==record['revision'] else self.store.get_assertion(session,scope,assertion,target)
        from .knowledge_views import KnowledgeViews
        views=KnowledgeViews(self.store)
        if views._held(scope,record) or views._held(scope,accepted):fail('MIGRATION_REVIEW_REQUIRED','Use the existing migration review workflow before changing held knowledge')
        refs=sorted({(r['source_id'],r['source_revision']) for r in record['evidence']+accepted['evidence']})
        entities=sorted({v for item in (record,accepted) for v in (item['body'].get('subject_id'),item['body'].get('object_entity_id')) if v})
        jobs=dict(self.store.db.execute("""SELECT state,count(*) FROM jobs WHERE scope_id=?
            AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')
            AND state IN ('queued','running','retry_wait') AND json_extract(payload_json,'$.assertion_id')=? GROUP BY state""",(scope,assertion)))
        maps=0
        for entity in entities:maps+=self.store.db.execute('SELECT count(*) FROM trilium_sync_maps WHERE scope_id=? AND entity_id=?',(scope,entity)).fetchone()[0]
        facts={'schema':'seraph.knowledge-withdrawal/1','scope_id':scope,**state,'target_assertion_revision':target,'evidence_refs_digest':digest(refs)}
        return {**facts,'plan_digest':digest(facts),'already_retracted':state['acceptance_status']=='retracted',
                'impact':{'known_evidence_refs':len(refs),'related_entities':len(entities),
                    'stored_vectors':self.store.db.execute('SELECT count(*) FROM assertion_vectors WHERE scope_id=? AND assertion_id=?',(scope,assertion)).fetchone()[0],
                    'active_jobs':jobs,'known_trilium_maps':maps,'coverage':'current_core_records_only',
                    'l1_context_coverage':'not_inferred_from_free_text','impact_counts_are_observations':True},
                'network_request_made':False,'source_and_history_preserved':True,'physical_deletion_performed':False}
    def preview(self,session,scope_id,*,assertion_id):
        with self.store.transaction():return self._plan(session,scope_id,assertion_id)
    def apply(self,session,scope_id,*,assertion_id,expected_assertion_revision,expected_acceptance_revision,plan_digest,reason,operation_id):
        revision(expected_assertion_revision);revision(expected_acceptance_revision,zero=True)
        reason=text(reason,'reason',2000)
        if not isinstance(operation_id,str) or operation_id!=operation_id.strip():fail('INPUT_INVALID','Operation ID must not contain surrounding whitespace')
        operation_id=text(operation_id,'operation_id')
        if not isinstance(plan_digest,str) or len(plan_digest)!=64 or credential_like(reason) or credential_like(operation_id):fail('INPUT_INVALID','Use the reviewed plan and a non-secret reason and operation ID')
        payload=dict(assertion_id=assertion_id,expected_assertion_revision=expected_assertion_revision,expected_acceptance_revision=expected_acceptance_revision,plan_digest=plan_digest,reason=reason)
        def action():
            plan=self._plan(session,scope_id,assertion_id)
            if plan['plan_digest']!=plan_digest or plan['assertion_revision']!=expected_assertion_revision or plan['acceptance_revision']!=expected_acceptance_revision:fail('REVISION_CONFLICT','Knowledge or its acceptance changed; review withdrawal again')
            if plan['already_retracted']:fail('KNOWLEDGE_ALREADY_RETRACTED','Reuse the existing withdrawal; no duplicate history')
            count=sum(plan['impact']['active_jobs'].values())
            result=self.store.accept(session,scope_id,assertion_id,assertion_revision=plan['target_assertion_revision'],expected_assertion_revision=expected_assertion_revision,expected_acceptance_revision=expected_acceptance_revision,status='retracted',reason=reason,operation_id='knowledge-withdraw:'+digest(operation_id))
            return {'acceptance':result,'derived_jobs_superseded':count,'network_request_made':False,
                'physical_deletion_performed':False,'source_and_history_preserved':True,
                'in_flight_remote_calls_cancelled':False,'agent_files_updated':False,'external_notes_updated':False,'backups_erased':False}
        with self.store.transaction():
            receipt=self.store._command(session,scope_id,'accept',operation_id,'knowledge.withdraw',payload,action)
            current=self._state(session,scope_id,assertion_id)
            return {'receipt':receipt,'current':current,'current_state_is_retracted':current['acceptance_status']=='retracted'}
