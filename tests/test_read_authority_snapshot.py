"""Read authorization memoization is limited to a managed immutable snapshot."""
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
import test_platform_core as fixtures
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.core import request_authority


class ReadAuthoritySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def allow(self,store=None,session=None,scope=None,**kw):
        f=self.f
        return (store or f.store)._authorize(session or f.agent,scope or f.scope,'read',**kw)

    def test_only_successful_reads_are_reused_and_next_transaction_rechecks(self):
        f=self.f
        with f.store.transaction(read_only=True):
            first=self.allow()
            with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                for _ in range(10):self.assertIs(self.allow(),first)
                lookup.assert_not_called()
            memo=f.store._read_authority;self.assertEqual(len(memo.entries),1)
        self.assertIsNone(f.store._read_authority)
        with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
            with f.store.transaction(read_only=True):self.allow()
            lookup.assert_called_once()
        with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
            self.allow();self.allow()
            self.assertEqual(lookup.call_count,2)

    def test_current_delegated_ceiling_is_checked_before_any_cache_hit(self):
        f=self.f
        with f.store.transaction(read_only=True):
            self.allow()
            with request_authority([f.scope],['write']):
                with self.assertRaises(PlatformError) as error:self.allow()
                self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
            with request_authority([],['read']):
                with self.assertRaises(PlatformError) as error:self.allow()
                self.assertEqual(error.exception.code,'NOT_FOUND')
            with request_authority([f.scope],['read']):self.allow()
            for invalid in (None,Session(None),Session(1)):
                with self.assertRaises(PlatformError) as error:f.store._authorize(invalid,f.scope,'read')
                self.assertEqual(error.exception.code,'UNAUTHENTICATED')

    def test_denials_are_not_cached_and_principals_scopes_stay_separate(self):
        f=self.f
        with f.store.transaction(read_only=True):
            self.allow();owner=self.allow(session=f.admin,scope=f.private)
            self.assertEqual(owner['id'],f.admin.principal_id)
            with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                for _ in range(2):
                    with self.assertRaises(PlatformError) as error:self.allow(scope=f.private)
                    self.assertEqual(error.exception.code,'NOT_FOUND')
                self.assertEqual(lookup.call_count,2)
            self.assertEqual(len(f.store._read_authority.entries),2)

    def test_writer_transaction_and_command_replay_always_recheck_grants(self):
        f=self.f
        with f.store.transaction():
            self.assertIsNone(f.store._read_authority)
            with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                self.allow();self.allow();self.assertEqual(lookup.call_count,2)
        args=dict(system='authority.synthetic',external_id='replay',content='Synthetic unchanged observation',operation_id='replay-grants')
        f.store.record_source(f.agent,f.scope,**args)
        with f.store.transaction(read_only=True):self.allow()
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.assertRaises(PlatformError) as error:f.store.record_source(f.agent,f.scope,**args)
        self.assertEqual(error.exception.code,'NOT_FOUND')

    def test_read_permission_command_replay_forces_database_authorization(self):
        f=self.f
        args=(f.agent,f.scope,'read','synthetic-read-replay','synthetic.read',{'value':1})
        first=f.store._command(*args,lambda:{'ok':True})
        with f.store.transaction(read_only=True):
            self.allow()
            with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                again=f.store._command(*args,lambda:self.fail('Replay ran action'))
                lookup.assert_called_once()
            self.assertEqual(again,first)

    def test_nonread_permissions_do_not_use_read_memo(self):
        f=self.f
        with f.store.transaction(read_only=True):
            self.allow()
            with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                for _ in range(2):f.store._authorize(f.agent,f.scope,'write')
                self.assertEqual(lookup.call_count,2)
            self.assertEqual(len(f.store._read_authority.entries),1)

    def test_wal_grant_revocation_and_identity_disable_apply_next_snapshot(self):
        f=self.f;other=PlatformStore(f.path,clock=f.clock);self.addCleanup(other.close)
        with f.store.transaction(read_only=True):
            self.allow()
            other.set_grants(f.admin,f.agent.principal_id,f.scope,[])
            self.allow()  # Same pinned SQLite grant snapshot, as without memoization.
            self.assertTrue(f.store.db.execute('SELECT 1 FROM scope_grants WHERE principal_id=? AND scope_id=? AND permission=?',(f.agent.principal_id,f.scope,'read')).fetchone())
        with f.store.transaction(read_only=True):
            with self.assertRaises(PlatformError) as error:self.allow()
            self.assertEqual(error.exception.code,'NOT_FOUND')
        other.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
        with f.store.transaction(read_only=True):
            self.allow()
            with other.transaction():other.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(f.agent.principal_id,))
            self.allow()
        with f.store.transaction(read_only=True):
            with self.assertRaises(PlatformError) as error:self.allow()
            self.assertEqual(error.exception.code,'UNAUTHENTICATED')

    def test_nested_rollback_and_outer_failure_drop_old_successes(self):
        f=self.f
        with self.assertRaisesRegex(RuntimeError,'outer'):
            with f.store.transaction(read_only=True):
                self.allow();original=f.store._read_authority
                with self.assertRaisesRegex(RuntimeError,'nested'):
                    with f.store.transaction():self.allow();raise RuntimeError('nested')
                with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                    self.allow();lookup.assert_called_once()
                self.assertIsNot(f.store._read_authority,original)
                raise RuntimeError('outer')
        self.assertIsNone(f.store._read_authority);self.assertIsNone(f.store._transaction_token)

    def test_defensive_write_count_and_rollback_fences_drop_uncommitted_grants(self):
        f=self.f
        # A privileged fixture bypasses query_only on the writable primary to
        # exercise guards independently of SQLite's ordinary write rejection.
        with f.store.transaction(read_only=True):
            self.allow();f.store.db.execute('PRAGMA query_only=OFF')
            try:
                with self.assertRaisesRegex(RuntimeError,'undo grant'):
                    with f.store.transaction():
                        f.store.set_grants(f.admin,f.agent.principal_id,f.private,['read']);self.allow(scope=f.private)
                        f.store.set_grants(f.admin,f.agent.principal_id,f.private,[])
                        with self.assertRaises(PlatformError):self.allow(scope=f.private)
                        f.store.set_grants(f.admin,f.agent.principal_id,f.private,['read']);self.allow(scope=f.private)
                        changes=f.store.db.total_changes
                        raise RuntimeError('undo grant')
                self.assertEqual(f.store.db.total_changes,changes)
                with self.assertRaises(PlatformError) as error:self.allow(scope=f.private)
                self.assertEqual(error.exception.code,'NOT_FOUND')
                self.allow()
            finally:f.store.db.execute('PRAGMA query_only=ON')
        self.assertFalse(f.store.db.execute('SELECT 1 FROM scope_grants WHERE principal_id=? AND scope_id=?',(f.agent.principal_id,f.private)).fetchone())

    def test_readonly_factory_uses_its_own_short_lived_snapshot(self):
        f=self.f;reader=f.store.open_reader();self.addCleanup(reader.close)
        before=reader.db.total_changes
        with reader.transaction():
            first=self.allow(store=reader)
            with patch.object(reader,'_principal',wraps=reader._principal) as lookup:
                self.assertIs(self.allow(store=reader),first);lookup.assert_not_called()
        self.assertEqual(reader.db.total_changes,before);self.assertIsNone(reader._read_authority)

    def test_other_thread_does_not_reuse_snapshot_owners_memo(self):
        f=self.f
        with f.store.transaction(read_only=True):
            self.allow()
            with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    value=executor.submit(self.allow).result(timeout=3)
                self.assertEqual(value['id'],f.agent.principal_id);lookup.assert_called_once()

    def test_entry_budget_never_rejects_an_authorized_read(self):
        f=self.f
        actors=[Session(f.store.provision_principal(f.admin,'Synthetic '+str(i),admin=True)) for i in range(129)]
        with f.store.transaction(read_only=True):
            for actor in actors:self.assertEqual(self.allow(session=actor)['id'],actor.principal_id)
            self.assertEqual(len(f.store._read_authority.entries),128)
            with patch.object(f.store,'_principal',wraps=f.store._principal) as lookup:
                self.allow(session=actors[-1]);lookup.assert_called_once()

    def test_recovery_metadata_success_cannot_bypass_armed_content_barrier(self):
        import test_forgetting_catalog as catalog
        h=catalog.ForgettingCatalogTests();h.setUp();self.addCleanup(h.doCleanups);h.arm()
        with h.store.transaction(read_only=True):
            h.store._authorize(h.f.owner,h.f.scope,'read',recovery_metadata=True)
            with self.assertRaises(PlatformError) as error:h.store.get_assertion(h.f.owner,h.f.scope,h.f.claim)
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            self.assertEqual(len(h.store._read_authority.entries),1)
