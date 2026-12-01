import sqlite3
import unittest
from unittest.mock import patch
import test_knowledge_views as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.forgetting_requests import ForgettingRequests


class ForgettingRequestTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.api=ForgettingRequests(self.f.store)
    def preview(self):return self.api.plans.preview(self.f.owner,self.f.scope,source_id=self.f.source['source_id'])
    def record(self,review=None,operation='record',**changes):
        args=dict(review=review or self.preview(),reason='Fictional intent, not deletion',operation_id=operation,confirm_record_only=True);args.update(changes)
        return self.api.record(self.f.owner,self.f.scope,**args)
    def test_record_does_not_withdraw_or_queue_cleanup_and_current_check_stays_valid(self):
        f=self.f;f.accept();jobs=f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0]
        result=self.record();key=result['receipt']['request_id']
        current=self.api.get(f.owner,f.scope,request_id=key,include_snapshot=True,check_current=True)
        self.assertEqual(current['state'],'recorded');self.assertTrue(current['matches_current_metadata'])
        self.assertFalse(current['deletion_authorized']);self.assertFalse(current['knowledge_withdrawn'])
        self.assertEqual(f.store.get_accepted(f.owner,f.scope,f.claim)['revision'],1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],jobs)
        self.assertEqual(current['targets'],current['snapshot']['targets'])
        row=dict(f.store.db.execute('SELECT * FROM forgetting_requests WHERE id=?',(key,)).fetchone())
        self.assertNotIn('review_signature',str(row));self.assertNotIn(f.body['text'],str(row))
    def test_original_record_retry_survives_restart_expiry_and_later_cancellation(self):
        f=self.f;review=self.preview();first=self.record(review)
        key=first['receipt']['request_id'];cancel=self.api.cancel(f.owner,f.scope,request_id=key,expected_revision=1,reason='Cancel fictional intent',operation_id='cancel')
        reopened=PlatformStore(f.store.path);self.addCleanup(reopened.close)
        other=ForgettingRequests(reopened)
        replay=other.record(f.owner,f.scope,review=review,reason='Fictional intent, not deletion',operation_id='record',confirm_record_only=True)
        self.assertEqual(replay['receipt'],first['receipt']);self.assertEqual(replay['current']['state'],'cancelled')
        self.assertEqual(replay['current']['current_revision'],2)
        self.assertEqual(other.cancel(f.owner,f.scope,request_id=key,expected_revision=1,reason='Cancel fictional intent',operation_id='cancel')['receipt'],cancel['receipt'])
    def test_fresh_duplicate_overlap_is_refused_and_cancelled_target_can_be_requested_again(self):
        first=self.record();key=first['receipt']['request_id']
        with self.assertRaises(PlatformError) as error:self.record(operation='duplicate')
        self.assertEqual(error.exception.code,'FORGETTING_REQUEST_EXISTS')
        self.api.cancel(self.f.owner,self.f.scope,request_id=key,expected_revision=1,reason='No longer wanted',operation_id='cancel')
        second=self.record(operation='new-intent');self.assertNotEqual(second['receipt']['request_id'],key)
    def test_changed_or_incomplete_plan_cannot_be_recorded(self):
        review=self.preview();self.f.accept()
        with self.assertRaises(PlatformError) as e:self.record(review)
        self.assertEqual(e.exception.code,'REVISION_CONFLICT')
        self.api.plans.ASSERTION_LIMIT=0
        with self.assertRaises(PlatformError) as e:self.record(operation='incomplete')
        self.assertEqual(e.exception.code,'FORGETTING_PLAN_INCOMPLETE')
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM forgetting_requests').fetchone()[0],0)
    def test_atomic_event_failure_rolls_back_request_targets_history_and_receipt(self):
        f=self.f;review=self.preview()
        with patch.object(f.store,'_event',side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaises(RuntimeError):self.record(review)
        for table in ('forgetting_requests','forgetting_request_targets','forgetting_request_revisions','forgetting_request_heads'):
            self.assertEqual(f.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='record'").fetchone())
    def test_cancel_cas_and_immutable_history(self):
        f=self.f;key=self.record()['receipt']['request_id']
        with self.assertRaises(PlatformError):self.api.cancel(f.owner,f.scope,request_id=key,expected_revision=2,reason='Stale',operation_id='stale')
        self.api.cancel(f.owner,f.scope,request_id=key,expected_revision=1,reason='Cancel',operation_id='cancel')
        history=self.api.get(f.owner,f.scope,request_id=key)['history'];self.assertEqual([r['state'] for r in history],['recorded','cancelled'])
        with self.assertRaises(sqlite3.IntegrityError):f.store.db.execute('DELETE FROM forgetting_request_revisions WHERE request_id=?',(key,))
        with self.assertRaises(sqlite3.IntegrityError):f.store.db.execute('DELETE FROM forgetting_request_targets WHERE request_id=?',(key,))
    def test_confirm_scope_permissions_and_secret_reason_checks(self):
        with self.assertRaises(PlatformError):self.record(confirm_record_only=False)
        with self.assertRaises(PlatformError):self.record(reason='password: fictional-marker')
        with self.assertRaises(PlatformError):self.record(operation=None)
        review=self.preview()
        with self.assertRaises(PlatformError):self.api.record(self.f.agent,self.f.scope,review=review,reason='Intent',operation_id='reader',confirm_record_only=True)
        key=self.record(review)['receipt']['request_id']
        with self.assertRaises(PlatformError):self.api.get(self.f.owner,self.f.private,request_id=key)
    def test_list_is_scoped_bounded_and_recording_does_not_invalidate_other_review(self):
        f=self.f;review=self.preview();first=self.record(review)
        self.assertTrue(self.api.plans.check(f.owner,f.scope,review=review)['matches_current_metadata'])
        self.assertEqual(self.api.list(f.owner,f.scope)['items'][0]['request_id'],first['receipt']['request_id'])
        self.assertEqual(self.api.list(f.owner,f.private)['items'],[])
        for kw in ({'limit':True},{'limit':101},{'after':None}):
            with self.assertRaises(PlatformError):self.api.list(f.owner,f.scope,**kw)
    def test_later_evidence_change_is_reported_without_silent_request_state_change(self):
        key=self.record()['receipt']['request_id'];self.f.accept()
        current=self.api.get(self.f.owner,self.f.scope,request_id=key,check_current=True)
        self.assertEqual(current['state'],'recorded');self.assertFalse(current['matches_current_metadata'])

    def test_intent_events_do_not_stale_recall_or_trilium(self):
        from seraph_platform.retrieval import Retrieval
        from seraph_platform.trilium_mapping import TriliumMapping
        f=self.f;f.store.create_assertion(f.owner,f.scope,body={'text':'Host A second fictional fact'},source_id=f.source['source_id'],source_revision=1,operation_id='extra-claim')
        retrieval=Retrieval(f.store);page=retrieval.search(f.owner,f.scope,query='Host A',limit=1)
        before=TriliumMapping(f.store).snapshot(f.owner,f.scope,f.a)
        key=self.record()['receipt']['request_id'];self.api.cancel(f.owner,f.scope,request_id=key,expected_revision=1,reason='Cancel',operation_id='cancel')
        self.assertEqual(TriliumMapping(f.store).snapshot(f.owner,f.scope,f.a),before)
        self.assertEqual(retrieval.search(f.owner,f.scope,query='Host A',limit=1,cursor=page['next_cursor'])['watermark'],page['watermark'])
    def test_concurrent_overlapping_operations_create_one_intent(self):
        from concurrent.futures import ThreadPoolExecutor
        review=self.preview()
        def record(operation):
            try:return self.record(review,operation=operation)['receipt']['state']
            except PlatformError as error:return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(record,['first','second']))
        self.assertCountEqual(results,['recorded','FORGETTING_REQUEST_EXISTS'])
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM forgetting_requests').fetchone()[0],1)
    def test_cancel_event_failure_preserves_recorded_state_and_history(self):
        key=self.record()['receipt']['request_id']
        with patch.object(self.f.store,'_event',side_effect=RuntimeError('Synthetic event failure')):
            with self.assertRaises(RuntimeError):self.api.cancel(self.f.owner,self.f.scope,request_id=key,expected_revision=1,reason='Cancel',operation_id='failed-cancel')
        current=self.api.get(self.f.owner,self.f.scope,request_id=key)
        self.assertEqual(current['state'],'recorded');self.assertEqual(len(current['history']),1)

    def test_frozen_export_and_restore_preserve_intent_without_execution(self):
        from pathlib import Path
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.frozen_export import FrozenExport,DB
        from seraph_platform.frozen_restore import FrozenRestore
        f=self.f;key=self.record()['receipt']['request_id'];expected={}
        for scope in (f.scope,f.private):
            ScopeMaintenance(f.store).configure(f.owner,scope,frozen=True,expected_revision=0,reason='Fictional export',operation_id='freeze-'+scope)
            expected[scope]=1
        folder=Path(f.temp.name)/'export';target=Path(f.temp.name)/'restore'
        FrozenExport(f.store).create(f.owner,output_dir=folder,expected_maintenance_revisions=expected,export_id='intent-fixture')
        FrozenRestore().restore(bundle=folder,output_dir=target,restore_id='intent-fixture',confirm_restore=True)
        reopened=PlatformStore(target/DB);self.addCleanup(reopened.close)
        current=ForgettingRequests(reopened).get(f.owner,f.scope,request_id=key)
        self.assertEqual(current['state'],'recorded');self.assertFalse(current['deletion_authorized'])
        self.assertEqual(current['targets'],self.api.get(f.owner,f.scope,request_id=key)['targets'])
    def test_agent_schema_distinguishes_intent_confirmation_and_snapshot_options(self):
        from seraph_platform.service import ToolService
        tools={t['name']:t for t in ToolService(self.f.store,[]).descriptors()}
        schema=tools['forgetting_request_record']['inputSchema']
        self.assertEqual(schema['properties']['review']['type'],'object')
        self.assertEqual(schema['properties']['confirm_record_only']['type'],'boolean')
        for name in ('include_snapshot','check_current'):
            self.assertEqual(tools['forgetting_request_get']['inputSchema']['properties'][name]['type'],'boolean')

    def test_independent_processes_cannot_record_overlapping_intents(self):
        import subprocess,sys
        from pathlib import Path
        import seraph_platform
        module_root=Path(seraph_platform.__file__).resolve().parents[1]
        code="""import sys
sys.path.insert(0,sys.argv[1])
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.forgetting_requests import ForgettingRequests
s=PlatformStore(sys.argv[2]);owner=Session(sys.argv[3]);scope=sys.argv[4];api=ForgettingRequests(s)
review=api.plans.preview(owner,scope,source_id=sys.argv[5]);print('READY',flush=True);sys.stdin.readline()
try:api.record(owner,scope,review=review,reason='Fictional process intent',operation_id=sys.argv[6],confirm_record_only=True);print('recorded',flush=True)
except PlatformError as error:print(error.code,flush=True)
finally:s.close()
"""
        processes=[]
        try:
            for operation in ('process-first','process-second'):
                processes.append(subprocess.Popen([sys.executable,'-I','-B','-c',code,str(module_root),str(self.f.store.path),self.f.owner.principal_id,self.f.scope,self.f.source['source_id'],operation],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
            for process in processes:self.assertEqual(process.stdout.readline().strip(),'READY')
            for process in processes:process.stdin.write('go\n');process.stdin.flush()
            results=[]
            for process in processes:
                out,err=process.communicate(timeout=15);self.assertEqual(process.returncode,0,err);results.append(out.strip())
            self.assertCountEqual(results,['recorded','FORGETTING_REQUEST_EXISTS'])
            self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM forgetting_requests').fetchone()[0],1)
        finally:
            for process in processes:
                if process.poll() is None:process.kill();process.communicate()
