"""Nonempty private pin history survives sealed export and protected restoration."""
import unittest
import test_context_pins as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.context_pins import ContextPins
from seraph_platform.context import MemoryContext
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import FrozenExport,DB,file_sha
from seraph_platform.protected_restore import ProtectedRestore
from seraph_platform.forgetting_catalog import ForgettingCatalog

class PinRestoreTests(unittest.TestCase):
    def test_private_pin_history_is_gated_and_preserved_with_original_receipts(self):
        f=fixtures.PinTests();f.setUp();self.addCleanup(f.doCleanups)
        ref,_=f.accepted();receipt=f.save([ref])
        f.save([],expected_revision=1,operation_id='clear-before-restore')
        f.save([ref],expected_revision=2,operation_id='select-before-restore')
        original=f.pins.get(f.agent,f.scope)
        ScopeMaintenance(f.store).configure(f.admin,f.scope,frozen=True,expected_revision=0,reason='Synthetic export',operation_id='freeze')
        catalog=ForgettingCatalog(f.store).export(f.admin,f.scope)
        root=f.store.path.parent;bundle=root/'pin-export';target=root/'pin-restored'
        FrozenExport(f.store).create(f.admin,output_dir=bundle,expected_maintenance_revisions={f.scope:1},export_id='pin-export')
        fingerprint=file_sha(bundle/DB)
        result=ProtectedRestore().restore(bundle=bundle,output_dir=target,restore_id='pin-restore',catalogs=[{k:catalog[k] for k in ('catalog','catalog_digest')}],confirm_restore=True,confirm_read_barrier=True)
        self.assertTrue(result['all_exported_scopes_read_gated_at_publication'])
        restored=PlatformStore(target/DB)
        try:
            pins=ContextPins(restored)
            with self.assertRaises(PlatformError) as error:pins.get(f.agent,f.scope)
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            ScopeMaintenance(restored).configure(f.admin,f.scope,frozen=False,expected_revision=1,reason='Synthetic recovery',operation_id='resume')
            self.assertEqual(pins.get(f.agent,f.scope),original)
            self.assertEqual(pins.get(f.agent,f.scope,selection_revision=1)['references'],[ref])
            self.assertEqual(pins.get(f.agent,f.scope,selection_revision=2)['references'],[])
            self.assertEqual(pins.get(f.admin,f.scope)['revision'],0)
            self.assertEqual(pins.set(f.agent,f.scope,references=[ref],expected_revision=0,reason='Select fixed knowledge',operation_id='pin-set'),receipt)
            self.assertEqual(pins.get(f.agent,f.scope)['revision'],3)
            context=MemoryContext(restored).build(f.agent,f.scope,task='nonmatching')
            self.assertTrue(context['items'][0]['pinned'])
            self.assertEqual(restored.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(restored.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        finally:restored.close()
        self.assertEqual(file_sha(bundle/DB),fingerprint)
