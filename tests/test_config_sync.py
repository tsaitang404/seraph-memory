import json,os,tempfile,unittest
from pathlib import Path
from contextlib import contextmanager
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.plugins import PluginRegistry
from seraph_platform.config_sync import ConfigDocuments,DocumentSync,HermesFiles,note_encode,note_decode
from seraph_platform.trilium_connector import TriliumConnector,TriliumObservation
from seraph_platform.client import ClientError
from seraph_platform.queue import JobQueue


class Remote:
    def __init__(self):
        self.content='Initial profile.';self.version=1;self.writes=0;self.drop=False;self.hook=None
        self.binding_id=TriliumConnector('http://127.0.0.1:9/custom/seraph-memory','fixture','secret://trilium/fixture',lambda _:None).binding_id
    def observe(self,note):return TriliumObservation(note,str(self.version),self.content,'hash',self.binding_id)
    def compare_replace(self,*,note_id,expected_blob_id,expected_content,content,before_write=None):
        if self.hook:self.hook()
        if before_write:before_write()
        if self.content!=expected_content or str(self.version)!=expected_blob_id:raise ClientError('TRILIUM_NOTE_CHANGED')
        self.content=content;self.version+=1;self.writes+=1
        if self.drop:self.drop=False;raise ClientError('TRILIUM_TRANSPORT_ERROR')


