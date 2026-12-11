"""Schema76 adds only an indexed approval lookup; no business history rewrite."""
from test_schema_fixture import assert_current_schema
import sqlite3,unittest
from contextlib import closing
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.endpoint_review_dependencies import check
from test_schema_fixture import without_endpoint_review_index_schema
import test_endpoint_review_dependencies as fixtures


class EndpointReviewIndexMigrationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.EndpointReviewDependencyTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.store=self.h.store;self.f=self.h.f
    def historical(self):
        path=self.store.path.parent/'endpoint-index-historical75.db'
        with closing(sqlite3.connect(path)) as db:
            self.store.db.backup(db);without_endpoint_review_index_schema(db)
            db.execute("UPDATE platform_meta SET value='75' WHERE key='schema_version'");db.commit()
        return path
    def inventory(self,db):
        return {table:[tuple(r) for r in db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in
            ('assertions','assertion_revisions','assertion_interpretations','assertion_keys','sources','source_revisions','source_attestations',
             'source_attestation_heads','operations','outbox','jobs','review_revisions','review_heads','acceptances','acceptance_history','promotion_records')}

    def test_nonempty75_upgrade_preserves_rows_inode_and_live_review_eligibility(self):
        path=self.historical();inode=path.stat().st_ino
        with closing(sqlite3.connect(path)) as db:before=self.inventory(db)
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);self.assertEqual(inode,path.stat().st_ino);self.assertEqual(self.inventory(upgraded.db),before)
            with upgraded.transaction(read_only=True):self.assertTrue(check(upgraded,self.f.agent,self.f.scope,self.h.aid,2)['applicable'])
            self.assertFalse(upgraded.db.execute('PRAGMA foreign_key_check').fetchall())
        with closing(PlatformStore(path)) as reopened:self.assertEqual(self.inventory(reopened.db),before)

    def test_missing_or_weakened_lookup_index_is_rejected_on_reopen(self):
        path=self.historical()
        with closing(PlatformStore(path)) as upgraded:upgraded.db.execute('DROP INDEX endpoint_review_bindings')
        with self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')

    def test_failed_index_creation_rolls_back_version_and_preserves_custom_object(self):
        path=self.historical()
        with closing(sqlite3.connect(path)) as db:
            db.execute('CREATE INDEX endpoint_review_bindings ON operations(operation_id)');db.commit();before=self.inventory(db)
        with self.assertRaises(sqlite3.OperationalError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(self.inventory(db),before)
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'75')
            self.assertEqual(db.execute("SELECT sql FROM sqlite_master WHERE name='endpoint_review_bindings'").fetchone()[0],'CREATE INDEX endpoint_review_bindings ON operations(operation_id)')


if __name__=='__main__':unittest.main()
