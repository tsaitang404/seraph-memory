"""Actual synthetic files plus conditional note adapter, with no external service."""
import sqlite3,unittest
from contextlib import contextmanager
from pathlib import Path
import test_profile_delivery as fixtures
from seraph_platform import PlatformError
from seraph_platform.profile_delivery import ProfileApply
from seraph_platform.config_sync import HermesFiles,DocumentSync,note_encode,note_decode,ConfigDocuments
from seraph_platform.trilium_connector import TriliumConnector,TriliumObservation
from seraph_platform.client import ClientError
from seraph_platform.queue import JobQueue

@contextmanager
def lock(path):yield

class Notes:
    def __init__(self):
        self.pages={name:[note_encode('Existing '+path),1] for name,path in [('FixtureSoul','SOUL.md'),('FixtureUser','USER.md')]};self.writes=0;self.hook=None
        self.binding_id=TriliumConnector('https://fixture.example/etapi','fixture','secret://fixture',lambda _:None).binding_id
    def observe(self,key):
        if self.hook:hook=self.hook;self.hook=None;hook()
        content,rev=self.pages[key];return TriliumObservation(key,str(rev),content,'hash',self.binding_id)
    def compare_replace(self,*,note_id,expected_blob_id,expected_content,content,before_write=None):
        if before_write:before_write()
        old,rev=self.pages[note_id]
        if old!=expected_content or str(rev)!=expected_blob_id:raise ClientError('TRILIUM_NOTE_CHANGED')
        self.pages[note_id]=[content,rev+1];self.writes+=1

