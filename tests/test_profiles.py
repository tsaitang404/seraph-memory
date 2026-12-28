"""Profile persistence, private isolation and per-principal selection; no host I/O."""
import sqlite3
from test_retrieval import RetrievalTests
from seraph_platform import Session,PlatformError,PlatformStore
from seraph_platform.profiles import Profiles

class ProfileTests(RetrievalTests):
    def setUp(self):
        super().setUp();self.profiles=Profiles(self.store)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])
        self.other=Session(self.store.provision_principal(self.admin,'Another Agent'))
        self.store.set_grants(self.admin,self.other.principal_id,self.scope,['read','write'])
        self.preset=self.profiles.create(self.agent,self.scope,name='Default',description='',operation_id='create')['preset_id']

    def add_profile(self,session=None,**kw):
        args=dict(preset_id=self.preset,path='USER.md',category='user',visibility='shared',content='Shared user preference',enabled=True,load_order=20,operation_id='file')
        args.update(kw);return self.profiles.file_create(session or self.agent,self.scope,**args)

    def test_file_history_reopen_and_idempotent_receipts(self):
        added=self.add_profile();self.assertEqual(added,self.add_profile())
        result=self.profiles.file_edit(self.agent,self.scope,file_id=added['file_id'],content='Corrected preference',enabled=True,load_order=10,expected_revision=1,reason='User correction',operation_id='edit')
        self.assertEqual(result['revision'],2)
        second=PlatformStore(self.store.path)
        try:
            p=Profiles(second);self.assertEqual(p.file_get(self.agent,self.scope,file_id=added['file_id'],file_revision=1)['content'],'Shared user preference')
            self.assertEqual(p.file_get(self.agent,self.scope,file_id=added['file_id'])['content'],'Corrected preference')
        finally:second.close()
        with self.assertRaises(PlatformError):self.profiles.file_edit(self.agent,self.scope,file_id=added['file_id'],content='Stale',enabled=True,load_order=20,expected_revision=1,reason='Stale',operation_id='stale')
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM profile_file_revisions')

    def test_private_override_disabled_suppression_and_copy_visibility(self):
        self.add_profile();private=self.add_profile(visibility='private',content='Private preference',enabled=False,operation_id='private')
        self.assertEqual(self.profiles.context(self.agent,self.scope,preset_id=self.preset)['files'],[])
        self.assertEqual(len(self.profiles.context(self.other,self.scope,preset_id=self.preset)['files']),1)
        with self.assertRaises(PlatformError):self.profiles.file_get(self.other,self.scope,file_id=private['file_id'])
        ver=self.profiles.get(self.other,self.scope,preset_id=self.preset)['preset']['revision']
        copy=self.profiles.create(self.other,self.scope,name='Other copy',description='',copy_from=self.preset,expected_copy_revision=ver,operation_id='copy')
        files=self.profiles.get(self.other,self.scope,preset_id=copy['preset_id'])['files']
        self.assertEqual(len(files),1);self.assertEqual(files[0]['content'],'Shared user preference')
        self.profiles.file_edit(self.other,self.scope,file_id=files[0]['id'],content='Independent copy',enabled=True,load_order=20,expected_revision=1,reason='Separate',operation_id='copy-edit')
        self.assertEqual(self.profiles.context(self.other,self.scope,preset_id=self.preset)['files'][0]['content'],'Shared user preference')

    def test_selection_is_per_principal_cas_and_never_writes_host_files(self):
        head=self.profiles.get(self.agent,self.scope,preset_id=self.preset)['preset']['revision']
        args=dict(preset_id=self.preset,expected_revision=0,expected_preset_revision=head,reason='Choose context',operation_id='select')
        selected=self.profiles.select(self.agent,self.scope,**args)
        self.assertFalse(selected['host_files_changed']);self.assertEqual(self.profiles.select(self.agent,self.scope,**args),selected)
        self.assertIsNone(self.profiles.selection(self.other,self.scope)['preset_id'])
        with self.assertRaises(PlatformError):self.profiles.select(self.agent,self.scope,**dict(args,operation_id='stale-select'))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM sources').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)

    def test_uniqueness_and_stale_copy_after_file_edit(self):
        with self.assertRaises(PlatformError):self.profiles.create(self.agent,self.scope,name='Ｄｅｆａｕｌｔ',description='',operation_id='duplicate')
        self.add_profile()
        with self.assertRaises(PlatformError):self.add_profile(path='user.MD',operation_id='duplicate-file')
        with self.assertRaises(PlatformError):self.profiles.create(self.agent,self.scope,name='Stale copy',description='',copy_from=self.preset,expected_copy_revision=1,operation_id='stale-copy')
        self.assertEqual(len(self.profiles.list(self.agent,self.scope)['items']),1)

    def test_mutation_failure_rolls_back_file_preset_and_receipt(self):
        self.store.db.execute("CREATE TRIGGER reject_profile_event BEFORE INSERT ON outbox WHEN NEW.event_type='profile.file_created' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.add_profile()
        self.assertEqual(self.profiles.get(self.agent,self.scope,preset_id=self.preset)['files'],[])
        self.assertEqual(self.profiles.get(self.agent,self.scope,preset_id=self.preset)['preset']['revision'],1)

    def test_private_content_not_in_generic_receipts_events_or_memory(self):
        self.add_profile(visibility='private',content='private-marker-content')
        for table in ('operations','outbox'):
            for row in self.store.db.execute('SELECT * FROM '+table):self.assertNotIn('private-marker-content',str(tuple(row)))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0)
        with self.assertRaises(PlatformError):self.profiles.get(self.agent,self.store.create_scope(self.admin,'Elsewhere'),preset_id=self.preset)

    def test_scope_admin_cannot_read_agent_private_file_or_history(self):
        private=self.add_profile(visibility='private',content='Private style')
        for session in (self.admin,self.other):
            with self.assertRaises(PlatformError):self.profiles.file_get(session,self.scope,file_id=private['file_id'])
            with self.assertRaises(PlatformError):self.profiles.file_history(session,self.scope,file_id=private['file_id'])
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.profiles.context(self.agent,self.scope,preset_id=self.preset)

    def test_import_reuses_synced_binding_snapshot_without_external_writes(self):
        from seraph_platform.config_sync import note_encode
        source=self.store.record_source(self.admin,self.scope,system='agent.config/1',external_id='existing-soul',content='Existing synthetic persona',operation_id='original-source')
        self.store.db.execute('INSERT INTO plugin_documents (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id) VALUES (?,?,?,?,?,?,?,1,NULL)',('existing-document',self.scope,'hermes','fixture-profile','SOUL.md','ExistingNote',source['source_id']))
        self.store.db.execute('INSERT INTO plugin_document_baselines VALUES (?,?,1,?,?,?,?,?,?,?,?)',('existing-document',self.scope,'Existing synthetic persona','Existing synthetic persona',note_encode('Existing synthetic persona'),'blob-1','synced',self.admin.principal_id,'baseline',self.store.clock()))
        args=dict(preset_id=self.preset,documents=[{'document_id':'existing-document','source_revision':1,'document_revision':1}],visibility='private',expected_revision=1,reason='Import selected existing binding',operation_id='import')
        receipt=self.profiles.import_documents(self.agent,self.scope,**args)
        self.assertFalse(receipt['host_files_changed']);self.assertEqual(self.profiles.import_documents(self.agent,self.scope,**args),receipt)
        file=self.profiles.get(self.agent,self.scope,preset_id=self.preset)['files'][0]
        self.assertEqual(file['reason'],'Import selected existing binding');self.assertEqual(file['content'],'Existing synthetic persona');self.assertEqual(file['copied_from']['document_id'],'existing-document')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_documents').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM source_revisions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)

    def test_import_mixed_references_rolls_back_without_partial_profile(self):
        from unittest.mock import patch
        args=dict(preset_id=self.preset,documents=[{'document_id':'one','source_revision':1,'document_revision':1},{'document_id':'two','source_revision':1,'document_revision':1}],visibility='shared',expected_revision=1,reason='Atomic copy',operation_id='mixed')
        first={'id':'one','profile_id':'existing','relative_path':'SOUL.md','source_id':'s1','source':{'revision':1,'content':'Snapshot'},'revision':1,'baseline':{'state':'synced','content':'Snapshot'}}
        with patch('seraph_platform.config_sync.ConfigDocuments.get',side_effect=[first,PlatformError('REVISION_CONFLICT','Changed')]):
            with self.assertRaises(PlatformError):self.profiles.import_documents(self.agent,self.scope,**args)
        self.assertEqual(self.profiles.get(self.agent,self.scope,preset_id=self.preset)['files'],[])
