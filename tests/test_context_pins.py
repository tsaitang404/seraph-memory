"""Caller-private fixed L3 versions; synthetic data, no model or host effects."""
from test_schema_fixture import assert_current_schema
import sqlite3
from pathlib import Path
from unittest.mock import patch
from test_retrieval import RetrievalTests
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.context_pins import ContextPins
from seraph_platform.context import MemoryContext
from seraph_platform.cache import MemoryCache
from test_schema_fixture import without_context_pins_schema

class PinTests(RetrievalTests):
    def setUp(self):
        super().setUp();self.pins=ContextPins(self.store)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])

    def accepted(self):
        fact,source=self.add('memory stable knowledge')
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='pin-accept')
        return {'assertion_id':fact['assertion_id'],'assertion_revision':1,'acceptance_revision':1},source

    def save(self,refs,**kwargs):
        args=dict(references=refs,expected_revision=0,reason='Select fixed knowledge',operation_id='pin-set');args.update(kwargs)
        return self.pins.set(self.agent,self.scope,**args)

    def test_empty_reads_and_existing_selection_are_private_persistent_and_immutable(self):
        before=self.store.db.total_changes;self.assertEqual(self.pins.get(self.agent,self.scope)['revision'],0);self.assertEqual(self.store.db.total_changes,before)
        ref,_=self.accepted();saved=self.save([ref]);self.assertEqual(self.save([ref]),saved)
        self.assertFalse(saved['knowledge_changed']);self.assertFalse(saved['host_files_changed'])
        other=PlatformStore(self.store.path)
        try:self.assertEqual(ContextPins(other).get(self.agent,self.scope)['references'],[ref])
        finally:other.close()
        self.assertEqual(self.pins.get(self.admin,self.scope)['revision'],0)
        self.save([],expected_revision=1,operation_id='pin-clear')
        self.assertEqual(self.pins.get(self.agent,self.scope)['references'],[])
        self.assertEqual(self.pins.get(self.agent,self.scope,selection_revision=1)['references'],[ref])
        self.assertEqual(self.save([ref]),saved)
        self.assertEqual(self.pins.get(self.agent,self.scope)['revision'],2)
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM context_pin_revisions')

    def test_l2_draft_does_not_replace_pinned_acceptance_and_new_acceptance_invalidates_it(self):
        ref,source=self.accepted();self.save([ref])
        self.store.revise_assertion(self.admin,self.scope,ref['assertion_id'],body={'text':'memory newer draft'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic draft',operation_id='pin-draft')
        self.assertEqual(self.pins.resolve(self.agent,self.scope)['items'][0]['revision'],1)
        self.store.accept(self.admin,self.scope,ref['assertion_id'],assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=1,reason='New accepted version',operation_id='pin-accept-new')
        before=self.store.db.total_changes;result=MemoryContext(self.store).build(self.agent,self.scope,task='nonmatching')
        self.assertEqual(result['items'],[]);self.assertEqual(result['omitted'][0]['reason'],'PIN_STALE_OR_UNAVAILABLE')
        self.assertEqual(self.pins.get(self.agent,self.scope)['references'],[ref]);self.assertEqual(self.store.db.total_changes,before)

    def test_changed_source_blocks_pinned_body_without_mutating_selection(self):
        ref,_=self.accepted();self.save([ref])
        self.store.record_source(self.admin,self.scope,system='test',external_id='1',content='Replaced evidence',expected_revision=1,operation_id='pin-evidence-change')
        resolved=self.pins.resolve(self.agent,self.scope)
        self.assertEqual(resolved['items'],[]);self.assertEqual(len(resolved['omitted']),1)
        with self.assertRaises(PlatformError):self.save([ref],expected_revision=1,operation_id='pin-stale')
        self.assertEqual(self.pins.get(self.agent,self.scope)['revision'],1)

    def test_pins_load_before_cache_deduplicate_query_and_can_be_disabled(self):
        ref,_=self.accepted();self.save([ref]);caches=MemoryCache(self.store)
        cache=caches.create(self.admin,self.scope,name='work.md',content='x'*60,auto_compress=False,operation_id='pin-cache')['cache_id']
        context=MemoryContext(self.store);result=context.build(self.agent,self.scope,task='memory',cache_ids=[cache],budget_chars=64)
        self.assertEqual(len(result['items']),1);self.assertTrue(result['items'][0]['pinned'])
        self.assertEqual(result['omitted'][0]['reason'],'CHARACTER_BUDGET')
        self.assertEqual(context.build(self.agent,self.scope,task='nonmatching',include_pins=False)['items'],[])
        self.assertEqual(context.build(self.admin,self.scope,task='nonmatching')['items'],[])

    def test_rejects_unaccepted_unknown_duplicate_cross_scope_and_stale_selection(self):
        ref,_=self.accepted()
        for refs in ([{**ref,'assertion_revision':2}],[{**ref,'acceptance_revision':2}],[ref,ref],[{**ref,'assertion_revision':True}]):
            with self.subTest(refs=refs),self.assertRaises(PlatformError):self.save(refs)
        other=self.store.create_scope(self.admin,'Private other')
        with self.assertRaises(PlatformError):self.pins.set(self.admin,other,references=[ref],expected_revision=0,reason='Wrong scope',operation_id='other-pin')
        self.save([ref])
        with self.assertRaises(PlatformError):self.save([],operation_id='stale-version')
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['write'])
        with self.assertRaises(PlatformError):self.save([ref])

    def test_inspection_is_atomic_private_and_does_not_expose_stale_text(self):
        ref,_=self.accepted();self.save([ref]);before=self.store.db.total_changes
        inspected=self.pins.inspect(self.agent,self.scope)
        self.assertEqual(inspected['references'],[ref])
        self.assertEqual(inspected['items'][0]['reference'],ref)
        self.assertEqual(inspected['items'][0]['text'],'memory stable knowledge')
        self.assertEqual(self.pins.inspect(self.admin,self.scope)['references'],[])
        self.assertEqual(self.store.db.total_changes,before)
        self.store.accept(self.admin,self.scope,ref['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=1,status='disputed',reason='Synthetic dispute',operation_id='inspect-dispute')
        inspected=self.pins.inspect(self.agent,self.scope)
        self.assertEqual(inspected['items'],[]);self.assertEqual(len(inspected['omitted']),1)
        self.assertNotIn('memory stable knowledge',str(inspected))

    def test_pin_metadata_does_not_invalidate_shared_knowledge_cursors(self):
        ref,_=self.accepted();self.add('memory another candidate')
        first=self.retrieval.search(self.agent,self.scope,query='memory',limit=1)
        self.assertIsNotNone(first['next_cursor'])
        self.save([ref])
        second=self.retrieval.search(self.agent,self.scope,query='memory',limit=1,cursor=first['next_cursor'])
        self.assertEqual(len(second['items']),1)
        self.assertNotEqual(first['items'][0]['assertion_id'],second['items'][0]['assertion_id'])

    def test_final_event_failure_rolls_back_head_revision_and_receipt(self):
        ref,_=self.accepted()
        self.store.db.execute("CREATE TRIGGER fail_pin_event BEFORE INSERT ON outbox WHEN NEW.event_type='context.pins_updated' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.save([ref])
        self.assertEqual(self.pins.get(self.agent,self.scope)['revision'],0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM context_pin_revisions').fetchone()[0],0)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='pin-set'").fetchall())

    def test_failed_schema51_migration_rolls_back_and_same_old_file_can_upgrade(self):
        self.accepted();path=self.store.path.parent/'old50.db';db=sqlite3.connect(path);self.store.db.backup(db)
        without_context_pins_schema(db);db.execute("UPDATE platform_meta SET value='50' WHERE key='schema_version'");db.commit();db.close()
        original=Path.read_text
        def broken(p,*args,**kwargs):return 'CREATE TABLE failed51_probe(id TEXT);\nCREATE TABLE unfinished(' if p.name=='migration_v51.sql' else original(p,*args,**kwargs)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        db=sqlite3.connect(path)
        try:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'50')
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='failed51_probe'").fetchall())
        finally:db.close()
        reopened=PlatformStore(path)
        try:
            assert_current_schema(self,reopened)
            self.assertEqual(reopened.db.execute('SELECT count(*) FROM assertions').fetchone()[0],1)
            self.assertEqual(reopened.db.execute('SELECT count(*) FROM context_pin_heads').fetchone()[0],0)
        finally:reopened.close()

def load_tests(loader,tests,pattern):
    import unittest
    return unittest.TestSuite(PinTests(name) for name in PinTests.__dict__ if name.startswith('test_'))
