import json
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.review import KnowledgeReview
from seraph_platform.predicate_policy import PredicatePolicy
from seraph_platform.retrieval import Retrieval
from seraph_platform.promotion import Promotion
from seraph_platform.worker import PipelineWorker
from seraph_platform.service import Credential,ToolService
import test_promotion as fixtures


class PromotionConflictTests(unittest.TestCase):
    def fixture(self):
        f=fixtures.PromotionTests();f.setUp();self.addCleanup(f.doCleanups);return f
    def setUp(self):self.f=self.fixture()
    def counterpart(self,f,*,polarity='positive',other=False):
        body={**f.body,'text':'Service alternative evidence','polarity':polarity}
        if other:
            entity=f.store.create_entity(f.admin,f.scope,namespace='inventory',external_key='other-host',type_key='host',name='Other host',operation_id='other-host')
            f.trust.identity_attest(f.admin,f.scope,entity['entity_id'],entity_revision=1,expected_attestation_revision=0,status='verified',namespace='inventory',external_key='other-host',reason='Fictional identity',operation_id='other-identity')
            body['object_entity_id']=entity['entity_id']
        for i,s in enumerate((f.a,f.b)):
            result=f.store.create_assertion(f.admin,f.scope,body=body,source_id=s['source_id'],source_revision=1,operation_id='counter-'+str(i))
        return result['assertion_id']
    def single(self,f):return PredicatePolicy(f.store).configure(f.admin,f.scope,values={'predicates':{'runs_on':'single'}},expected_revision=0,reason='Explicit single host',operation_id='single-host')
    def assess(self,f,key,status='verified',expected=0):
        return KnowledgeReview(f.store).assess(f.admin,f.scope,key,assertion_revision=1,expected_review_revision=expected,status=status,confidence=.99 if status=='verified' else .1,evidence=[{'source_id':s['source_id'],'source_revision':1} for s in (f.a,f.b)],reason='Fictional review',operation_id='review-'+key+'-'+str(expected))
    def two_accepted(self,f):
        f.ready();other=self.counterpart(f,other=True);self.assess(f,other)
        self.assertEqual(f.search('Service',layer='L3')['total'],2);return other
    def test_self_is_counted_but_not_evidence_checked_as_a_counterpart(self):
        from seraph_platform.promotion_conflicts import PromotionConflicts
        f=self.f;f.ready()
        record=f.store.get_assertion(f.agent,f.scope,f.id)
        with patch.object(Retrieval,'_source_eligible',side_effect=AssertionError('Self evidence inspected')):
            report=PromotionConflicts(f.store).check(f.agent,f.scope,record)
        self.assertTrue(report['complete'])
        self.assertEqual(report['checked_counterparts'],0)
        self.counterpart(f,polarity='negative')
        report=PromotionConflicts(f.store).check(f.agent,f.scope,record)
        self.assertTrue(report['complete'])
        self.assertEqual(report['checked_counterparts'],1)
        self.assertEqual(report['conflicting_counterpart_count'],1)

    def test_self_exclusion_does_not_expand_structural_scan_budget(self):
        from seraph_platform.promotion_conflicts import PromotionConflicts
        f=self.f
        for number in range(499):
            f.store.create_assertion(f.admin,f.scope,
                body={'text':'Synthetic budget '+str(number),'subject_id':f.entities[0],
                      'predicate':'budget_value','object_value':{'type':'number','value':number}},
                source_id=f.a['source_id'],source_revision=1,operation_id='self-budget-'+str(number))
        record=f.store.get_assertion(f.agent,f.scope,f.id)
        checker=PromotionConflicts(f.store)
        report=checker.check(f.agent,f.scope,record)
        self.assertTrue(report['complete'])
        self.assertEqual(report['checked_counterparts'],499)
        f.store.create_assertion(f.admin,f.scope,
            body={'text':'Synthetic overflow','subject_id':f.entities[0],
                  'predicate':'budget_value','object_value':{'type':'number','value':499}},
            source_id=f.a['source_id'],source_revision=1,operation_id='self-budget-overflow')
        report=checker.check(f.agent,f.scope,record)
        self.assertFalse(report['complete'])
        self.assertEqual(report['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT')

    def test_structural_conflict_queues_once_and_rule_change_supersedes(self):
        from seraph_platform.verification import Verification
        f=self.f;f.ready();self.counterpart(f,other=True);self.single(f)
        before=KnowledgeReview(f.store).get(f.admin,f.scope,f.id)
        f.promotion.apply(f.admin,f.scope,f.id)
        f.promotion.apply(f.admin,f.scope,f.id)
        rows=f.store.db.execute("SELECT id FROM jobs WHERE kind='knowledge.verify' AND dedupe_key LIKE 'structural-verify:%'").fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(KnowledgeReview(f.store).get(f.admin,f.scope,f.id),before)
        context=Verification(f.store).context(f.agent,f.scope,rows[0]['id'])
        self.assertTrue(context['task_versions_current'])
        verification=Verification(f.store)
        claimed=verification.claim(f.admin,f.scope)
        proposal=verification.report(f.admin,f.scope,claimed['id'],claimed['fencing_token'],outcome='uncertain',confidence=.5,evidence=[{'source_id':f.a['source_id'],'source_revision':1}],reason='Fictional unresolved conflict')
        self.assertFalse(proposal['result']['applied'])
        self.assertTrue(verification.context(f.admin,f.scope,proposal['result']['adjudication_job_id'])['task_versions_current'])
        PredicatePolicy(f.store).configure(f.admin,f.scope,values={'predicates':{'runs_on':'multiple'}},expected_revision=1,reason='Multiple hosts permitted',operation_id='allow-many')
        self.assertFalse(Verification(f.store).context(f.agent,f.scope,rows[0]['id'])['task_versions_current'])
        self.assertIsNone(Verification(f.store).claim(f.admin,f.scope,stage='adjudicate'))
        self.assertEqual(Verification(f.store).get(f.admin,f.scope,proposal['result']['adjudication_job_id'])['state'],'superseded')
        self.assertEqual(Verification(f.store).get(f.admin,f.scope,rows[0]['id'])['state'],'succeeded')

    def test_verification_budget_is_reported_without_partial_task(self):
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        for i in range(98):
            source=f.store.record_source(f.admin,f.scope,system='synthetic-budget',external_id=str(i),content='Fictional evidence '+str(i),operation_id='budget-source-'+str(i))
            f.store.create_assertion(f.admin,f.scope,body=f.body,source_id=source['source_id'],source_revision=1,operation_id='budget-evidence-'+str(i))
        result=f.promotion.apply(f.admin,f.scope,f.id)
        self.assertEqual(result['verification']['reason'],'INPUT_VERSION_BUDGET')
        self.assertEqual(result['verification']['state'],'not_requested')
        self.assertGreater(result['verification']['observed_at_least'],result['verification']['limit'])
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE dedupe_key LIKE 'structural-verify:%'").fetchone()[0],0)
        self.assertEqual(f.search('Service',layer='L3')['total'],0)

    def test_task_diagnostic_returns_same_id_and_queue_state(self):
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        first=f.promotion.apply(f.admin,f.scope,f.id)['verification']
        self.assertEqual(first['state'],'task')
        self.assertEqual(first['job_state'],'queued')
        second=f.promotion.apply(f.admin,f.scope,f.id)['verification']
        self.assertEqual(second,first)

    def test_new_counterpart_review_invalidates_absent_head_snapshot(self):
        from seraph_platform.verification import Verification
        f=self.f;f.ready();other=self.counterpart(f,polarity='negative')
        f.promotion.apply(f.admin,f.scope,f.id)
        key=f.store.db.execute("SELECT id FROM jobs WHERE dedupe_key LIKE 'structural-verify:%'").fetchone()[0]
        self.assertTrue(Verification(f.store).context(f.admin,f.scope,key)['task_versions_current'])
        self.assess(f,other)
        self.assertFalse(Verification(f.store).context(f.admin,f.scope,key)['task_versions_current'])
        for _ in range(10):
            next_job=Verification(f.store).claim(f.admin,f.scope)
            if next_job is None:break
            self.assertNotEqual(next_job['id'],key)
        self.assertEqual(Verification(f.store).get(f.admin,f.scope,key)['state'],'superseded')

    def test_structural_job_and_dispute_roll_back_together(self):
        import sqlite3
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        before=tuple(f.store.db.execute('SELECT status,revision FROM acceptances WHERE assertion_id=?',(f.id,)).fetchone())
        f.store.db.execute("CREATE TRIGGER structural_failure BEFORE INSERT ON promotion_records BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):f.promotion.apply(f.admin,f.scope,f.id)
        self.assertEqual(tuple(f.store.db.execute('SELECT status,revision FROM acceptances WHERE assertion_id=?',(f.id,)).fetchone()),before)
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE dedupe_key LIKE 'structural-verify:%'").fetchone()[0],0)
        f.store.db.execute('DROP TRIGGER structural_failure')
        self.assertEqual(f.promotion.apply(f.admin,f.scope,f.id)['action'],'disputed')
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE dedupe_key LIKE 'structural-verify:%'").fetchone()[0],1)

    def test_structural_task_source_change_invalidates_without_rewriting_review(self):
        from seraph_platform.verification import Verification
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        f.promotion.apply(f.admin,f.scope,f.id)
        key=f.store.db.execute("SELECT id FROM jobs WHERE dedupe_key LIKE 'structural-verify:%'").fetchone()[0]
        self.assertTrue(Verification(f.store).context(f.admin,f.scope,key)['task_versions_current'])
        row=f.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(f.a['source_id'],)).fetchone()
        f.store.record_source(f.admin,f.scope,system=row['system'],external_id=row['external_id'],content='Fictional source changed',expected_revision=1,operation_id='structural-source-change')
        self.assertFalse(Verification(f.store).context(f.admin,f.scope,key)['task_versions_current'])
        self.assertIsNone(Verification(f.store).claim(f.admin,f.scope))

    def test_structural_conflict_respects_auto_verification_disabled(self):
        from seraph_platform.automation import AutomationPolicy
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        AutomationPolicy(f.store).configure(f.admin,f.scope,values={'auto_verify':False,'verify_below':.65},expected_revision=0,reason='Manual only',operation_id='disable-verify')
        f.promotion.apply(f.admin,f.scope,f.id)
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE dedupe_key LIKE 'structural-verify:%'").fetchone()[0],0)
        self.assertEqual(f.search('Service',layer='L3')['total'],0)

    def test_verification_context_exposes_current_conflict_without_mutation(self):
        from seraph_platform.verification import Verification
        f=self.f;f.ready();other=self.counterpart(f,polarity='negative')
        pending=KnowledgeReview(f.store).feedback(f.admin,f.scope,f.id,assertion_revision=1,kind='uncertain',reason='Check alternative',operation_id='context-feedback')
        before=f.store.db.total_changes
        context=Verification(f.store).context(f.agent,f.scope,pending['verification_job_id'])
        self.assertTrue(context['task_versions_current'])
        self.assertEqual(context['structural_conflicts']['conflicts'][0]['assertion_id'],other)
        self.assertTrue(context['counterpart_snapshot_complete'])
        self.assertEqual(context['counterparts'][0]['record']['assertion_id'],other)
        self.assertEqual(context['counterparts'][0]['record']['body']['polarity'],'negative')
        self.assertEqual(len(context['counterparts'][0]['record']['evidence']),2)
        self.assertFalse(context['structural_conflicts']['verified_contradiction'])
        self.assertEqual(f.store.db.total_changes,before)

    def test_report_context_binding_rejects_changed_counterevidence_outside_original_task_inputs(self):
        import hashlib
        from seraph_platform.verification import Verification
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.skills import SkillRegistry
        from seraph_platform.verification_model import instructions_for_skill,RECIPE
        from test_model_transport import configuration
        f=self.f;f.ready()
        counter=f.store.record_source(f.admin,f.scope,system='opposition',external_id='separate',content='Fictional opposition',operation_id='separate-counter-source')
        f.attest(counter,'opposition')
        f.store.create_assertion(f.admin,f.scope,body={**f.body,'text':'Fictional opposing assertion','polarity':'negative'},source_id=counter['source_id'],source_revision=1,operation_id='separate-counter-claim')
        KnowledgeReview(f.store).feedback(f.admin,f.scope,f.id,assertion_revision=1,kind='uncertain',reason='Inspect opposition',operation_id='bind-feedback')
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic metadata',operation_id='bind-model')
        api=Verification(f.store);job=api.claim(f.admin,f.scope);context=api.context(f.admin,f.scope,job['id'])
        self.assertEqual(len(context['counterparts']),1)
        skill=SkillRegistry(f.store).get(f.admin,f.scope,'memory.verify')
        provenance={'schema':'seraph.verification-model/1','model_revision':1,'recipe':RECIPE,'instructions_sha256':hashlib.sha256(instructions_for_skill(skill['manifest']).encode()).hexdigest(),'skill':{'skill_id':'memory.verify','revision':0,'content_digest':skill['content_digest']},'context_digest':context['context_digest']}
        f.store.record_source(f.admin,f.scope,system='opposition',external_id='separate',content='Changed fictional opposition',expected_revision=1,operation_id='changed-counter-source')
        self.assertTrue(api.queue._input_current(f.scope,job['kind'],job['payload'],job['input_versions']))
        self.assertNotEqual(api.context(f.admin,f.scope,job['id'])['context_digest'],context['context_digest'])
        before=f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            api.report(f.admin,f.scope,job['id'],job['fencing_token'],outcome='uncertain',confidence=.2,evidence=[{'source_id':f.a['source_id'],'source_revision':1}],reason='Old context proposal',model_provenance=provenance)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        self.assertEqual(f.store.db.total_changes,before)
        self.assertEqual(api.get(f.admin,f.scope,job['id'])['state'],'running')
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)

    def test_opposite_candidate_immediately_hides_auto_l3_without_recursion_or_writes(self):
        f=self.f;f.ready();other=self.counterpart(f,polarity='negative');before=f.store.db.total_changes
        report=f.promotion.check(f.agent,f.scope,f.id)
        self.assertIn('STRUCTURAL_CONFLICT',report['reasons']);self.assertEqual(report['structural_conflicts']['conflicts'][0]['assertion_id'],other)
        self.assertEqual(f.search('Service',layer='L3')['total'],0);self.assertEqual(f.store.db.total_changes,before)
        with self.assertRaises(PlatformError):f.store.get_accepted(f.agent,f.scope,f.id)
    def test_multiple_and_unspecified_predicates_do_not_hold_distinct_positive_targets(self):
        f=self.f;f.ready();self.counterpart(f,other=True)
        self.assertTrue(f.promotion.check(f.agent,f.scope,f.id)['ready']);self.assertEqual(f.search('Service',layer='L3')['total'],1)
    def test_automatic_disputes_cannot_choose_a_winner_by_processing_order(self):
        for reverse in (False,True):
            f=self.fixture();other=self.two_accepted(f);self.single(f)
            self.assertEqual(f.search('Service',layer='L3')['total'],0)
            keys=[f.id,other];keys.reverse() if reverse else None
            for key in keys:self.assertEqual(f.promotion.apply(f.admin,f.scope,key)['action'],'disputed')
            for key in reversed(keys):self.assertEqual(f.promotion.apply(f.admin,f.scope,key)['action'],'blocked')
            self.assertEqual(f.search('Service',layer='L3')['total'],0)
            self.assertEqual([r[0] for r in f.store.db.execute('SELECT status FROM acceptances')],['disputed','disputed'])
    def test_pending_review_does_not_erase_conflict_but_formal_rejection_can_resolve_it(self):
        f=self.f;other=self.two_accepted(f);self.single(f)
        for key in (f.id,other):f.promotion.apply(f.admin,f.scope,key)
        KnowledgeReview(f.store).feedback(f.admin,f.scope,other,assertion_revision=1,kind='uncertain',reason='Still unresolved',operation_id='uncertain')
        self.assertFalse(f.promotion.check(f.agent,f.scope,f.id)['ready'])
        head=KnowledgeReview(f.store).get(f.agent,f.scope,other)['review_revision']
        self.assess(f,other,status='rejected',expected=head)
        self.assertEqual(f.promotion.apply(f.admin,f.scope,f.id)['action'],'accepted')
        self.assertEqual(f.search('Service',layer='L3')['total'],1)
    def test_manual_acceptance_is_not_automatically_rewritten_by_structural_gate(self):
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        old=f.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(f.id,)).fetchone()[0]
        f.store.accept(f.admin,f.scope,f.id,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=old,reason='Explicit manual decision',operation_id='manual')
        review=KnowledgeReview(f.store).get(f.admin,f.scope,f.id)
        self.assertEqual(f.promotion.apply(f.admin,f.scope,f.id)['action'],'blocked')
        self.assertEqual(KnowledgeReview(f.store).get(f.admin,f.scope,f.id),review)
        self.assertEqual(f.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(f.id,)).fetchone()[0],old+1)
        before=f.store.db.total_changes
        result=f.search('Service',layer='L3');self.assertEqual(result['total'],1);self.assertTrue(result['items'][0]['requires_conflict_review']);self.assertEqual(f.store.db.total_changes,before)
    def test_private_eligibility_flags_are_not_public_tool_arguments(self):
        f=self.f;credential=Credential('0'*64,f.agent.principal_id,frozenset([f.scope]),9999999999)
        with self.assertRaises(PlatformError) as error:ToolService(f.store,[]).call(credential,'memory_search',dict(scope_id=f.scope,query='Service',_promotion_conflicts=True))
        self.assertEqual(error.exception.code,'INPUT_INVALID')
    def test_scan_failure_is_incomplete_not_conflict_free(self):
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        original=Retrieval._eligible;limited_calls=[]
        def limited(api,*a,**kw):
            if kw.get('_promotion_conflicts'):
                limited_calls.append(a[2]);raise PlatformError('PROMOTION_CONFLICT_SCAN_LIMIT','Synthetic bounded scan')
            return original(api,*a,**kw)
        with patch.object(Retrieval,'_eligible',limited):
            r=f.promotion.check(f.agent,f.scope,f.id);self.assertFalse(r['ready']);self.assertIn('CONFLICT_CHECK_INCOMPLETE',r['reasons'])
            self.assertEqual(f.search('Service',layer='L3')['total'],0)
        self.assertEqual(limited_calls,['L2','L2'])
    def test_actual_subject_scan_limit_fails_closed_even_without_declared_single_rule(self):
        f=self.f;f.ready()
        for i in range(500):
            f.store.create_assertion(f.admin,f.scope,body={'text':'Bounded fixture '+str(i),'subject_id':f.entities[0],'predicate':'many_values','object_value':{'type':'number','value':i}},source_id=f.a['source_id'],source_revision=1,operation_id='many-'+str(i))
        r=f.promotion.check(f.agent,f.scope,f.id);self.assertIn('CONFLICT_CHECK_INCOMPLETE',r['reasons']);self.assertFalse(r['structural_conflicts']['complete'])
    def test_dispatch_and_model_disabled_worker_recheck_without_network_or_new_grants(self):
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        worker=PipelineWorker(f.store)
        for _ in range(15):outcome=worker.step(f.admin,f.scope)
        self.assertEqual(outcome['reason'],'MODEL_DISABLED');self.assertIn('promotion',outcome)
        self.assertEqual(f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(f.id,)).fetchone()[0],'disputed')
        self.assertEqual(f.search('Service',layer='L3')['total'],0)
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind IN ('knowledge.extract','knowledge.embed')").fetchone()[0],0)
        with self.assertRaises(PlatformError):worker.step(f.agent,f.scope)
    def test_dispatch_failure_rolls_back_new_cursor_and_jobs(self):
        f=self.f;before=f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0]
        with patch.object(f.promotion.queue,'_enqueue',side_effect=RuntimeError('Synthetic dispatch failure')):
            with self.assertRaises(RuntimeError):f.promotion.dispatch(f.admin,f.scope)
        self.assertIsNone(f.store.db.execute("SELECT 1 FROM pipeline_cursors WHERE consumer='promotion-conflicts/v1'").fetchone())
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],before)

    def test_accepted_old_counterpart_remains_visible_to_gate_after_l2_draft_changes(self):
        f=self.f;other=self.two_accepted(f);self.single(f)
        f.store.revise_assertion(f.admin,f.scope,other,body={**f.body,'predicate':'new_draft','text':'Draft does not replace L3'},source_id=f.a['source_id'],source_revision=1,expected_revision=1,reason='Candidate-only correction',operation_id='draft')
        r=f.promotion.check(f.agent,f.scope,f.id)
        self.assertIn({'assertion_id':other,'assertion_revision':1,'reason':'different_values_explicit_single_predicate'},r['structural_conflicts']['conflicts'])
        self.assertFalse(r['ready'])
    def test_stale_challenger_evidence_cannot_keep_a_structural_hold(self):
        f=self.f;f.ready()
        source=f.store.record_source(f.admin,f.scope,system='fixture',external_id='challenger',content='Fictional challenger',operation_id='challenger-source')
        f.store.create_assertion(f.admin,f.scope,body={**f.body,'polarity':'negative'},source_id=source['source_id'],source_revision=1,operation_id='challenger')
        self.assertFalse(f.promotion.check(f.agent,f.scope,f.id)['ready'])
        f.store.record_source(f.admin,f.scope,system='fixture',external_id='challenger',content='Corrected source',expected_revision=1,operation_id='replace-challenger')
        self.assertTrue(f.promotion.check(f.agent,f.scope,f.id)['ready'])
    def test_unconfigured_model_worker_can_recheck_without_transport_calls(self):
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        class NoTransport:
            def __getattr__(self,name):raise AssertionError('No model method may be called')
        worker=PipelineWorker(f.store,transport=NoTransport())
        outcome=worker.step(f.admin,f.scope)
        self.assertEqual(outcome['reason'],'MODEL_UNCONFIGURED');self.assertIn('promotion',outcome)
    def test_readonly_dispatch_cannot_advance_cursor_or_create_jobs(self):
        f=self.f;before=f.store.db.total_changes
        with self.assertRaises(PlatformError):f.promotion.dispatch(f.agent,f.scope)
        self.assertEqual(f.store.db.total_changes,before)

    def test_admin_identity_cannot_bypass_delegated_accept_ceiling_in_model_free_worker(self):
        from seraph_platform.core import request_authority
        f=self.f;f.ready();self.counterpart(f,polarity='negative');before=f.store.db.total_changes
        with request_authority([f.scope],['read','write','work']):
            self.assertEqual(PipelineWorker(f.store).step(f.admin,f.scope),{'state':'blocked','reason':'MODEL_DISABLED'})
        self.assertEqual(f.store.db.total_changes,before)

    def test_manual_dispute_is_not_a_false_adjudication_that_clears_other_gate(self):
        f=self.f;f.ready();other=self.counterpart(f,polarity='negative')
        f.store.accept(f.admin,f.scope,other,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='disputed',reason='Unresolved manual hold',operation_id='manual-hold')
        self.assertFalse(f.promotion.check(f.agent,f.scope,f.id)['ready'])
        self.assertEqual(f.promotion.apply(f.admin,f.scope,other)['action'],'manual_hold')
        self.assess(f,other,status='rejected')
        self.assertTrue(f.promotion.check(f.agent,f.scope,f.id)['ready'])
    def test_authenticated_mcp_dispatch_and_check_use_actual_guard_and_task(self):
        import hashlib,threading
        from seraph_platform.service import local_server
        from seraph_platform.client import PlatformClient
        f=self.f;f.ready();self.counterpart(f,polarity='negative');token='synthetic-promotion-guard-token-1234567890'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),f.admin.principal_id,frozenset([f.scope]),f.store.clock()+1000)
        server=local_server(ToolService(f.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient('http://127.0.0.1:'+str(server.server_port),f.scope,'secret://fixture',lambda _:token)
            result=client.call('promotion_dispatch',{});self.assertFalse(result['model_required']);self.assertIsNotNone(result['job_id'])
            self.assertIn('STRUCTURAL_CONFLICT',client.call('promotion_check',{'assertion_id':f.id})['reasons'])
            for _ in range(15):client.call('promotion_run_one',{})
            self.assertEqual(f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(f.id,)).fetchone()[0],'disputed')
        finally:server.shutdown();thread.join(5);server.server_close()
    def test_actual_model_disabled_worker_cli_runs_only_rule_maintenance(self):
        import subprocess,sys
        from pathlib import Path
        f=self.f;f.ready();self.counterpart(f,polarity='negative')
        result=subprocess.run([sys.executable,'-B','-m','seraph_platform.worker','--database',str(f.store.path),'--principal',f.admin.principal_id,'--scope',f.scope,'--once'],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr);summary=json.loads(result.stdout)
        self.assertEqual(summary['reason'],'MODEL_DISABLED');self.assertIn('promotion',summary)
        self.assertNotIn('extraction',summary);self.assertNotIn('Fictional',result.stdout)

    def test_model_disabled_worker_validates_budget_before_any_maintenance_effect(self):
        f=self.f;f.ready();worker=PipelineWorker(f.store);before=f.store.db.total_changes
        for limit in (True,0,1001):
            with self.assertRaises(PlatformError) as error:worker.step(f.admin,f.scope,limit=limit)
            self.assertEqual(error.exception.code,'INPUT_INVALID')
        self.assertEqual(f.store.db.total_changes,before)
        with patch.object(worker.promotion,'run_one',return_value={'state':'idle'}) as run:
            worker.step(f.admin,f.scope,limit=1);run.assert_called_once_with(f.admin,f.scope,limit=1)

    def test_stored_vector_cannot_leak_auto_l3_when_conflict_arrives_during_query_embedding(self):
        from test_model_transport import configuration
        from test_vector_index import FixtureTransport
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.vectors import VectorIndex
        f=self.f;f.ready()
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic vectors only',operation_id='vector-model')
        transport=FixtureTransport();index=VectorIndex(f.store,transport=transport)
        index.build(f.admin,f.scope,f.id,expected_assertion_revision=1,expected_model_revision=1,operation_id='vector')
        self.assertEqual(index.search(f.agent,f.scope,query='Service',layer='L3')['total'],1)
        transport.hook=lambda:self.counterpart(f,polarity='negative')
        result=index.search(f.agent,f.scope,query='Service',layer='L3')
        self.assertEqual((result['total'],result['eligible']),(0,0))
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],1)

    def test_concurrent_dispatchers_commit_one_event_window_and_one_task(self):
        from concurrent.futures import ThreadPoolExecutor
        from seraph_platform import PlatformStore
        f=self.f;f.ready()
        def dispatch(_):
            store=PlatformStore(f.store.path)
            try:return Promotion(store).dispatch(f.admin,f.scope)
            finally:store.close()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(dispatch,range(2)))
        self.assertEqual(sum(r['processed']>0 for r in results),1)
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE dedupe_key LIKE 'promotion-events:%'").fetchone()[0],1)
        cursor=f.store.db.execute("SELECT last_sequence FROM pipeline_cursors WHERE consumer='promotion-conflicts/v1'").fetchone()[0]
        self.assertEqual(cursor,f.store.db.execute('SELECT max(sequence) FROM outbox WHERE scope_id=?',(f.scope,)).fetchone()[0])