@contextmanager
def lock(path):yield


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.root.chmod(0o700)
        self.now=[1000.];self.store=PlatformStore(self.root/'platform.db',clock=lambda:self.now[0]);self.addCleanup(lambda:self.store.close())
        self.admin=Session(self.store.bootstrap('Fixture','Owner')['principal_id']);self.scope=self.store.create_scope(self.admin,'shared')
        self.home=self.root/'hermes';self.home.mkdir(mode=0o700);self.file=self.home/'SOUL.md';self.file.write_text('Initial profile.');self.file.chmod(0o600)
        self.registry=PluginRegistry(self.store)
        for plugin,grants,config in [('hermes',['files.read','files.write'],{'home':str(self.home),'profile_id':'fixture'}),('trilium',['notes.read','notes.write','graph.sync'],dict(instance_id='fixture',endpoint='http://127.0.0.1:9/custom/seraph-memory',credential_ref='secret://trilium/fixture'))]:
            self.registry.configure(self.admin,self.scope,plugin_id=plugin,enabled=True,grants=grants,config=config,expected_revision=0,reason='Fixture',operation_id='configure-'+plugin)
        self.files=HermesFiles(self.home,lock=lock);self.remote=Remote();self.docs=ConfigDocuments(self.store);self.sync=DocumentSync(self.store,files=self.files,remote=self.remote)
        self.binding=self.docs.bind(self.admin,self.scope,profile_id='fixture',relative_path='SOUL.md',note_id='fixtureNote',local_content=self.file.read_text(),remote_content=self.remote.content,remote_blob_id='1',reason='Reuse existing note',operation_id='bind')
        self.key=self.binding['document_id']
    def stage(self):return self.sync.enqueue(self.admin,self.scope,document_id=self.key)
    def run_one(self):return self.sync.process_one(self.admin,self.scope)
    def test_queue_claim_filters_document_jobs_by_instance(self):
        queue=JobQueue(self.store)
        queue.enqueue(self.admin,self.scope,kind='plugin.document.sync/1',dedupe_key='queue-a',payload={'attempt_id':'a','instance_id':'instance-a'})
        queue.enqueue(self.admin,self.scope,kind='plugin.document.sync/1',dedupe_key='queue-b',payload={'attempt_id':'b','instance_id':'instance-b'})
        claimed=queue.claim(self.admin,self.scope,kinds=['plugin.document.sync/1'],instance_id='instance-b')
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed['payload']['attempt_id'],'b')
        claimed=queue.claim(self.admin,self.scope,kinds=['plugin.document.sync/1'],instance_id='instance-a')
        self.assertIsNotNone(claimed)
        assert claimed is not None
        self.assertEqual(claimed['payload']['attempt_id'],'a')

    def test_push_pull_and_platform_edits_share_one_document(self):
        self.file.write_text('Changed in Hermes.');job=self.stage();self.assertEqual(self.stage()['id'],job['id'])
        self.assertEqual(self.run_one()['state'],'succeeded');self.assertEqual(note_decode(self.remote.content),self.file.read_text())
        self.remote.content=note_encode('Changed in Trilium.');self.remote.version+=1;self.stage();self.assertEqual(self.run_one()['state'],'succeeded');self.assertEqual(self.file.read_text(),'Changed in Trilium.')
        d=self.docs.get(self.admin,self.scope,document_id=self.key)
        self.docs.write(self.admin,self.scope,document_id=self.key,content='Changed on platform.',expected_revision=d['source']['revision'],reason='Edit',operation_id='edit')
        self.stage();self.assertEqual(self.run_one()['state'],'succeeded');self.assertEqual(self.file.read_text(),'Changed on platform.');self.assertEqual(note_decode(self.remote.content),self.file.read_text())
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_documents').fetchone()[0],1)
    def test_conflicting_endpoints_preserve_all_versions_and_do_not_write(self):
        self.file.write_text('Local edit.');self.remote.content='Remote edit.';self.remote.version+=1
        self.assertEqual(self.stage()['state'],'conflict');self.assertEqual(self.remote.writes,0)
        d=self.docs.get(self.admin,self.scope,document_id=self.key)
        self.assertEqual(d['baseline']['local_content'],'Local edit.');self.assertEqual(d['baseline']['remote_content'],'Remote edit.');self.assertEqual(d['source']['content'],'Initial profile.')
    def test_lost_response_recovers_exact_intent_without_second_remote_write(self):
        self.file.write_text('Lost response target.');self.stage();self.remote.drop=True
        self.assertEqual(self.run_one()['state'],'retry_wait');self.assertEqual(self.remote.writes,1)
        self.now[0]+=100;self.assertEqual(self.run_one()['state'],'succeeded');self.assertEqual(self.remote.writes,1)
    def test_endpoint_changed_after_plan_is_never_overwritten(self):
        self.file.write_text('Wanted local.');self.stage();self.remote.content='Concurrent remote.';self.remote.version+=1
        self.assertEqual(self.run_one()['state'],'failed');self.assertEqual(self.remote.content,'Concurrent remote.');self.assertEqual(self.remote.writes,0)
    def test_plugin_revocation_is_checked_immediately_before_remote_write(self):
        self.file.write_text('Pending write.');self.stage()
        def revoke():
            p=self.registry.get(self.admin,self.scope,plugin_id='hermes')
            self.registry.configure(self.admin,self.scope,plugin_id='hermes',enabled=False,grants=p['grants'],config=p['config'],expected_revision=p['revision'],reason='Stop',operation_id='stop')
        self.remote.hook=revoke
        self.assertEqual(self.run_one()['state'],'failed');self.assertEqual(self.remote.writes,0)
    def test_duplicate_binding_secret_and_unsafe_paths_are_rejected(self):
        for relative in ('../SOUL.md','.env','skills/../x/SKILL.md',''):
            with self.assertRaises(PlatformError):self.files.path(relative)
        link=self.home/'skills';link.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(PlatformError):self.files.path('skills/a/SKILL.md')
        with self.assertRaises(PlatformError):note_encode('password=fixture-secret')
        with self.assertRaises(PlatformError):self.docs.bind(self.admin,self.scope,profile_id='fixture',relative_path='SOUL.md',note_id='otherNote',local_content='Initial profile.',remote_content='Initial profile.',remote_blob_id='1',reason='Duplicate',operation_id='duplicate')
    def test_rich_text_is_not_silently_flattened_and_unicode_crlf_roundtrip(self):
        value='中文\r\n  second line & <tag>\t\n';self.assertEqual(note_decode(note_encode(value)),value)
        with self.assertRaises(PlatformError):note_decode('<p>Manual formatted note</p>')
    def test_reopen_and_old_configuration_revision_block_delivery(self):
        self.file.write_text('Pending target.');self.stage();self.store.close();self.store=PlatformStore(self.root/'platform.db',clock=lambda:self.now[0]);self.registry=PluginRegistry(self.store);self.sync=DocumentSync(self.store,files=self.files,remote=self.remote)
        p=self.registry.get(self.admin,self.scope,plugin_id='trilium');self.registry.configure(self.admin,self.scope,plugin_id='trilium',enabled=True,grants=p['grants'],config=p['config'],expected_revision=p['revision'],reason='Reconfigure',operation_id='new-config')
        self.assertEqual(self.run_one()['state'],'failed');self.assertEqual(self.remote.writes,0)
    def test_memory_document_reuses_existing_l1_cache_and_its_revision_journal(self):
        from seraph_platform.cache import MemoryCache
        folder=self.home/'memories';folder.mkdir(mode=0o700);(folder/'USER.md').write_text('Initial profile.');(folder/'USER.md').chmod(0o600)
        cache=MemoryCache(self.store);created=cache.create(self.admin,self.scope,name='hermes/fixture/USER.md',content='Initial profile.',auto_compress=False,operation_id='user-cache')
        binding=self.docs.bind(self.admin,self.scope,profile_id='fixture',relative_path='memories/USER.md',note_id='userNote',local_content='Initial profile.',remote_content='Initial profile.',remote_blob_id='1',cache_id=created['cache_id'],reason='Reuse cache',operation_id='bind-user')
        self.remote.content=note_encode('Updated user.');self.remote.version+=1
        self.sync.enqueue(self.admin,self.scope,document_id=binding['document_id']);self.assertEqual(self.run_one()['state'],'succeeded')
        self.assertEqual(cache.get(self.admin,self.scope,created['cache_id'])['content'],'Updated user.')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM memory_caches').fetchone()[0],1)

    def test_explicit_conflict_choice_rechecks_endpoints_then_converges(self):
        self.file.write_text('Local conflicting value.');self.remote.content='Remote conflicting value.';self.remote.version+=1
        self.stage();current=self.docs.get(self.admin,self.scope,document_id=self.key)
        self.docs.resolve(self.admin,self.scope,document_id=self.key,expected_revision=current['revision'],expected_source_revision=current['source']['revision'],choice='remote',reason='Owner selects remote',operation_id='resolve')
        self.stage();self.assertEqual(self.run_one()['state'],'succeeded');self.assertEqual(self.file.read_text(),'Remote conflicting value.')

    def test_unknown_network_outcome_blocks_frozen_export_until_reconciled(self):
        from seraph_platform.maintenance import ScopeMaintenance
        self.file.write_text('Unknown outcome.');self.stage();self.remote.drop=True
        self.assertEqual(self.run_one()['state'],'retry_wait')
        with self.assertRaises(PlatformError) as caught:ScopeMaintenance(self.store).configure(self.admin,self.scope,frozen=True,expected_revision=0,reason='Unsafe while unknown',operation_id='freeze')
        self.assertEqual(caught.exception.code,'SCOPE_REMOTE_NOT_QUIET')
        self.now[0]+=100;self.assertEqual(self.run_one()['state'],'succeeded')
        self.assertTrue(ScopeMaintenance(self.store).configure(self.admin,self.scope,frozen=True,expected_revision=0,reason='Reconciled',operation_id='freeze-after')['frozen'])

    def test_switching_profiles_never_applies_an_old_binding_to_the_new_home(self):
        config=self.registry.get(self.admin,self.scope,plugin_id='hermes')['config'];config['profile_id']='another-profile'
        self.registry.configure(self.admin,self.scope,plugin_id='hermes',enabled=True,grants=['files.read','files.write'],config=config,expected_revision=1,reason='Switch profile',operation_id='switch')
        calls=self.remote.writes
        with self.assertRaises(PlatformError) as caught:self.stage()
        self.assertEqual(caught.exception.code,'PLUGIN_PROFILE');self.assertEqual(self.remote.writes,calls)

    def test_exhausted_attempt_reconciles_target_without_resetting_retry_budget(self):
        self.file.write_text('Recover confirmed target.');job=self.stage();self.remote.drop=True
        self.assertEqual(self.run_one()['state'],'retry_wait');self.assertEqual(self.remote.writes,1)
        # Crash/lease budget exhaustion does not authorize a new remote send.
        self.store.db.execute("UPDATE jobs SET state='failed',attempts=max_attempts WHERE id=?",(job['id'],))
        recovered=self.sync.reconcile(self.admin,self.scope,attempt_id=job['payload']['attempt_id'])
        self.assertTrue(recovered['reconciled']);self.assertEqual(self.remote.writes,1)
        self.assertEqual(self.store.db.execute('SELECT state FROM jobs WHERE id=?',(job['id'],)).fetchone()[0],'failed')
        self.assertEqual(self.stage()['state'],'unchanged')

    def test_dirty_local_files_are_prioritized_before_the_periodic_page(self):
        from seraph_platform.plugin_worker import NativePluginWorker
        worker=NativePluginWorker(self.store,resolver=lambda _:None,files_factory=lambda _:self.files)
        self.assertEqual(worker._priority(self.admin,self.scope,'document',files=self.files,profile='fixture'),[])
        self.file.write_text('Changed outside the platform.')
        self.assertEqual(worker._priority(self.admin,self.scope,'document',files=self.files,profile='fixture'),[self.key])
