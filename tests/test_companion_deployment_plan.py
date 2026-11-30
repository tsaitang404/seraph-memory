"""Companion proposal excludes unresolved notes and requires complete reuse checks."""
import copy
import importlib.util
import unittest
import test_offline_importer as fixtures
from seraph_platform.migration_quarantine import MigrationQuarantine

spec=importlib.util.spec_from_file_location('companion_planner',fixtures.ROOT/'scripts/prepare_trilium_companion.py')
planner=importlib.util.module_from_spec(spec);spec.loader.exec_module(planner)


class CompanionPlanTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ImporterTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def import_notes(self,held=False,ambiguous=False):
        data=fixtures.fixture();data['notes'][0]['noteId']='entityNote'
        data['entities'][0]['noteId']='entityNote'
        for note in data['notes']:note.update(mime='text/html',isProtected=False)
        if held:
            data['entities'][1]['noteId']='heldNote'
            data['notes'].append(dict(noteId='heldNote',type='text',mime='text/html',isProtected=False,content='Synthetic held HTML',attributes=[]))
        if ambiguous:data['entities'][1]['noteId']='entityNote'
        result=self.f.apply(data)
        context=dict(batch_id=result['batch_id'],scope_id=self.f.scope,principal_id=self.f.session.principal_id)
        if held:
            row=self.f.store.db.execute("SELECT * FROM import_items WHERE kind='note' AND legacy_id='heldNote'").fetchone()
            report={'audit':{'instance':'fixture-instance'},'invalid_references':[],
                'identity_candidates':[{'review_id':'note:heldNote','note_id':'heldNote',
                    'source':{'ledger_ordinal':row['ordinal'],'note_record_sha256':row['record_digest']}}]}
            MigrationQuarantine(self.f.store).apply(self.f.session,result['batch_id'],report,
                reviewer='Fixture',reason='Unresolved note',evidence_ref='fixture:hold',operation_id='hold')
        self.f.store.close()
        return context

    def test_reads_closed_snapshot_without_changes_and_excludes_held_note(self):
        context=self.import_notes(held=True);before=self.f.path.read_bytes()
        result=planner.select_notes(self.f.path,context)
        self.assertEqual([n['note_id'] for n in result['notes']],['entityNote'])
        self.assertEqual(result['excluded'],{'review_history_requires_explicit_recheck':1})
        self.assertEqual(result['held_note_count'],1)
        self.assertEqual(self.f.path.read_bytes(),before)

    def test_unheld_import_defects_cannot_generate_partial_route(self):
        context=self.import_notes(ambiguous=True)
        with self.assertRaisesRegex(ValueError,'Unresolved import records'):planner.select_notes(self.f.path,context)

    def test_wrong_import_context_is_not_reused_by_name(self):
        context=self.import_notes();context['scope_id']='wrong-scope'
        with self.assertRaisesRegex(ValueError,'exact active'):planner.select_notes(self.f.path,context)

    def test_existing_objects_or_unknown_coverage_require_reuse(self):
        good=dict(schema='seraph.trilium-companion-inventory/1',code_note_listing_complete=True,
            protocol_matches=0,handler_factory_matches=0,custom_request_handler_matches=0,
            parent_related_hook_count=0,parent_metadata_checked=True,backend_scripting_enabled=True,parent_note_id='existingParent',
            proposed_note_id='seraphMemorySync',proposed_note_id_matches=0)
        planner.validate_inventory(good)
        for key,value in [('protocol_matches',1),('handler_factory_matches',1),('custom_request_handler_matches',1),
                          ('parent_related_hook_count',1),('code_note_listing_complete',False),('backend_scripting_enabled',False),
                          ('proposed_note_id_matches',1),('proposed_note_id','anotherId')]:
            changed=copy.deepcopy(good);changed[key]=value
            with self.assertRaises(ValueError):planner.validate_inventory(changed)


if __name__=='__main__':unittest.main()
