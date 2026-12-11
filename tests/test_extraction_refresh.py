"""Persistent paged refresh has no model calls or implicit endpoint reapproval."""
import unittest
from unittest.mock import patch
import test_extraction_alias_binding as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.extraction_refresh import ExtractionRefresh, KIND
from seraph_platform.extraction_aliases import LEGACY
from seraph_platform.worker import PipelineWorker


class ExtractionRefreshTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ExtractionAliasBindingTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=ExtractionRefresh(self.f.store,transport=self.h.api.transport)
    def change(self):self.h.aliases(['Host B'])
    def run_scan(self,**kw):self.api.dispatch(self.f.agent,self.f.scope);return self.api.scan_one(self.f.agent,self.f.scope,**kw)
    def extraction_jobs(self):return [dict(r) for r in self.f.store.db.execute("SELECT id,state,fencing_token FROM jobs WHERE kind='knowledge.extract' ORDER BY id")]
    def test_stale_job_refreshes_once_and_actual_new_extraction_runs(self):
        original=self.h.enqueue();self.change();scan=self.run_scan();self.assertEqual(scan['state'],'succeeded');item=scan['result']['items'][0];self.assertEqual(item['state'],'scheduled');self.assertNotEqual(item['job_id'],original['id']);self.assertEqual(self.h.calls,[])
        self.assertEqual(self.h.process()['state'],'succeeded');self.assertEqual(len(self.h.calls),1)
        for _ in range(4):self.run_scan()
        self.assertEqual(len(self.extraction_jobs()),2);self.assertEqual(self.h.process(),dict(state='idle'));self.assertEqual(len(self.h.calls),1)
    def test_current_pending_job_is_not_replaced(self):
        original=self.h.enqueue();scan=self.run_scan();self.assertEqual(scan['result']['items'],[dict(original_job_id=original['id'],state='current')]);self.assertEqual(len(self.extraction_jobs()),1)
    def test_running_stale_job_is_fenced_and_cannot_commit_late(self):
        original=self.h.enqueue();claim=self.h.api.queue.claim(self.f.agent,self.f.scope,kinds=['knowledge.extract']);self.change();scan=self.run_scan();self.assertEqual(scan['result']['items'][0]['state'],'scheduled')
        row=self.f.store.db.execute('SELECT state,fencing_token FROM jobs WHERE id=?',(original['id'],)).fetchone();self.assertEqual(row['state'],'superseded');self.assertGreater(row['fencing_token'],claim['fencing_token'])
        with self.assertRaises(PlatformError) as error:self.h.api.queue.complete(self.f.agent,self.f.scope,original['id'],claim['fencing_token'],result=dict(fake='late'))
        self.assertEqual(error.exception.code,'STALE_LEASE');self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)
    def test_explicit_entity_revision_change_is_held_not_reauthorized(self):
        self.h.enqueue(entity_ids=[self.h.entity]);self.f.store.revise_entity(self.f.admin,self.f.scope,self.h.entity,name='Changed identity baseline',description='',expected_revision=1,reason='Manual revision',operation_id='refresh-entity-change');self.change()
        scan=self.run_scan();self.assertEqual(scan['result']['items'][0]['reason'],'ENTITY_BASELINE_CHANGED');self.assertEqual(len(self.extraction_jobs()),1)
    def test_source_revision_change_is_held_without_copying_new_content(self):
        self.h.enqueue();source=self.h.h.source;self.f.store.record_source(self.f.agent,self.f.scope,system='fixture',external_id='source-1',content='Changed content',expected_revision=1,operation_id='refresh-source-change');self.change()
        scan=self.run_scan();self.assertEqual(scan['result']['items'][0]['reason'],'SOURCE_BASELINE_CHANGED');self.assertEqual(len(self.extraction_jobs()),1)
    def test_succeeded_failed_and_cancelled_are_never_automatically_retried(self):
        original=self.h.enqueue();self.h.process()
        failed_source=self.f.source(external_id='refresh-failed',content='Host A runs a service.');failed=self.h.enqueue(source_id=failed_source['source_id']);claim=self.h.api.queue.claim(self.f.agent,self.f.scope,kinds=['knowledge.extract'],job_id=failed['id']);self.h.api.queue.retry(self.f.agent,self.f.scope,failed['id'],claim['fencing_token'],error_code='INPUT_INVALID',retryable=False)
        cancelled_source=self.f.source(external_id='refresh-cancelled',content='Host A runs a service.');cancelled=self.h.enqueue(source_id=cancelled_source['source_id']);self.h.api.queue.cancel(self.f.agent,self.f.scope,cancelled['id'])
        self.change();scan=self.run_scan();self.assertEqual(scan['result']['processed'],0);self.assertEqual(len(self.extraction_jobs()),3)
    def test_paged_root_reuses_pending_chain_and_excludes_fresh_children(self):
        for index in range(4):
            source=self.f.source(external_id='refresh-page-'+str(index),content='Host A runs a service.');self.h.enqueue(source_id=source['source_id'])
        self.change();root=self.api.dispatch(self.f.agent,self.f.scope);first=self.api.scan_one(self.f.agent,self.f.scope,limit=2);self.assertEqual(first['result']['processed'],2);following=first['result']['next_job_id'];self.assertIsNotNone(following)
        self.assertEqual(self.api.dispatch(self.f.agent,self.f.scope)['job_id'],following);second=self.api.scan_one(self.f.agent,self.f.scope,limit=2);self.assertEqual(second['result']['processed'],2);self.assertIsNone(second['result']['next_job_id']);self.assertEqual(len(self.extraction_jobs()),8);self.assertEqual(self.h.calls,[])
    def test_runtime_error_rolls_back_fresh_jobs_and_old_fences_before_retry(self):
        old=self.h.enqueue();self.change();root=self.api.dispatch(self.f.agent,self.f.scope);native=self.api.extraction.enqueue
        def interrupted(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic refresh interruption')
        before=self.extraction_jobs()
        with patch.object(self.api.extraction,'enqueue',side_effect=interrupted):result=self.api.scan_one(self.f.agent,self.f.scope)
        self.assertEqual(result['state'],'retry_wait');self.assertEqual(result['error_code'],'EXTRACTION_REFRESH_ERROR');self.assertEqual(self.extraction_jobs(),before)
        self.f.clock.now+=5;done=self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(done['id'],root['job_id']);self.assertEqual(done['state'],'succeeded');self.assertEqual(len(self.extraction_jobs()),2)
    def test_expired_scan_lease_rolls_back_child_and_fence(self):
        self.h.enqueue();self.change();self.api.dispatch(self.f.agent,self.f.scope);native=self.api.extraction.enqueue;before=self.extraction_jobs()
        def expired(*a,**kw):value=native(*a,**kw);self.f.clock.now+=601;return value
        with patch.object(self.api.extraction,'enqueue',side_effect=expired),self.assertRaises(PlatformError):self.api.scan_one(self.f.agent,self.f.scope)
        self.assertEqual(self.extraction_jobs(),before)
    def test_ambiguous_postcommit_error_observes_saved_page_without_retrying_effects(self):
        self.h.enqueue();self.change();self.api.dispatch(self.f.agent,self.f.scope);native=self.api.queue.complete
        def ambiguous(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic response interruption after commit')
        with patch.object(self.api.queue,'complete',side_effect=ambiguous):result=self.api.scan_one(self.f.agent,self.f.scope)
        self.assertEqual(result['state'],'succeeded');self.assertEqual(len(self.extraction_jobs()),2);self.assertEqual(result['attempts'],1)
    def test_existing_terminal_target_is_not_restarted_or_reported_as_pending(self):
        self.h.enqueue();self.change();first=self.run_scan();fresh=first['result']['items'][0]['job_id'];self.h.api.queue.cancel(self.f.agent,self.f.scope,fresh)
        again=self.run_scan();item=again['result']['items'][0];self.assertEqual(item['state'],'existing');self.assertEqual(item['job_state'],'cancelled');self.assertEqual(len(self.extraction_jobs()),2)
    def test_alias_change_mid_scan_rolls_back_page_and_supersedes_root(self):
        self.h.enqueue();self.change();self.api.dispatch(self.f.agent,self.f.scope);native=self.api.extraction.enqueue;before=self.extraction_jobs()
        def changed(*a,**kw):value=native(*a,**kw);self.h.aliases(['Host C'],2);return value
        with patch.object(self.api.extraction,'enqueue',side_effect=changed):result=self.api.scan_one(self.f.agent,self.f.scope)
        self.assertEqual(result['state'],'failed');self.assertEqual(self.extraction_jobs(),before)
    def test_default_worker_refreshes_preexisting_stale_task_before_model(self):
        self.h.enqueue();self.change();base=self.h.api.transport
        class Transport:
            def language(self,*a,**kw):return base.language(*a,**kw)
            def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
        result=PipelineWorker(self.f.store,transport=Transport(),refresh_resident_summary=False).step(self.f.agent,self.f.scope)
        self.assertEqual(result['extraction_refresh']['state'],'succeeded');self.assertEqual(result['extraction']['state'],'succeeded');self.assertEqual(len(self.h.calls),1);self.assertEqual(self.h.calls[0]['weak_entity_candidates']['items'],[])
    def test_legacy_native_shape_can_refresh_but_unbound_generic_job_is_held(self):
        current=self.h.enqueue();payload={k:v for k,v in current['payload'].items() if k!='alias_context'};payload['recipe']=LEGACY;refs=current['input_versions'][:2]
        self.h.api.queue.enqueue(self.f.agent,self.f.scope,kind='knowledge.extract',dedupe_key='extract:'+digest([payload,refs]),payload=payload,input_versions=refs)
        scan=self.run_scan();self.assertEqual(len(self.extraction_jobs()),2);self.assertTrue(any(i['state']=='scheduled' for i in scan['result']['items']))
    def test_arbitrary_queue_dedupe_cannot_claim_native_extraction_origin(self):
        current=self.h.enqueue();self.h.api.queue.enqueue(self.f.agent,self.f.scope,kind='knowledge.extract',dedupe_key='arbitrary-job',payload=current['payload'],input_versions=current['input_versions']);self.change();scan=self.run_scan()
        self.assertTrue(any(i.get('reason')=='NATIVE_TASK_BINDING_REQUIRED' for i in scan['result']['items']));self.assertEqual(len(self.extraction_jobs()),3)
    def test_redirected_explicit_entity_requires_review_even_if_revision_is_unchanged(self):
        from seraph_platform.entity_redirects import EntityRedirects
        self.h.enqueue(entity_ids=[self.h.entity]);other=self.f.entity(external_key='refresh-redirect-target')['entity_id']
        with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.h.entity,target_id=other,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic redirect boundary',operation_id='refresh-redirect')
        self.change();scan=self.run_scan();self.assertEqual(scan['result']['items'][0]['reason'],'ENTITY_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(self.extraction_jobs()),1)
    def test_stop_allows_automatic_refresh_without_reading_old_hint_back_to_caller(self):
        from test_usable_alias_inventory import UsableAliasInventoryTests
        old=self.h.enqueue();UsableAliasInventoryTests.stop(self,self.h.entity);scan=self.run_scan();self.assertEqual(scan['result']['items'][0]['state'],'scheduled');self.assertNotIn('Host A',str(scan['result']))
        self.assertEqual(self.h.process()['state'],'succeeded');self.assertEqual(self.h.calls[0]['weak_entity_candidates']['items'],[])
    def test_read_only_and_scope_limits_are_enforced(self):
        self.h.enqueue()
        with self.assertRaises(PlatformError):self.api.dispatch(self.f.agent,self.f.private)
        for limit in (True,0,26):
            with self.assertRaises(PlatformError):self.api.scan_one(self.f.agent,self.f.scope,limit=limit)
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=list(self.f.store.db.iterdump())
        with self.assertRaises(PlatformError):self.api.dispatch(self.f.agent,self.f.scope)
        self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_empty_dispatch_and_idle_scan_are_typed_metadata_without_task_creation(self):
        from seraph_platform.tool_outputs import validate
        before=list(self.f.store.db.iterdump());dispatch=self.api.dispatch_status(self.f.agent,self.f.scope);status=self.api.run_one(self.f.agent,self.f.scope)
        self.assertEqual(dispatch['state'],'idle');self.assertEqual(status['state'],'idle');validate('extraction_refresh_dispatch',dispatch,arguments=dict(scope_id=self.f.scope));validate('extraction_refresh_run_one',status,arguments=dict(scope_id=self.f.scope))
        with self.assertRaises(PlatformError):validate('extraction_refresh_get',status,arguments=dict(scope_id=self.f.scope,job_id='missing-task'))
        self.assertEqual(list(self.f.store.db.iterdump()),before)
