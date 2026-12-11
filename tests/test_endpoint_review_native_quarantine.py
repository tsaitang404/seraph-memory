"""Native imported-note quarantine/release drives rechecks without mocked availability signals."""
import copy,hashlib,unittest
from unittest.mock import patch
from seraph_platform import PlatformStore
from seraph_platform.service import Credential,ToolService
from seraph_platform.core import digest,encode
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.interpretation_decision import template
from seraph_platform.identity_revision_batch import revise_candidates
from seraph_platform.trust import EvidenceTrust
from seraph_platform.review import KnowledgeReview
from seraph_platform.queue import JobQueue
from seraph_platform.verification import Verification
from seraph_platform.promotion import Promotion
from seraph_platform.migration_quarantine import MigrationQuarantine,source_held
from seraph_platform.historical_reconciliation import HistoricalReconciliation
import test_decision_executor as fixtures


class NativeQuarantineRecheckTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExecutorTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.store=self.f.store;self.owner=self.f.session;self.scope=self.f.scope
        self.q=MigrationQuarantine(self.store);self.review=KnowledgeReview(self.store);self.queue=JobQueue(self.store);self.promotion=Promotion(self.store)
        self.fact=self.store.db.execute('SELECT source_id FROM trilium_notes WHERE batch_id=?',(self.f.batch,)).fetchone()[0]
        self.root=self.store.db.execute('SELECT id FROM entities WHERE scope_id=?',(self.scope,)).fetchone()[0]
        endpoints=[self.store.create_entity(self.owner,self.scope,namespace='native-quarantine',external_key=key,type_key='service',name=key,
            operation_id='native-quarantine-entity:'+key)['entity_id'] for key in ('original','reviewed')]
        old=self.store.create_assertion(self.owner,self.scope,body=dict(text='Synthetic imported relationship',subject_id=self.root,predicate='uses',object_entity_id=endpoints[0]),
            source_id=self.fact,source_revision=1,operation_id='native-quarantine-assertion')
        self.aid=old['assertion_id'];body=self.store.get_assertion(self.owner,self.scope,self.aid)['body']
        with self.store.transaction():
            AssertionInterpretation(self.store)._capture_in_transaction(self.owner,self.scope,assertion_id=self.aid,assertion_revision=1,
                expected_body_fingerprint=digest(body),basis_digest='synthetic-native-import-basis',operation_id='native-import-pin')
        self.review.feedback(self.owner,self.scope,self.aid,assertion_revision=1,kind='uncertain',
            reason='Synthetic prior historical review pending',operation_id='native-pending-v1')
        body={**body,'object_entity_id':endpoints[1]}
        with self.store.transaction(read_only=True):document=template(self.store,self.owner,self.scope,self.aid,1,body,['object_entity_id'])
        self.approval=self.store.record_source(self.owner,self.scope,system='manual.endpoint-review',external_id='native-review',
            content=encode(document),operation_id='native-import-approval')
        self.trust=EvidenceTrust(self.store)
        self.trust.source_attest(self.owner,self.scope,self.approval['source_id'],source_revision=1,expected_attestation_revision=0,
            status='verified',origin_family='manual-native-review',origin_ref='synthetic://native-review',reason='Synthetic independently checked endpoints',operation_id='native-approval-verified')
        with self.store.transaction():revise_candidates(self.store,self.owner,self.scope,[dict(assertion_id=self.aid,expected_revision=1,body=body,
            endpoint_review=dict(source_id=self.approval['source_id'],source_revision=1,fields=['object_entity_id']),
            revision_operation_id='native-approved-v2',attachment_operation_prefix='native-approved-evidence:',registration_operation_id='native-approved-inheritance')],
            reason='Synthetic endpoint revision from imported evidence')
        self.promotion.policy_configure(self.owner,self.scope,values=dict(enabled=False,min_confidence=.95,min_independent_sources=1,require_structured=True),
            expected_revision=0,reason='Synthetic explicit historical acceptance',operation_id='native-promotion-disabled')
        pending=self.review.feedback(self.owner,self.scope,self.aid,assertion_revision=2,kind='uncertain',reason='Synthetic task review',operation_id='native-task-feedback')
        job=self.queue.claim(self.owner,self.scope,job_id=pending['verification_job_id'])
        Verification(self.store).report(self.owner,self.scope,job['id'],job['fencing_token'],outcome='verified',confidence=1,
            evidence=self.store.get_assertion(self.owner,self.scope,self.aid)['evidence'],reason='Synthetic task-derived imported score',apply_assessment=True)
        self.store.accept(self.owner,self.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=0,
            reason='Synthetic explicit accepted historical version',operation_id='native-accept-v2')
        independent=self.store.record_source(self.owner,self.scope,system='synthetic.independent',external_id='native-current',
            content='Independent current evidence',operation_id='native-current-source')
        self.store.revise_assertion(self.owner,self.scope,self.aid,body={**body,'text':'Synthetic independent current relationship'},
            source_id=independent['source_id'],source_revision=1,expected_revision=2,reason='Synthetic independent current L2',operation_id='native-current-v3')
        state=self.review.get(self.owner,self.scope,self.aid)
        self.review.assess(self.owner,self.scope,self.aid,assertion_revision=3,expected_review_revision=state['review_revision'],status='verified',confidence=.99,
            evidence=self.store.get_assertion(self.owner,self.scope,self.aid)['evidence'],reason='Synthetic explicit current L2 review',operation_id='native-current-score')

    def hold(self):
        return self.q.apply(self.owner,self.f.batch,self.f.report,reviewer='Synthetic owner',reason='Synthetic defer imported note',
            evidence_ref='synthetic:deferred-note',operation_id='native-quarantine-hold')

    def revoke(self):
        return self.trust.source_attest(self.owner,self.scope,self.approval['source_id'],source_revision=1,expected_attestation_revision=1,
            status='disputed',origin_family='manual-native-review',origin_ref='synthetic://native-review',reason='Synthetic endpoint approval revoked',operation_id='native-approval-revoked')

    def resolve(self,action='bind_entity',service=None,credential=None):
        held=self.q.get(self.owner,self.scope,instance_id='fixture',review_id='note:unbound')
        document=copy.deepcopy(self.f.doc)
        if action!='bind_entity':document['decisions'][0].update(action=action,target=None)
        args=dict(instance_id='fixture',review_id='note:unbound',report=self.f.report,document=document,
            expected_record_digest=held['expected_record_digest'],expected_hold_operation_id=held['expected_hold_operation_id'],
            reviewed_source_revision=held['reviewed_source_revision'],expected_head=held['expected_head'],operation_id='native-resolve:'+action)
        if service is not None:return service.call(credential,'migration_quarantine_resolve',dict(scope_id=self.scope,**args))
        return self.q.resolve(self.owner,self.scope,**args)

    def state(self,version):return self.review.get(self.owner,self.scope,self.aid,assertion_revision=version)

    def drain(self):
        results=[]
        for _ in range(100):
            result=self.promotion.run_one(self.owner,self.scope)
            if result['state']=='idle':return results
            results.extend(result['result']['endpoint_revalidation'])
        self.fail('Native quarantine worker did not settle')

    def rechecks(self):
        return self.store.db.execute("SELECT id,state FROM jobs WHERE scope_id=? AND kind='knowledge.reconcile'",(self.scope,)).fetchall()

    def test_native_hold_then_release_after_worker_recovers_historical_check(self):
        self.hold();self.revoke();self.drain();self.assertIsNone(self.state(2)['confidence']);self.assertTrue(source_held(self.store,self.scope,self.fact))
        self.assertEqual(self.rechecks(),[]);current=self.state(3);released=self.resolve();self.assertEqual(released['paused_claim_revisions'],0);self.assertFalse(source_held(self.store,self.scope,self.fact))
        results=self.drain();self.assertTrue(any(item['reason']=='HISTORICAL_RECONCILIATION' for r in results for item in r['items']))
        self.assertEqual(len(self.rechecks()),1);self.assertEqual(self.rechecks()[0]['state'],'queued')
        self.assertEqual(self.state(3),current);self.assertIsNone(self.state(2)['confidence'])

    def test_native_release_before_worker_preserves_automatic_assessment_attribution(self):
        self.hold();self.revoke();released=self.resolve()
        self.assertEqual(released['paused_claim_revisions'],1);self.assertFalse(released['automatic_processing_started'])
        self.assertEqual(self.rechecks(),[]);self.drain()
        self.assertIsNone(self.state(2)['confidence']);self.assertEqual(len(self.rechecks()),1)
        self.assertEqual(self.state(3)['status'],'verified');self.assertEqual(self.state(3)['confidence'],.99)

    def test_native_release_without_endpoint_revocation_still_schedules_separate_verification(self):
        self.hold();self.resolve();self.drain()
        self.assertFalse(source_held(self.store,self.scope,self.fact));self.assertIsNone(self.state(2)['confidence'])
        self.assertEqual(len(self.rechecks()),1);self.assertEqual(self.state(3)['confidence'],.99)
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],'accepted')

    def test_native_historical_proposal_never_restores_score_or_accepts_current_l2(self):
        self.hold();self.revoke();self.resolve();self.drain()
        job=self.queue.claim(self.owner,self.scope,job_id=self.rechecks()[0]['id'])
        api=HistoricalReconciliation(self.store);context=api.context(self.owner,self.scope,job['id']);before=self.state(3)
        result=api.report(self.owner,self.scope,job['id'],job['fencing_token'],context_digest=context['context_digest'],
            outcome='uncertain',confidence=0,citations=[],reason='Synthetic native release requires independent evidence')
        self.assertEqual(result['state'],'succeeded');self.assertEqual(self.state(3),before);self.assertIsNone(self.state(2)['confidence'])
        self.drain();self.assertEqual(len(self.rechecks()),1)

    def test_historical_disposition_keeps_source_blocked_and_does_not_schedule(self):
        self.hold();self.revoke();self.drain();self.resolve('historical');self.drain()
        self.assertTrue(source_held(self.store,self.scope,self.fact));self.assertEqual(self.rechecks(),[]);self.assertIsNone(self.state(2)['confidence'])

    def test_retract_disposition_keeps_historical_evidence_out_of_rechecks(self):
        self.hold();self.revoke();self.resolve('retract');self.drain()
        self.assertTrue(source_held(self.store,self.scope,self.fact));self.assertEqual(self.rechecks(),[])
        self.assertIsNone(self.state(2)['confidence']);self.assertEqual(self.state(3)['confidence'],.99)

    def test_native_release_preserves_existing_write_admin_permission_ceiling(self):
        self.hold();self.revoke()
        credential=Credential(hashlib.sha256(b'synthetic-write-admin-quarantine').hexdigest(),self.owner.principal_id,
            frozenset([self.scope]),self.store.clock()+60,permissions=frozenset(['read','write','admin']))
        service=ToolService(self.store,[credential])
        result=self.resolve(service=service,credential=credential)
        self.assertEqual(result['paused_claim_revisions'],1);self.assertFalse(result['knowledge_accepted'])
        self.assertEqual(self.rechecks(),[]);self.drain();self.assertEqual(len(self.rechecks()),1)

    def test_native_resolution_late_failure_rolls_back_hold_binding_and_resolution(self):
        self.hold();self.revoke()
        tables=('review_revisions','review_heads','operations','outbox','jobs','migration_review_resolutions','migration_decision_events','migration_decision_heads')
        def snapshot():return {table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in tables}
        before=snapshot();event=self.store._event
        def fail(*args,**kwargs):
            if args[4]=='migration.review_resolved':raise RuntimeError('Synthetic late resolution failure')
            return event(*args,**kwargs)
        with patch.object(self.store,'_event',side_effect=fail):
            with self.assertRaises(RuntimeError):self.resolve()
        self.assertEqual(snapshot(),before);self.assertTrue(source_held(self.store,self.scope,self.fact))
        self.resolve();self.drain();self.assertEqual(len(self.rechecks()),1)

    def test_reopened_store_can_process_native_release_event_without_rescoring(self):
        self.hold();self.revoke();self.drain();self.resolve();selected=self.state(2)
        reopened=PlatformStore(self.store.path)
        try:
            for _ in range(100):
                if Promotion(reopened).run_one(self.owner,self.scope)['state']=='idle':break
            else:self.fail('Reopened native worker did not settle')
        finally:reopened.close()
        self.assertEqual(self.state(2),selected);self.assertEqual(len(self.rechecks()),1)
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])


if __name__=='__main__':unittest.main()
