"""Versioned legacy corrections without mutating shared native assertion bodies."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.legacy_fact_tools import LegacyFactTools
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.retrieval import Retrieval
from seraph_platform.importer import OfflineImporter
from seraph_platform.service import ToolService
import test_legacy_fact_tools as fixtures


class LegacyUpdateTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LegacyFactReadTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session,self.scope=self.f.store,self.f.session,self.f.scope
        self.tools=LegacyFactTools(self.store)

    def item(self,fact_id=7):return next(item for item in self.f.read()['facts'] if item['fact_id']==fact_id)
    def update(self,item=None,**changes):
        item=self.item() if item is None else item
        args=dict(instance_id='fixture',fact_id=item['fact_id'],expected_revisions=item['native_revisions'],
            expected_fact_revision=item['fact_revision'],content='Corrected source claim',operation_id='update')
        args.update(changes)
        return self.tools.update(self.session,self.scope,**args)

    def test_correction_preserves_integer_id_history_restart_and_replay(self):
        item=self.item();old_id=next(iter(item['native_revisions']))
        self.store.accept(self.f.f.admin,self.scope,old_id,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Historical fixture acceptance',operation_id='accepted')
        result=self.update(item);self.assertTrue(result['updated']);self.assertEqual(result['fact_revision'],2)
        self.assertEqual(result,self.update(item))
        corrected=self.item();self.assertEqual(corrected['content'],'Corrected source claim')
        self.assertEqual(corrected['fact_id'],7);self.assertEqual(corrected['fact_revision'],2)
        self.assertIsNone(corrected['trust_score']);self.assertFalse(corrected['legacy_metadata_only'])
        self.assertEqual(self.store.get_assertion(self.session,self.scope,old_id)['body']['text'],item['content'])
        self.assertEqual(Retrieval(self.store).search(self.session,self.scope,query='Cloudflare',layer='L3')['total'],0)
        self.assertEqual(Retrieval(self.store).search(self.session,self.scope,query='Corrected',layer='L3')['total'],0)
        self.assertEqual(self.f.read('probe',entity='Service')['count'],0)
        reopened=PlatformStore(self.f.f.path)
        try:
            record=LegacyFactTools(reopened).read(self.session,self.scope,instance_id='fixture',action='search',query='Corrected')['results'][0]
            self.assertEqual({k:v for k,v in record.items() if k!='score'},{k:v for k,v in corrected.items() if k!='score'})
            self.assertGreater(record['score'],0);self.assertLessEqual(record['score'],1)
            resolved=LegacyAccess(reopened).resolve(self.session,self.scope,instance_id='fixture',kind='fact',legacy_id='7')
            self.assertEqual(resolved['fact_revision'],2)
        finally:reopened.close()

    def test_metadata_revision_fences_stale_edits_feedback_and_removal(self):
        original=self.item();before=self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0]
        self.update(original,content=None,tags='updated tags')
        new=self.item();self.assertEqual(new['native_revisions'],original['native_revisions'])
        self.assertEqual((new['tags'],new['trust_score'],new['fact_revision']),('updated tags',.8,2))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0],before)
        with self.assertRaises(PlatformError) as exc:self.update(original,tags='stale',operation_id='stale-update')
        self.assertEqual(exc.exception.code,'REVISION_CONFLICT')
        for method,extra in ((self.tools.feedback,{'action':'unhelpful'}),(self.tools.remove,{'reason':'Stale removal'})):
            with self.assertRaises(PlatformError) as exc:
                method(self.session,self.scope,instance_id='fixture',fact_id=7,expected_revisions=original['native_revisions'],
                    operation_id='stale-'+method.__name__,**extra)
            self.assertEqual(exc.exception.code,'REVISION_CONFLICT')
        self.assertTrue(self.update(new,content=None,category='tool',operation_id='fresh')['updated'])

    def test_segment_count_and_full_text_change_without_losing_boundaries(self):
        item=self.item(8);content='new '*4000+' '*16000+' preserved tail'
        self.update(item,content=content)
        result=self.item(8);self.assertEqual(result['content'],content)
        self.assertEqual(len(result['native_revisions']),2)
        self.assertTrue(self.update(result,content='Short corrected claim',operation_id='shorten')['updated'])
        result=self.item(8);self.assertEqual(len(result['native_revisions']),1)
        self.assertEqual(result['fact_revision'],3)
        self.tools.remove(self.session,self.scope,instance_id='fixture',fact_id=8,expected_revisions=result['native_revisions'],
            expected_fact_revision=3,reason='After correction',operation_id='remove-corrected')
        self.assertEqual(self.f.read()['count'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_fact_withdrawal_sources').fetchone()[0],3)

    def test_new_alias_correction_source_is_managed(self):
        added=self.tools.add(self.session,self.scope,instance_id='fixture',content='New alias text',operation_id='add')
        self.update(self.item(added['fact_id']))
        source=self.store.db.execute('SELECT s.* FROM sources s JOIN legacy_fact_edits e ON e.source_id=s.id').fetchone()
        with self.assertRaises(PlatformError) as exc:
            ToolService(self.store,[])._record_source(self.session,self.scope,system=source['system'],external_id=source['external_id'],
                content='Unmanaged overwrite',expected_revision=1,operation_id='overwrite')
        self.assertEqual(exc.exception.code,'CACHE_MANAGED')

    def test_duplicate_and_withdrawn_id_cannot_be_implicitly_merged_or_restored(self):
        before=self.f.f.counts()
        with self.assertRaises(PlatformError) as exc:self.update(content=self.item(8)['content'])
        self.assertEqual(exc.exception.code,'LEGACY_DUPLICATE_REQUIRES_REVIEW')
        self.assertEqual(before,self.f.f.counts())
        item=self.item();self.tools.remove(self.session,self.scope,instance_id='fixture',fact_id=7,
            expected_revisions=item['native_revisions'],reason='Fixture withdrawal',operation_id='remove')
        with self.assertRaises(PlatformError) as exc:self.update(item)
        self.assertEqual(exc.exception.code,'LEGACY_FACT_WITHDRAWN')

    def test_failure_after_new_candidate_rolls_back_source_review_alias_and_receipts(self):
        item=self.item();before=self.f.f.counts();original=self.store.create_assertion
        def interrupted(*args,**kwargs):
            original(*args,**kwargs);raise RuntimeError('Synthetic correction interruption')
        with patch.object(self.store,'create_assertion',side_effect=interrupted):
            with self.assertRaises(RuntimeError):self.update(item)
        self.assertEqual(before,self.f.f.counts());self.assertEqual(self.item(),item)
        for table in ('legacy_fact_edits','legacy_fact_edit_parts','legacy_fact_superseded_sources','review_revisions'):
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)
        self.assertTrue(self.update(item)['updated'])

    def test_shared_claim_stays_on_other_alias_and_original_relation_is_invalidated(self):
        scope=self.store.create_scope(self.f.f.admin,'Shared correction fixture')
        self.store.set_grants(self.f.f.admin,self.session.principal_id,scope,['read','write'])
        OfflineImporter(self.store).import_data(self.f.f.admin,scope,instance_id='shared',data={
            'entities':[{'entity_id':1,'name':'Service','entity_type':'service'},{'entity_id':2,'name':'Host','entity_type':'host'}],
            'facts':[{'fact_id':1,'content':'Same claim'},{'fact_id':2,'content':'Same claim'}],
            'relations':[{'relation_id':1,'source_entity':1,'target_entity':2,'relation':'uses','fact_id':1}]})
        item=self.tools.read(self.session,scope,instance_id='shared',action='list')['facts'][0]
        self.tools.update(self.session,scope,instance_id='shared',fact_id=1,expected_revisions=item['native_revisions'],
            content='New distinct claim',operation_id='correct-shared')
        result=self.tools.read(self.session,scope,instance_id='shared',action='list')['facts']
        self.assertEqual([(row['fact_id'],row['content']) for row in result],[(1,'New distinct claim'),(2,'Same claim')])
        self.assertEqual(Retrieval(self.store).search(self.session,scope,query='uses')['total'],0)
        self.assertEqual(Retrieval(self.store).search(self.session,scope,query='Same claim')['total'],1)

    def test_two_connections_cannot_overwrite_the_same_fact_version(self):
        from concurrent.futures import ThreadPoolExecutor
        item=self.item()
        def change(index):
            store=PlatformStore(self.f.f.path)
            try:
                return LegacyFactTools(store).update(self.session,self.scope,instance_id='fixture',fact_id=7,
                    expected_revisions=item['native_revisions'],expected_fact_revision=1,
                    tags=f'Metadata {index}',operation_id=f'concurrent-edit-{index}')
            except PlatformError as exc:return exc.code
            finally:store.close()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(change,range(2)))
        self.assertEqual(sum(isinstance(result,dict) for result in results),1)
        self.assertIn('REVISION_CONFLICT',results)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_fact_edits').fetchone()[0],1)

    def test_superseded_archive_cannot_run_queued_extraction(self):
        from seraph_platform.archives import SourceArchives
        from seraph_platform.extraction import Extraction
        from seraph_platform.models import ModelConfiguration
        from test_extraction import FixtureLanguage
        from test_model_transport import configuration
        item=self.item();assertion=next(iter(item['native_revisions']))
        source=self.store.get_assertion(self.session,self.scope,assertion)['source_id']
        archived=SourceArchives(self.store).ensure(self.session,self.scope,source,1)
        ModelConfiguration(self.store).configure(self.f.f.admin,self.scope,values=configuration(),expected_revision=0,
            reason='Offline model fixture',operation_id='configure')
        model=FixtureLanguage();extract=Extraction(self.store,transport=model)
        extract.enqueue(self.session,self.scope,source_id=archived,source_revision=1,model_revision=1)
        self.update(item)
        self.assertEqual(extract.run_one(self.session,self.scope)['state'],'failed')
        self.assertEqual(model.calls,0)

    def test_identical_content_reports_existing_fact_without_a_new_version(self):
        item=self.item();before=self.f.f.counts()
        result=self.update(item,content=item['content'])
        self.assertTrue(result['updated']);self.assertFalse(result['changed'])
        self.assertEqual(result['fact_revision'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_fact_edits').fetchone()[0],0)
        for table in ('sources','assertions','outbox'):
            self.assertEqual(before[table],self.f.f.counts()[table])
