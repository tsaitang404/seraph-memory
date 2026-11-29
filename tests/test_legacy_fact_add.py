import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.legacy_fact_tools import LegacyFactTools
from seraph_platform.importer import OfflineImporter
from seraph_platform.service import ToolService
import test_legacy_fact_tools as fixtures


class LegacyAddTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LegacyFactReadTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session,self.scope=self.f.store,self.f.session,self.f.scope
        self.tools=LegacyFactTools(self.store)

    def add(self,**changes):
        args=dict(instance_id='fixture',content='New retained fact',category='project',tags='native',operation_id='add')
        args.update(changes)
        return self.tools.add(self.session,self.scope,**args)

    def test_new_integer_id_replay_restart_and_no_invented_trust(self):
        first=self.add();self.assertEqual(first['fact_id'],9);self.assertEqual(first,self.add())
        self.assertFalse(first['promoted'])
        found=self.tools.read(self.session,self.scope,instance_id='fixture',action='search',query='New retained',min_trust=.9)
        self.assertEqual(found['results'][0]['fact_id'],9);self.assertIsNone(found['results'][0]['trust_score'])
        self.assertFalse(found['results'][0]['legacy_metadata_only'])
        reopened=PlatformStore(self.f.f.path)
        try:
            resolved=LegacyAccess(reopened).resolve(self.session,self.scope,instance_id='fixture',kind='fact',legacy_id='9')
            self.assertEqual(resolved['targets'][0]['id'],next(iter(found['results'][0]['native_revisions'])))
        finally:reopened.close()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.transaction():self.store.db.execute('DELETE FROM legacy_tool_facts')

    def test_exact_duplicate_returns_existing_id_without_metadata_rewrite(self):
        source_count=self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        result=self.add(content='Cloudflare deployed service',category='tool',tags='do not replace')
        self.assertEqual((result['fact_id'],result['status']),(7,'existing'))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],source_count)
        self.assertEqual(self.f.read()['facts'][0]['category'],'project')
        first=self.add(operation_id='first-native')
        duplicate=self.add(operation_id='second-native',category='general')
        self.assertEqual(duplicate['fact_id'],first['fact_id'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_tool_facts').fetchone()[0],1)

    def test_concurrent_adds_have_distinct_persistent_ids(self):
        def run(index):
            store=PlatformStore(self.f.f.path)
            try:return LegacyFactTools(store).add(self.session,self.scope,instance_id='fixture',
                content=f'Concurrent fact {index}',operation_id=f'parallel-{index}')['fact_id']
            finally:store.close()
        with ThreadPoolExecutor(max_workers=4) as pool:ids=list(pool.map(run,range(4)))
        self.assertEqual(sorted(ids),[9,10,11,12])

    def test_dangling_note_fact_id_is_reserved_not_recreated(self):
        scope=self.store.create_scope(self.f.f.admin,'Reference fixture')
        self.store.set_grants(self.f.f.admin,self.session.principal_id,scope,['read','write'])
        OfflineImporter(self.store).import_data(self.f.f.admin,scope,instance_id='references',data={
            'entities':[],'facts':[{'fact_id':1,'content':'Existing'}],
            'notes':[{'noteId':'missing','type':'text','content':'Historical missing reference',
                'attributes':[{'type':'label','name':'factId','value':'999'}]}]})
        result=self.tools.add(self.session,scope,instance_id='references',content='New unrelated fact',operation_id='new')
        self.assertEqual(result['fact_id'],1000)
        with self.assertRaises(PlatformError) as caught:
            LegacyAccess(self.store).resolve(self.session,scope,instance_id='references',kind='fact',legacy_id='999')
        self.assertEqual(caught.exception.code,'NOT_FOUND')

    def test_failure_after_candidate_creation_rolls_back_alias_source_and_parts(self):
        before=self.f.f.counts()
        original=self.store.create_assertion
        def fail_after(*args,**kwargs):
            original(*args,**kwargs);raise RuntimeError('Synthetic add interruption')
        with patch.object(self.store,'create_assertion',side_effect=fail_after):
            with self.assertRaises(RuntimeError):self.add()
        self.assertEqual(before,self.f.f.counts())
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_tool_facts').fetchone()[0],0)
        self.assertEqual(self.add()['fact_id'],9)

    def test_full_segmented_source_and_feedback_use_new_alias(self):
        content='z'*16000+' '*16000+' final segment'
        added=self.add(content=content)
        result=self.tools.read(self.session,self.scope,instance_id='fixture',action='search',query='final segment')['results'][0]
        self.assertEqual(result['content'],content)
        self.assertEqual(len(result['native_revisions']),2)
        feedback=self.tools.feedback(self.session,self.scope,instance_id='fixture',fact_id=added['fact_id'],
            expected_revisions=result['native_revisions'],action='unhelpful',operation_id='new-feedback')
        self.assertTrue(feedback['review_required'])

    def test_generic_source_tool_cannot_overwrite_alias_owned_original(self):
        self.add()
        source=self.store.db.execute('SELECT s.* FROM sources s JOIN legacy_tool_facts f ON f.source_id=s.id').fetchone()
        with self.assertRaises(PlatformError) as caught:
            ToolService(self.store,[])._record_source(self.session,self.scope,system=source['system'],
                external_id=source['external_id'],content='Must not replace original',expected_revision=1,operation_id='overwrite')
        self.assertEqual(caught.exception.code,'CACHE_MANAGED')
        self.assertEqual(self.store.get_source(self.session,self.scope,source['id'],1)['content'],'New retained fact')

    def test_import_rollback_cannot_hide_new_legacy_writes(self):
        added=self.add()
        batch=self.store.db.execute('SELECT id FROM import_batches WHERE scope_id=?',(self.scope,)).fetchone()[0]
        with self.assertRaises(PlatformError) as caught:OfflineImporter(self.store).rollback(self.f.f.admin,batch)
        self.assertEqual(caught.exception.code,'ROLLBACK_MODIFIED')
        resolved=LegacyAccess(self.store).resolve(self.session,self.scope,instance_id='fixture',kind='fact',legacy_id=str(added['fact_id']))
        self.assertTrue(resolved['targets'])

    def test_duplicate_held_fact_is_not_reported_as_available_or_reverified(self):
        item=self.f.read()['facts'][0]
        self.tools.feedback(self.session,self.scope,instance_id='fixture',fact_id=7,
            expected_revisions=item['native_revisions'],action='unhelpful',operation_id='negative')
        tables=('sources','assertions','review_revisions','knowledge_feedback')
        before={table:self.store.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in tables}
        result=self.add(content=item['content'],operation_id='held-duplicate')
        self.assertEqual((result['fact_id'],result['status']),(7,'existing'))
        self.assertFalse(result['retrieval_eligible_at_write'])
        self.assertTrue(result['fresh_read_required'])
        self.assertEqual(self.f.read()['count'],1)
        for table in tables:
            self.assertEqual(before[table],self.store.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0])

    def test_replay_preserves_write_snapshot_and_requires_fresh_read(self):
        first=self.add()
        self.assertTrue(first['retrieval_eligible_at_write'])
        item=self.tools.read(self.session,self.scope,instance_id='fixture',action='search',query='New retained')['results'][0]
        self.tools.feedback(self.session,self.scope,instance_id='fixture',fact_id=first['fact_id'],
            expected_revisions=item['native_revisions'],action='unhelpful',operation_id='later-hold')
        self.assertEqual(self.add(),first)
        self.assertTrue(first['fresh_read_required'])
        self.assertEqual(self.tools.read(self.session,self.scope,instance_id='fixture',action='search',query='New retained')['count'],0)
        duplicate=self.add(operation_id='fresh-add-after-hold')
        self.assertFalse(duplicate['retrieval_eligible_at_write'])
        self.assertEqual(duplicate['fact_id'],first['fact_id'])