class ApplyTests(unittest.TestCase):
    def setUp(self):
        fixtures.DeliveryTests.setUp(self)
        self.home=Path(self.temp.name)/'hermes';(self.home/'memories').mkdir(parents=True);self.home.chmod(0o700);(self.home/'memories').chmod(0o700)
        for path,text in [('SOUL.md','Existing SOUL.md'),('memories/USER.md','Existing USER.md')]:
            f=self.home/path;f.write_text(text);f.chmod(0o600)
        self.files_adapter=HermesFiles(self.home,lock=lock);self.notes=Notes();self.apply=ProfileApply(self.store,files=self.files_adapter,remote=self.notes);self.sync=DocumentSync(self.store,files=self.files_adapter,remote=self.notes)
    def stage(self,op='request'):
        plan=self.preview.preview(self.admin,self.scope)
        return self.preview.stage(self.admin,self.scope,preset_id=self.preset,plan_digest=plan['plan_digest'],reason='Explicit synthetic delivery',operation_id=op)
    def test_queue_stage_and_real_existing_sync_confirm_are_separate_and_replay_safe(self):
        requested=self.stage();self.assertEqual(self.stage(),requested);self.assertEqual(self.stage('duplicate-click')['job_id'],requested['job_id'])
        self.assertEqual(self.notes.writes,0);self.assertEqual((self.home/'SOUL.md').read_text(),'Existing SOUL.md')
        result=self.apply.process_one(self.admin,self.scope);self.assertEqual(result['state'],'succeeded');self.assertEqual(self.notes.writes,0)
        status=self.preview.status(self.admin,self.scope,job_id=requested['job_id']);self.assertEqual(status['phase'],'platform_staged');self.assertFalse(status['agent_load_confirmed'])
        for key in self.documents.values():
            self.sync.enqueue(self.admin,self.scope,document_id=key);self.assertEqual(self.sync.process_one(self.admin,self.scope)['state'],'succeeded')
        status=self.preview.status(self.admin,self.scope,job_id=requested['job_id']);self.assertEqual(status['phase'],'files_confirmed');self.assertEqual(status['files_confirmed'],2)
        self.assertEqual((self.home/'SOUL.md').read_text(),'Desired SOUL.md');self.assertEqual((self.home/'memories/USER.md').read_text(),'Desired USER.md')
        self.assertEqual(len(self.notes.pages),2);self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_documents').fetchone()[0],2)
        self.assertEqual(self.apply.process_one(self.admin,self.scope)['state'],'idle')
    def test_external_change_before_apply_preserves_endpoints_and_platform(self):
        self.stage();self.notes.pages['FixtureSoul']=[note_encode('External changed'),2]
        result=self.apply.process_one(self.admin,self.scope);self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'PROFILE_ENDPOINT_CHANGED')
        self.assertEqual(self.notes.writes,0);self.assertEqual(self.store.db.execute('SELECT count(*) FROM profile_binding_heads').fetchone()[0],0)
        self.assertEqual(ConfigDocuments(self.store).get(self.admin,self.scope,document_id=self.documents['SOUL.md'])['source']['content'],'Existing SOUL.md')
    def test_selection_change_during_observation_blocks_all_platform_writes(self):
        self.stage();self.notes.hook=lambda:self.profiles.select(self.admin,self.scope,preset_id=self.preset,expected_revision=1,expected_preset_revision=3,reason='New choice',operation_id='changed-selection')
        result=self.apply.process_one(self.admin,self.scope);self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'PROFILE_PLAN_STALE');self.assertEqual(self.notes.writes,0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM profile_binding_heads').fetchone()[0],0)
    def test_final_job_failure_rolls_back_both_source_updates_and_binding_receipts(self):
        self.stage();self.store.db.execute("CREATE TRIGGER reject_profile_complete BEFORE UPDATE OF state ON jobs WHEN NEW.kind='profile.apply/1' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.apply.process_one(self.admin,self.scope)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM profile_binding_revisions').fetchone()[0],0)
        for path,key in self.documents.items():self.assertEqual(ConfigDocuments(self.store).get(self.admin,self.scope,document_id=key)['source']['content'],'Existing '+path)
    def test_forged_generic_queue_job_is_not_a_trusted_profile_request(self):
        queue=JobQueue(self.store);queue._enqueue(self.scope,kind='profile.apply/1',dedupe_key='forged',payload={},input_versions=[])
        result=self.apply.process_one(self.admin,self.scope);self.assertEqual(result['error_code'],'PROFILE_REQUEST_UNTRUSTED');self.assertEqual(self.notes.writes,0)
    def test_profile_edit_after_request_supersedes_it_before_processing(self):
        request=self.stage();self.profiles.file_edit(self.admin,self.scope,file_id=self.files['SOUL.md'],content='New profile body',enabled=True,load_order=10,expected_revision=1,reason='Edited',operation_id='edit')
        self.assertEqual(self.apply.process_one(self.admin,self.scope)['state'],'idle');self.assertEqual(JobQueue(self.store).get(self.admin,self.scope,request['job_id'])['state'],'superseded')
    def test_active_user_configuration_is_not_reextracted_as_memory(self):
        self.stage();self.apply.process_one(self.admin,self.scope)
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        from seraph_platform.worker import PipelineWorker
        ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=0,reason='Fixture only',operation_id='model')
        PipelineWorker(self.store).dispatch(self.admin,self.scope,limit=1000)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM jobs WHERE kind='memory.extract'").fetchone()[0],0)

    def _deliver(self):
        request=self.stage();self.apply.process_one(self.admin,self.scope)
        for key in self.documents.values():self.sync.enqueue(self.admin,self.scope,document_id=key);self.sync.process_one(self.admin,self.scope)
        return request
    def test_confirmed_endpoint_edit_returns_to_same_profile_file_and_history(self):
        self._deliver();file_id=self.files['SOUL.md'];self.notes.pages['FixtureSoul']=[note_encode('Manual external correction'),3]
        self.sync.enqueue(self.admin,self.scope,document_id=self.documents['SOUL.md']);self.assertEqual(self.sync.process_one(self.admin,self.scope)['state'],'succeeded')
        from seraph_platform.profile_bindings import ProfileBindings
        bridge=ProfileBindings(self.store);self.assertEqual(bridge.reconcile(self.admin,self.scope,self.documents['SOUL.md'])['state'],'pulled')
        f=self.profiles.file_get(self.admin,self.scope,file_id=file_id);self.assertEqual(f['content'],'Manual external correction');self.assertEqual(f['id'],file_id)
        self.assertEqual(self.profiles.file_get(self.admin,self.scope,file_id=file_id,file_revision=1)['content'],'Desired SOUL.md')
        before=self.store.db.total_changes;bridge.reconcile(self.admin,self.scope,self.documents['SOUL.md']);self.assertEqual(self.store.db.total_changes,before)
    def test_active_profile_edit_uses_same_binding_and_native_sync(self):
        self._deliver();self.profiles.file_edit(self.admin,self.scope,file_id=self.files['SOUL.md'],content='Changed active variant',enabled=True,load_order=10,expected_revision=1,reason='Explicit edit',operation_id='active-edit')
        from seraph_platform.profile_bindings import ProfileBindings
        self.assertEqual(ProfileBindings(self.store).reconcile(self.admin,self.scope,self.documents['SOUL.md'])['state'],'profile_staged')
        self.sync.enqueue(self.admin,self.scope,document_id=self.documents['SOUL.md']);self.assertEqual(self.sync.process_one(self.admin,self.scope)['state'],'succeeded')
        self.assertEqual((self.home/'SOUL.md').read_text(),'Changed active variant');self.assertEqual(note_decode(self.notes.pages['FixtureSoul'][0]),'Changed active variant')
    def test_profile_edit_fences_an_already_queued_old_document_intent(self):
        self.stage();self.apply.process_one(self.admin,self.scope);self.sync.enqueue(self.admin,self.scope,document_id=self.documents['SOUL.md'])
        self.profiles.file_edit(self.admin,self.scope,file_id=self.files['SOUL.md'],content='New desired variant',enabled=True,load_order=10,expected_revision=1,reason='Changed before delivery',operation_id='newer')
        result=self.sync.process_one(self.admin,self.scope);self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'PROFILE_ACTIVE_CHANGED');self.assertEqual(self.notes.writes,0)
        self.assertEqual((self.home/'SOUL.md').read_text(),'Existing SOUL.md')
    def test_conflicting_profile_and_document_updates_do_not_overwrite_either(self):
        self._deliver();self.profiles.file_edit(self.admin,self.scope,file_id=self.files['SOUL.md'],content='Platform variant edit',enabled=True,load_order=10,expected_revision=1,reason='Edit',operation_id='profile-edit')
        d=ConfigDocuments(self.store).get(self.admin,self.scope,document_id=self.documents['SOUL.md'])
        ConfigDocuments(self.store).write(self.admin,self.scope,document_id=d['id'],content='Independent document edit',expected_revision=d['source']['revision'],reason='Separate',operation_id='doc-edit')
        from seraph_platform.profile_bindings import ProfileBindings
        state=ProfileBindings(self.store).reconcile(self.admin,self.scope,d['id']);self.assertTrue(state['blocked']);self.assertEqual(state['state'],'conflict')
        self.assertEqual(ConfigDocuments(self.store).get(self.admin,self.scope,document_id=d['id'])['baseline']['state'],'conflict')
        self.assertEqual(self.profiles.file_get(self.admin,self.scope,file_id=self.files['SOUL.md'])['content'],'Platform variant edit')
        self.assertEqual(ConfigDocuments(self.store).get(self.admin,self.scope,document_id=d['id'])['source']['content'],'Independent document edit')
    def test_active_user_cache_cannot_be_model_compressed_even_with_force(self):
        self._deliver()
        from seraph_platform.cache import MemoryCache
        d=ConfigDocuments(self.store).get(self.admin,self.scope,document_id=self.documents['USER.md'])
        self.assertEqual(MemoryCache(self.store).enqueue_compression(self.admin,self.scope,d['cache_id'],force=True),{'state':'blocked','reason':'PROFILE_CONFIGURATION'})

    def test_explicit_retry_reuses_terminal_request_and_preserves_attempt_history(self):
        request=self.stage();self.notes.pages['FixtureSoul']=[note_encode('Changed temporarily'),2]
        failed=self.apply.process_one(self.admin,self.scope);self.assertEqual(failed['state'],'failed')
        self.notes.pages['FixtureSoul']=[note_encode('Existing SOUL.md'),3]
        retried=self.preview.retry(self.admin,self.scope,job_id=request['job_id'],expected_fencing_token=failed['fencing_token'],reason='Endpoints restored and rechecked',operation_id='retry')
        self.assertEqual(retried['job_id'],request['job_id']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM profile_delivery_requests').fetchone()[0],1)
        done=self.apply.process_one(self.admin,self.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2)

    def test_active_variant_edit_is_prioritized_before_periodic_document_scan(self):
        self._deliver()
        from seraph_platform.plugin_worker import NativePluginWorker
        worker=NativePluginWorker(self.store,resolver=lambda _:None)
        worker._priority(self.admin,self.scope,'document',files=self.files_adapter,profile='fixture',limit=5)
        self.profiles.file_edit(self.admin,self.scope,file_id=self.files['SOUL.md'],content='Priority profile edit',enabled=True,load_order=10,expected_revision=1,reason='Fast correction',operation_id='priority-edit')
        ready=worker._priority(self.admin,self.scope,'document',files=self.files_adapter,profile='fixture',limit=5)
        self.assertIn(self.documents['SOUL.md'],ready)

    def test_real_native_worker_wires_delivery_and_bidirectional_variant_sync(self):
        from unittest.mock import patch
        from seraph_platform.plugin_worker import NativePluginWorker
        worker=NativePluginWorker(self.store,resolver=lambda _:None,files_factory=lambda _:self.files_adapter)
        request=self.stage()
        with patch('seraph_platform.plugin_worker.TriliumConnector',return_value=self.notes):
            for _ in range(3):worker.documents(self.admin,self.scope,limit=5)
            self.assertEqual(self.preview.status(self.admin,self.scope,job_id=request['job_id'])['phase'],'files_confirmed')
            self.notes.pages['FixtureSoul']=[note_encode('Native worker endpoint correction'),7]
            worker.documents(self.admin,self.scope,limit=5)
            current=self.profiles.file_get(self.admin,self.scope,file_id=self.files['SOUL.md'])
            self.assertEqual(current['content'],'Native worker endpoint correction')
            self.profiles.file_edit(self.admin,self.scope,file_id=current['id'],content='Native worker platform correction',enabled=True,load_order=10,expected_revision=current['revision'],reason='Correct once',operation_id='native-edit')
            worker.documents(self.admin,self.scope,limit=5)
        self.assertEqual((self.home/'SOUL.md').read_text(),'Native worker platform correction')
        self.assertEqual(note_decode(self.notes.pages['FixtureSoul'][0]),'Native worker platform correction')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM profile_delivery_requests').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_documents').fetchone()[0],2)

    def test_private_override_after_application_is_not_reported_as_current_context_confirmed(self):
        request=self._deliver()
        self.profiles.file_create(self.admin,self.scope,preset_id=self.preset,path='USER.md',category='user',visibility='private',content='Private override not for shared notes',enabled=True,load_order=20,operation_id='private-after-apply')
        state=self.preview.status(self.admin,self.scope,job_id=request['job_id'])
        self.assertEqual(state['phase'],'needs_review');self.assertFalse(state['agent_load_confirmed'])
        self.assertEqual(next(t for t in state['targets'] if t['path']=='USER.md')['state'],'profile_changed')
        with self.assertRaises(PlatformError):self.preview.status(self.agent,self.scope,job_id=request['job_id'])

    def test_workbench_cannot_summarize_or_extract_applied_user_configuration(self):
        self._deliver()
        from seraph_platform.processing import CacheProcessing
        d=ConfigDocuments(self.store).get(self.admin,self.scope,document_id=self.documents['USER.md']);workbench=CacheProcessing(self.store)
        h=workbench.get(self.admin,self.scope,cache_id=d['cache_id']);self.assertTrue(h['cache']['configuration_managed'])
        args=dict(cache_id=d['cache_id'],expected_revision=h['cache']['revision'],expected_processing_revision=h['bindings']['revision'],expected_model_revision=h['model_revision'])
        self.assertEqual(workbench.enqueue(self.admin,self.scope,**args,action='extract',operation_id='blocked-extract')['reason'],'PROFILE_CONFIGURATION')
        with self.assertRaises(PlatformError) as exc:workbench.manual_summary(self.admin,self.scope,**args,content='Short',reason='Not a cache',operation_id='blocked-summary')
        self.assertEqual(exc.exception.code,'PROFILE_CONFIGURATION')

    def _conflict(self):
        self.test_conflicting_profile_and_document_updates_do_not_overwrite_either()
        from seraph_platform.profile_bindings import ProfileBindings
        bridge=ProfileBindings(self.store);key=self.documents['SOUL.md']
        return bridge,bridge.conflict_preview(self.admin,self.scope,document_id=key)
    def test_atomic_conflict_choice_uses_existing_ids_and_revalidates_real_endpoints(self):
        bridge,plan=self._conflict();before=self.notes.writes
        args=dict(document_id=plan['document_id'],conflict_digest=plan['conflict_digest'],choice='profile',reason='Explicit reviewed selection',operation_id='resolve-profile')
        result=bridge.conflict_resolve(self.admin,self.scope,**args)
        self.assertEqual(bridge.conflict_resolve(self.admin,self.scope,**args),result)
        self.assertEqual(self.notes.writes,before);self.assertFalse(result['agent_load_confirmed'])
        self.assertEqual(bridge.reconcile(self.admin,self.scope,plan['document_id'])['state'],'pending')
        self.sync.enqueue(self.admin,self.scope,document_id=plan['document_id'])
        self.assertEqual(self.sync.process_one(self.admin,self.scope)['state'],'succeeded')
        self.assertEqual((self.home/'SOUL.md').read_text(),'Platform variant edit')
        self.assertEqual(self.profiles.file_get(self.admin,self.scope,file_id=plan['file_id'],file_revision=1)['content'],'Desired SOUL.md')
    def test_stale_conflict_digest_preserves_all_sides(self):
        bridge,plan=self._conflict()
        self.profiles.file_edit(self.admin,self.scope,file_id=plan['file_id'],content='Later edit',enabled=True,load_order=10,expected_revision=plan['file_revision'],reason='New revision',operation_id='later')
        with self.assertRaises(PlatformError) as caught:bridge.conflict_resolve(self.admin,self.scope,document_id=plan['document_id'],conflict_digest=plan['conflict_digest'],choice='document',reason='Stale choice',operation_id='stale')
        self.assertEqual(caught.exception.code,'REVISION_CONFLICT')
        self.assertEqual(self.profiles.file_get(self.admin,self.scope,file_id=plan['file_id'])['content'],'Later edit')
    def test_conflict_transaction_failure_rolls_back_profile_and_document(self):
        bridge,plan=self._conflict()
        self.store.db.execute("CREATE TRIGGER reject_resolution BEFORE INSERT ON profile_binding_revisions BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):bridge.conflict_resolve(self.admin,self.scope,document_id=plan['document_id'],conflict_digest=plan['conflict_digest'],choice='remote',reason='Rollback check',operation_id='rollback')
        self.assertEqual(bridge.conflict_preview(self.admin,self.scope,document_id=plan['document_id']),plan)
    def test_conflict_private_override_and_other_identity_cannot_read_or_resolve(self):
        bridge,plan=self._conflict()
        with self.assertRaises(PlatformError):bridge.conflict_preview(self.agent,self.scope,document_id=plan['document_id'])
        self.profiles.file_create(self.admin,self.scope,preset_id=self.preset,path='SOUL.md',category='identity',visibility='private',content='Private override',enabled=True,load_order=10,operation_id='private-conflict')
        with self.assertRaises(PlatformError):bridge.conflict_resolve(self.admin,self.scope,document_id=plan['document_id'],conflict_digest=plan['conflict_digest'],choice='profile',reason='Blocked private context',operation_id='private-resolve')
        self.assertEqual(ConfigDocuments(self.store).get(self.admin,self.scope,document_id=plan['document_id'])['baseline']['state'],'conflict')
    def test_endpoint_change_after_resolution_is_preserved_as_new_conflict(self):
        bridge,plan=self._conflict()
        bridge.conflict_resolve(self.admin,self.scope,document_id=plan['document_id'],conflict_digest=plan['conflict_digest'],choice='profile',reason='Choose profile',operation_id='resolve-before-new-edit')
        self.notes.pages['FixtureSoul']=[note_encode('Later external change'),19]
        self.assertEqual(self.sync.enqueue(self.admin,self.scope,document_id=plan['document_id'])['state'],'conflict')
        self.assertEqual(note_decode(self.notes.pages['FixtureSoul'][0]),'Later external change')
        self.assertEqual(bridge.conflict_preview(self.admin,self.scope,document_id=plan['document_id'])['sides']['remote'],'Later external change')
