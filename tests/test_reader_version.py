"""Real SQLite WAL observations, including commits without outbox events."""
from pathlib import Path
import tempfile
import unittest
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.reader_version import ReaderDatabaseVersion


class ReaderVersionTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[1]/'artifacts/reader-version-tests';root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup)
        self.store=PlatformStore(Path(self.temp.name)/'db');self.addCleanup(self.store.close)
        self.owner=Session(self.store.bootstrap('Synthetic','Owner')['principal_id'])
        self.scope=self.store.create_scope(self.owner,'Shared')
        self.agent=Session(self.store.provision_principal(self.owner,'Agent'))
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read'])
        self.reader=self.store.open_reader();self.addCleanup(self.reader.close)

    def stamp(self):
        return ReaderDatabaseVersion.capture(self.reader)

    def test_same_connection_stable_commits_and_expired_observations(self):
        with self.reader.transaction(read_only=True):
            before=self.reader.db.total_changes;old=self.stamp();self.assertTrue(old.active())
        self.assertFalse(old.active());self.assertFalse(old.matches_prior(old))
        with self.reader.transaction(read_only=True):
            current=self.stamp();self.assertTrue(current.matches_prior(old));self.assertEqual(self.reader.db.total_changes,before)

    def test_grant_revocation_changes_version_without_outbox_and_rechecks_authority(self):
        with self.reader.transaction(read_only=True):
            self.reader._authorize(self.agent,self.scope,'read');old=self.stamp()
        outbox=self.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,[])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],outbox)
        with self.reader.transaction(read_only=True):
            self.assertFalse(self.stamp().matches_prior(old))
            with self.assertRaises(PlatformError):self.reader._authorize(self.agent,self.scope,'read')

    def test_commit_after_snapshot_anchor_keeps_old_snapshot_until_next_transaction(self):
        with self.reader.transaction(read_only=True):
            self.reader._authorize(self.agent,self.scope,'read');old=self.stamp()
            self.store.set_grants(self.owner,self.agent.principal_id,self.scope,[])
            self.assertTrue(self.stamp().matches_prior(old))
            self.assertEqual(self.reader.db.execute('SELECT count(*) FROM scope_grants WHERE principal_id=?',(self.agent.principal_id,)).fetchone()[0],1)
        with self.reader.transaction(read_only=True):
            self.assertFalse(self.stamp().matches_prior(old))
            self.assertEqual(self.reader.db.execute('SELECT count(*) FROM scope_grants WHERE principal_id=?',(self.agent.principal_id,)).fetchone()[0],0)

    def test_commit_between_snapshot_anchor_and_capture_is_not_mislabeled(self):
        with self.reader.transaction(read_only=True):old=self.stamp()
        with self.reader.transaction(read_only=True):
            # Anchor without capture, then commit elsewhere before data_version.
            self.reader.db.execute('SELECT count(*) FROM scope_grants').fetchone()
            self.store.set_grants(self.owner,self.agent.principal_id,self.scope,[])
            self.assertTrue(self.stamp().matches_prior(old))
        with self.reader.transaction(read_only=True):self.assertFalse(self.stamp().matches_prior(old))

    def test_rolled_back_external_writes_do_not_change_visible_revision(self):
        with self.reader.transaction(read_only=True):old=self.stamp()
        with self.assertRaisesRegex(RuntimeError,'rollback'):
            with self.store.transaction():
                self.store.db.execute('DELETE FROM scope_grants WHERE principal_id=?',(self.agent.principal_id,))
                raise RuntimeError('rollback')
        with self.reader.transaction(read_only=True):
            self.assertTrue(self.stamp().matches_prior(old));self.reader._authorize(self.agent,self.scope,'read')

    def test_observations_cannot_cross_reader_connections(self):
        other=self.store.open_reader();self.addCleanup(other.close)
        with self.reader.transaction(read_only=True),other.transaction(read_only=True):
            a=self.stamp();b=ReaderDatabaseVersion.capture(other)
            self.assertFalse(a.matches_prior(b));self.assertFalse(b.matches_prior(a))

    def test_same_connection_can_be_reborrowed_on_another_thread(self):
        from concurrent.futures import ThreadPoolExecutor
        with self.reader.transaction(read_only=True):old=self.stamp()
        def borrowed():
            with self.reader.transaction(read_only=True):
                current=self.stamp()
                return current.matches_prior(old),old.active()
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.assertEqual(pool.submit(borrowed).result(timeout=5),(True,False))

    def test_independent_process_commit_invalidates_the_reader(self):
        import os,subprocess,sys,seraph_platform
        with self.reader.transaction(read_only=True):old=self.stamp()
        site=str(Path(seraph_platform.__file__).resolve().parent.parent)
        code="""import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import seraph_platform
assert Path(seraph_platform.__file__).resolve().is_relative_to(Path(sys.argv[1]))
from seraph_platform import PlatformStore,Session
store=PlatformStore(sys.argv[2])
try:store.set_grants(Session(sys.argv[3]),sys.argv[4],sys.argv[5],[])
finally:store.close()
"""
        result=subprocess.run([sys.executable,'-B','-c',code,site,str(self.store.path),self.owner.principal_id,self.agent.principal_id,self.scope],
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        with self.reader.transaction(read_only=True):self.assertFalse(self.stamp().matches_prior(old))

    def test_writers_unmanaged_transactions_and_weakened_isolation_are_rejected(self):
        with self.assertRaises(ValueError):self.stamp()
        with self.store.transaction(read_only=True):
            with self.assertRaises(ValueError):ReaderDatabaseVersion.capture(self.store)
        with self.reader.transaction(read_only=True):
            self.reader.db.execute('PRAGMA read_uncommitted=1')
            try:
                with self.assertRaises(ValueError):self.stamp()
            finally:self.reader.db.execute('PRAGMA read_uncommitted=0')
