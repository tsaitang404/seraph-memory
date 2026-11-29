"""Explicit registration and stable reuse; real snapshot decisions remain pending."""
import json
import subprocess
import sys
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.importer import OfflineImporter
from seraph_platform.note_registration import NoteIdentityRegistration
from seraph_platform.decision_executor import DecisionExecutor
from seraph_platform.migration_decisions import template,fingerprint
from seraph_platform.core import digest
import test_platform_core as fixtures


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session,self.scope=self.f.store,self.f.admin,self.f.scope
        self.note={'noteId':'asset-note','title':'DNS · A example.invalid','type':'text','content':'<p>Asset evidence</p>',
            'isProtected':False,'attributes':[]}
        self.batch=OfflineImporter(self.store).import_data(self.session,self.scope,instance_id='fixture',data={
            'entities':[],'facts':[],'notes':[self.note]})['batch_id']
        ledger=self.store.db.execute("SELECT * FROM import_items WHERE kind='note'").fetchone()
        self.report={'audit':{'instance':'fixture'},'invalid_references':[],'identity_candidates':[
            {'review_id':'note:asset-note','note_id':'asset-note','source':{'ledger_ordinal':ledger['ordinal'],'note_record_sha256':fingerprint(self.note)}}]}
        self.doc=template(self.report);self.doc['decisions'][0].update(action='independent_entity',reviewer='Owner',
            reason='Distinct resource identity explicitly checked',evidence_refs=['inventory:approved-distinct-note'])
        self.registration=NoteIdentityRegistration(self.store)

    def register(self,**changes):
        args=dict(review_id='note:asset-note',expected_head=None,operation_id='register',allow_create=True)
        args.update(changes)
        return self.registration.register(self.session,self.batch,self.report,self.doc,**args)

    def assert_code(self,code,callback):
        with self.assertRaises(PlatformError) as exc:callback()
        self.assertEqual(exc.exception.code,code)

    def test_proposal_alone_and_existing_apply_do_not_authorize_creation(self):
        self.assert_code('ENTITY_CREATION_CONFIRMATION_REQUIRED',lambda:self.register(allow_create=False))
        self.assert_code('ENTITY_CREATION_CONFIRMATION_REQUIRED',lambda:self.register(allow_create=1))
        self.assert_code('ENTITY_CREATION_REQUIRED',lambda:DecisionExecutor(self.store).apply(self.session,self.batch,self.report,self.doc,
            expected_heads={'note:asset-note':None},operation_id='apply'))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)

    def test_atomic_registration_replay_reopen_and_compensation_reuse(self):
        first=self.register();self.assertEqual(first,self.register());self.assertTrue(first['created'])
        key=self.store.db.execute('SELECT * FROM entity_keys').fetchone()
        self.assertEqual((key['namespace'],key['external_key']),('trilium.note/1',digest(['fixture','asset-note'])))
        binding=DecisionExecutor(self.store).note_bindings(self.session,self.batch,'asset-note')
        self.assertEqual(binding['entity_ids'],[first['entity_id']])
        self.assertEqual(self.store.get_entity(self.session,self.scope,first['entity_id'])['type_key'],'dns_record')
        reopened=PlatformStore(self.f.path)
        try:self.assertEqual(DecisionExecutor(reopened).note_bindings(self.session,self.batch,'asset-note')['entity_ids'],[first['entity_id']])
        finally:reopened.close()
        undo=DecisionExecutor(self.store).compensate(self.session,self.batch,'note:asset-note',expected_head=first['event_id'],
            reason='Withdraw binding interpretation',operation_id='undo')
        self.assertEqual(DecisionExecutor(self.store).note_bindings(self.session,self.batch,'asset-note')['entity_ids'],[])
        second=self.register(expected_head=undo['event_id'],operation_id='register-again')
        self.assertEqual(second['entity_id'],first['entity_id']);self.assertTrue(second['reused']);self.assertFalse(second['created'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_pending_or_tampered_evidence_cannot_be_registered(self):
        self.doc=template(self.report)
        self.assert_code('ENTITY_REGISTRATION_REVIEW_REQUIRED',self.register)
        self.doc['decisions'][0].update(action='independent_entity',reviewer='Owner',reason='Checked',evidence_refs=['inventory:checked'])
        self.report['identity_candidates'][0]['source']['note_record_sha256']='changed'
        # Complete report/document integrity validation rejects before writes.
        with self.assertRaises(ValueError):self.register()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)

    def test_source_drift_and_stale_decision_fail_before_creation(self):
        source=self.store.db.execute('SELECT * FROM sources').fetchone()
        self.store.record_source(self.session,self.scope,system=source['system'],external_id=source['external_id'],
            content='Changed source',expected_revision=1,operation_id='source-change')
        self.assert_code('DECISION_SOURCE_CHANGED',self.register)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)

    def test_interruption_after_entity_creation_rolls_back_all_state(self):
        original=DecisionExecutor._append
        def interrupted(instance,*args,**kwargs):
            original(instance,*args,**kwargs);raise RuntimeError('Synthetic registration interruption')
        before=self.f.counts()
        with patch.object(DecisionExecutor,'_append',autospec=True,side_effect=interrupted):
            with self.assertRaises(RuntimeError):self.register()
        self.assertEqual(before,self.f.counts())
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM migration_decision_events').fetchone()[0],0)
        self.assertTrue(self.register()['created'])

    def test_scope_withdrawal_and_admin_revocation_block_registration(self):
        OfflineImporter(self.store).rollback(self.session,self.batch)
        self.assert_code('SCOPE_ROLLED_BACK',self.register)

    def test_authorization_is_rechecked_on_replay(self):
        self.register()
        self.store.db.execute('UPDATE principals SET admin=0 WHERE id=?',(self.session.principal_id,))
        self.assert_code('FORBIDDEN',self.register)

    def test_preexisting_stable_key_is_reused_without_renaming(self):
        entity=self.store.create_entity(self.session,self.scope,namespace='trilium.note/1',external_key=digest(['fixture','asset-note']),
            type_key='dns_record',name='Previously edited entity name',operation_id='existing')['entity_id']
        registered=self.register()
        self.assertEqual(registered['entity_id'],entity);self.assertTrue(registered['reused'])
        self.assertEqual(self.store.get_entity(self.session,self.scope,entity)['name'],'Previously edited entity name')

    def test_cli_requires_explicit_creation_flag_and_reuses_receipt(self):
        from pathlib import Path
        folder=Path(self.f.temp.name)
        report,decisions=folder/'report.json',folder/'decisions.json'
        report.write_text(json.dumps(self.report));decisions.write_text(json.dumps(self.doc))
        command=[sys.executable,'-m','seraph_platform','register-note','--database',str(self.f.path),
            '--principal',self.session.principal_id,'--batch',self.batch,'--report',str(report),'--decisions',str(decisions),
            '--review-id','note:asset-note','--operation-id','cli-register']
        denied=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(denied.returncode,2)
        self.assertEqual(json.loads(denied.stderr)['code'],'ENTITY_CREATION_CONFIRMATION_REQUIRED')
        allowed=subprocess.run(command+['--allow-create'],capture_output=True,text=True)
        self.assertEqual(allowed.returncode,0,allowed.stderr)
        again=subprocess.run(command+['--allow-create'],capture_output=True,text=True)
        self.assertEqual(again.returncode,0,again.stderr)
        self.assertEqual(json.loads(allowed.stdout),json.loads(again.stdout))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)

    def test_existing_imported_binding_is_not_overridden(self):
        entity=self.store.create_entity(self.session,self.scope,namespace='fixture',external_key='existing',
            type_key='dns_record',name='Existing imported identity',operation_id='existing')['entity_id']
        self.store.db.execute("INSERT INTO trilium_bindings(batch_id,scope_id,note_id,target_kind,target_id,entity_id) VALUES (?,?,?,?,?,?)",(self.batch,self.scope,'asset-note','entity',entity,entity))
        self.assert_code('DECISION_BINDING_CONFLICT',self.register)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)

    def test_stale_head_cannot_create_a_replacement_entity(self):
        first=self.register()
        self.assert_code('DECISION_CONFLICT',lambda:self.register(operation_id='stale-retry'))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)
        self.assertEqual(DecisionExecutor(self.store).note_bindings(self.session,self.batch,'asset-note')['event_id'],first['event_id'])

    def test_foreign_scope_identity_is_not_reused(self):
        foreign=self.store.create_entity(self.session,self.f.private,namespace='trilium.note/1',external_key=digest(['fixture','asset-note']),
            type_key='dns_record',name='Private identity',operation_id='private')['entity_id']
        self.assertNotEqual(self.register()['entity_id'],foreign)

    def test_unknown_and_conflicting_note_types_require_review(self):
        for index,note in enumerate((dict(self.note,title='Unclassified title'),dict(self.note,attributes=[
                {'type':'label','name':'entityType','value':'domain'}]))):
            scope=self.store.create_scope(self.session,f'Invalid note fixture {index}')
            batch=OfflineImporter(self.store).import_data(self.session,scope,instance_id=f'fixture-{index}',
                data={'entities':[],'facts':[],'notes':[note]})['batch_id']
            ledger=self.store.db.execute("SELECT * FROM import_items WHERE batch_id=? AND kind='note'",(batch,)).fetchone()
            report={'audit':{'instance':f'fixture-{index}'},'invalid_references':[],'identity_candidates':[
                {'review_id':'note:asset-note','note_id':'asset-note','source':{'ledger_ordinal':ledger['ordinal'],'note_record_sha256':fingerprint(note)}}]}
            doc=template(report);doc['decisions'][0].update(action='independent_entity',reviewer='Owner',reason='Explicit proposal',evidence_refs=['inventory:checked'])
            self.assert_code('ENTITY_IDENTITY_REVIEW_REQUIRED',lambda:NoteIdentityRegistration(self.store).register(self.session,batch,report,doc,
                review_id='note:asset-note',expected_head=None,operation_id=f'invalid-{index}',allow_create=True))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)
