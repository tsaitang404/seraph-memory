"""Synthetic fixtures only: shadow authority, holds, and original preservation."""
import importlib.util,json,hashlib,unittest
from pathlib import Path
import test_offline_importer as fixtures
from seraph_platform.migration_quarantine import MigrationQuarantine
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('shadow_validator',ROOT/'scripts/validate_real_shadow.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
spec=importlib.util.spec_from_file_location('shadow_stream',ROOT/'scripts/shadow_stream.py')
transport=importlib.util.module_from_spec(spec);spec.loader.exec_module(transport)


class ShadowTests(unittest.TestCase):
    def test_authenticated_copy_reads_keep_hold_and_original_data(self):
        f=fixtures.ImporterTests();f.setUp();self.addCleanup(f.doCleanups)
        data=fixtures.fixture();data['facts'][0]['content']='poto uses Cloudflare on soul with Hermes'
        result=f.apply(data);row=f.store.db.execute("SELECT * FROM import_items WHERE kind='note' AND legacy_id='entity-note'").fetchone()
        report={'audit':{'instance':'fixture-instance'},'invalid_references':[],'identity_candidates':[
            {'review_id':'note:entity-note','note_id':'entity-note','source':{'ledger_ordinal':row['ordinal'],'note_record_sha256':row['record_digest']}}]}
        MigrationQuarantine(f.store).apply(f.session,result['batch_id'],report,reviewer='Synthetic owner',reason='Unresolved synthetic identity',evidence_ref='fixture:hold',operation_id='hold')
        context={'principal_id':f.session.principal_id,'scope_id':f.scope,'batch_id':result['batch_id']};f.store.close()
        original=f.path.read_bytes();digest=hashlib.sha256(original).hexdigest()
        import io
        parent=f.path.parent/'shadow';parent.mkdir(mode=0o700)
        owned=transport.receive_copy(io.BytesIO(original),cache_root=parent,expected_size=len(original),expected_sha256=digest,context=context)
        copy=owned['database']
        checked=module.validate_shadow(copy,context,expected_sha256=digest,expected_holds=1,expected_blocked_sources=1)
        self.assertTrue(checked['all_query_results_verified']);self.assertTrue(checked['write_denied'])
        self.assertEqual(checked['held_records_verified'],1);self.assertEqual(f.path.read_bytes(),original)
        transport.cleanup_owned_copy(owned);self.assertFalse(owned['directory'].exists())

    def test_unmarked_original_cannot_be_opened_as_a_shadow(self):
        f=fixtures.ImporterTests();f.setUp();self.addCleanup(f.doCleanups);f.store.close()
        before=f.path.read_bytes()
        with self.assertRaises(ValueError):module.validate_shadow(f.path,{},expected_sha256=hashlib.sha256(before).hexdigest(),expected_holds=0,expected_blocked_sources=0)
        self.assertEqual(f.path.read_bytes(),before)
