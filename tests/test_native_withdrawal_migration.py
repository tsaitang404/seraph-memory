"""Schema75 leaf rebuild preserves rows, foreign keys and native guards."""
from test_schema_fixture import assert_current_schema
import sqlite3,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_withdrawal_schema import related,predecessor_schema,verify
from test_schema_fixture import without_native_withdrawal_schema, pre_v101_extraction_fixture
import test_evidence_withdrawals as fixtures


class NativeWithdrawalMigrationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.WithdrawalTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f
        with pre_v101_extraction_fixture():
            _,_,root=self.h.auto();self.h.apply(root)

    def historical(self):
        path=self.f.store.path.parent/'native-withdrawal-historical74.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_native_withdrawal_schema(db)
            db.execute("UPDATE platform_meta SET value='74' WHERE key='schema_version'");db.commit()
        return path

    def inventory(self,db):
        return {t:[tuple(r) for r in db.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in
            ('evidence_contribution_withdrawals','evidence_contributions','evidence_producer_bindings','operations','outbox','jobs',
             'sources','source_revisions','entities','assertions','assertion_revisions','assertion_evidence','acceptances','review_revisions','review_heads')}

    def test_nonempty74_upgrade_preserves_all_history_inode_and_foreign_keys(self):
        path=self.historical();inode=path.stat().st_ino
        with closing(sqlite3.connect(path)) as db:before=self.inventory(db);self.assertEqual(related(db),predecessor_schema())
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual(self.inventory(upgraded.db),before);self.assertEqual(upgraded.db.execute('PRAGMA foreign_keys').fetchone()[0],1)
            self.assertFalse(upgraded.db.execute('PRAGMA foreign_key_check').fetchall());verify(upgraded)
            self.assertIsNone(upgraded.db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_withdrawal_candidate'").fetchone())
        with closing(PlatformStore(path)) as reopened:self.assertEqual(self.inventory(reopened.db),before)

    def test_unknown_dependent_view_prevents_rebuild_without_changing_history(self):
        path=self.historical()
        with closing(sqlite3.connect(path)) as db:
            db.execute('CREATE VIEW custom_withdrawal_reference AS SELECT contribution_id FROM evidence_contribution_withdrawals');db.commit();before=self.inventory(db)
        with self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(self.inventory(db),before);self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'74')
            self.assertIsNotNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='custom_withdrawal_reference'").fetchone())

    def test_late_inventory_failure_rolls_back_entire_migration(self):
        path=self.historical()
        with closing(sqlite3.connect(path)) as db:before=self.inventory(db)
        def late(store,previous=None):
            verify(store,previous);raise RuntimeError('Synthetic after leaf rebuild validation')
        with patch('seraph_platform.evidence_withdrawal_schema.verify',side_effect=late),self.assertRaises(RuntimeError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(self.inventory(db),before);self.assertEqual(related(db),predecessor_schema())
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'74')
            self.assertIsNone(db.execute("SELECT 1 FROM platform_meta WHERE key='migration_75_digest'").fetchone())

    def test_removed_native_context_guard_is_rejected_on_reopen(self):
        path=self.historical()
        with closing(PlatformStore(path)) as upgraded:
            upgraded.db.execute('DROP TRIGGER evidence_withdrawals_valid_context')
        with self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')


if __name__=='__main__':unittest.main()
