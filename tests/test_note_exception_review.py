"""New note defects participate in replayable review and persistent safety holds."""
from collections import defaultdict
import json
import unittest
import test_offline_importer as fixtures
from seraph_platform import PlatformError
from seraph_platform.identity_review import review_data
from seraph_platform.migration_decisions import entries,template,validate
from seraph_platform.migration_quarantine import MigrationQuarantine,note_held,source_held
from seraph_platform.extraction import Extraction


class NoteExceptionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ImporterTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.data=fixtures.fixture()
        self.data['notes'] += [
            {'noteId':'missing-body','type':'text','attributes':[],
             'captureContent':{'state':'unavailable','reason':'ETAPI_NULL_BLOB','http_status':500}},
            {'noteId':'conflicting-labels','type':'text','content':'Unresolved synthetic evidence',
             'attributes':[{'type':'label','name':'entityId','value':'1'},
                           {'type':'label','name':'entityId','value':'2'}]}]
        self.result=self.f.apply(self.data);self.batch=self.result['batch_id'];self.store=self.f.store
        ledger=[dict(r) for r in self.store.db.execute('SELECT * FROM import_items')]
        refs={r['note_id']:r['source_id'] for r in self.store.db.execute('SELECT * FROM trilium_notes')}
        bound={r['note_id'] for r in self.store.db.execute('SELECT * FROM trilium_bindings')}
        self.report=review_data(self.data['entities'],self.data['facts'],self.data['relations'],
            self.data['notes'],ledger,defaultdict(set),{},refs,bound)
        self.report['audit']={'instance':'fixture-instance'}

    def test_exact_defects_and_ledger_evidence_are_complete_without_approval(self):
        self.assertEqual(self.report['identity_candidates'],[])
        self.assertEqual(self.report['invalid_references'],[])
        rows=self.report['note_exceptions']
        self.assertEqual({r['reason'] for r in rows},{'NOTE_CONTENT_NOT_EXPORTED','AMBIGUOUS_NOTE_ATTRIBUTES'})
        self.assertEqual(len(entries(self.report)),2)
        self.assertEqual(validate(self.report,template(self.report))['pending'],2)
        self.assertTrue(all(r['decision']=='pending' and r['automatic_repair_allowed'] is False for r in rows))

    def test_persistent_holds_replay_and_block_sources_and_note_sync(self):
        quarantine=MigrationQuarantine(self.store)
        kwargs=dict(reviewer='Synthetic review',reason='Preserve note defects for investigation',
                    evidence_ref='fixture:note-defects',operation_id='hold-defects')
        first=quarantine.apply(self.f.session,self.batch,self.report,**kwargs)
        self.assertEqual(first,quarantine.apply(self.f.session,self.batch,self.report,**kwargs))
        self.assertEqual(first['held'],2)
        for row in self.report['note_exceptions']:
            sid=self.store.db.execute('SELECT source_id FROM trilium_notes WHERE note_id=?',(row['note_id'],)).fetchone()[0]
            self.assertTrue(note_held(self.store,self.batch,row['note_id']))
            self.assertTrue(source_held(self.store,self.f.scope,sid))
            with self.assertRaises(PlatformError) as error:Extraction(self.store)._usable_source(self.f.scope,sid,1)
            self.assertEqual(error.exception.code,'SOURCE_REVIEW_REQUIRED')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM migration_review_resolutions').fetchone()[0],0)

    def test_note_defects_cannot_be_auto_bound_as_missing_id_repairs(self):
        document=template(self.report)
        document['decisions'][0].update(action='bind_entity',target={'legacy_entity_id':'1'},
            reviewer='Synthetic reviewer',reason='Pretend repair',evidence_refs=['fixture:claim'])
        with self.assertRaisesRegex(ValueError,'MISSING_REFERENCE_REQUIRES_SEPARATE_CORRECTION'):
            validate(self.report,document,lambda *_:'unused')


if __name__=='__main__':unittest.main()
