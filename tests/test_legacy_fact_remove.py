"""Logical fact withdrawal, shared provenance and non-resurrection regression tests."""
import sqlite3
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.legacy_fact_tools import LegacyFactTools
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.importer import OfflineImporter
from seraph_platform.retrieval import Retrieval
from seraph_platform.review import KnowledgeReview
from seraph_platform.archives import SourceArchives
import test_legacy_fact_tools as fixtures


class LegacyRemoveTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LegacyFactReadTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session,self.scope=self.f.store,self.f.session,self.f.scope
        self.tools=LegacyFactTools(self.store)

    def remove(self,fact_id=7,**changes):
        item=next(row for row in self.f.read()['facts'] if row['fact_id']==fact_id)
        args=dict(instance_id='fixture',fact_id=fact_id,expected_revisions=item['native_revisions'],
            reason='Explicit fixture withdrawal',operation_id='remove')
        args.update(changes)
        return self.tools.remove(self.session,self.scope,**args)

    def test_withdrawal_preserves_identity_history_and_replays_after_restart(self):
        item=self.f.read()['facts'][0];before=self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0]
        result=self.remove();self.assertTrue(result['removed']);self.assertEqual(result['held_revisions'],1)
        self.assertEqual([row['fact_id'] for row in self.f.read()['facts']],[8])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0],before)
        store=PlatformStore(self.f.f.path)
        try:
            again=LegacyFactTools(store).remove(self.session,self.scope,instance_id='fixture',fact_id=7,
                expected_revisions=item['native_revisions'],reason='Explicit fixture withdrawal',operation_id='remove')
            self.assertEqual(again,result)
            mapping=LegacyAccess(store).resolve(self.session,self.scope,instance_id='fixture',kind='fact',legacy_id='7')
            self.assertTrue(mapping['withdrawn']);self.assertTrue(mapping['targets'])
        finally:store.close()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.transaction():self.store.db.execute('DELETE FROM legacy_fact_withdrawals')
        with self.assertRaises(PlatformError) as exc:
            self.tools.feedback(self.session,self.scope,instance_id='fixture',fact_id=7,action='helpful',
                expected_revisions=item['native_revisions'],operation_id='after-withdrawal')
        self.assertEqual(exc.exception.code,'LEGACY_FACT_WITHDRAWN')

    def test_readd_gets_new_id_but_cannot_resurrect_accepted_revision(self):
        item=self.f.read()['facts'][0];assertion=next(iter(item['native_revisions']))
        self.store.accept(self.f.f.admin,self.scope,assertion,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Fixture historical acceptance',operation_id='accept')
        self.remove()
        added=self.tools.add(self.session,self.scope,instance_id='fixture',content=item['content'],operation_id='re-add')
        self.assertEqual(added['fact_id'],9);self.assertFalse(added['retrieval_eligible_at_write'])
        self.assertEqual(Retrieval(self.store).search(self.session,self.scope,query='Cloudflare',layer='L3')['total'],0)
        self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(assertion,)).fetchone()[0],1)
        retry=self.tools.remove(self.session,self.scope,instance_id='fixture',fact_id=7,
            expected_revisions=item['native_revisions'],reason='Explicit fixture withdrawal',operation_id='remove')
        self.assertTrue(retry['removed'])
        self.assertFalse(LegacyAccess(self.store).resolve(self.session,self.scope,instance_id='fixture',kind='fact',legacy_id='9')['withdrawn'])

    def test_shared_assertion_keeps_independent_fact_source(self):
        scope=self.store.create_scope(self.f.f.admin,'Shared fact sources')
        self.store.set_grants(self.f.f.admin,self.session.principal_id,scope,['read','write'])
        OfflineImporter(self.store).import_data(self.f.f.admin,scope,instance_id='shared',data={'entities':[],
            'facts':[{'fact_id':1,'content':'Shared original claim'},{'fact_id':2,'content':'Shared original claim'}]})
        items=self.tools.read(self.session,scope,instance_id='shared',action='list')['facts']
        self.assertEqual(items[0]['native_revisions'],items[1]['native_revisions'])
        result=self.tools.remove(self.session,scope,instance_id='shared',fact_id=1,
            expected_revisions=items[0]['native_revisions'],reason='One origin withdrawn',operation_id='withdraw-one')
        self.assertEqual(result['held_revisions'],0)
        self.assertEqual([row['fact_id'] for row in self.tools.read(self.session,scope,instance_id='shared',action='list')['facts']],[2])
        self.assertEqual(Retrieval(self.store).search(self.session,scope,query='Shared original')['total'],1)

    def test_all_parts_and_derived_accepted_history_are_held(self):
        item=self.f.read()['facts'][1];assertion=next(iter(item['native_revisions']))
        origin=self.store.get_assertion(self.session,self.scope,assertion)['source_id']
        archive=SourceArchives(self.store).ensure(self.session,self.scope,origin,1)
        derived=self.store.create_assertion(self.session,self.scope,body={'text':'Derived long term claim'},
            source_id=archive,source_revision=1,operation_id='derived')['assertion_id']
        self.store.accept(self.f.f.admin,self.scope,derived,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Historical derived acceptance',operation_id='accept-derived')
        source=self.store.record_source(self.session,self.scope,system='fixture.independent',external_id='new',
            content='A corrected independent claim',operation_id='independent')
        self.store.revise_assertion(self.session,self.scope,derived,body={'text':'A corrected independent claim'},
            source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Correction',operation_id='correct')
        with self.store.transaction():
            KnowledgeReview(self.store)._write(self.f.f.admin,self.scope,derived,2,'verified',.9,
                'Independent current revision verified',[{'source_id':source['source_id'],'source_revision':1}],'current-verified')
        result=self.remove(8);self.assertEqual(result['held_revisions'],3)
        current_review=KnowledgeReview(self.store).get(self.session,self.scope,derived)
        self.assertEqual((current_review['status'],current_review['confidence']),('verified',.9))
        self.assertEqual(Retrieval(self.store).search(self.session,self.scope,query='Derived',layer='L3')['total'],0)
        self.assertEqual(Retrieval(self.store).search(self.session,self.scope,query='corrected independent')['total'],1)
        self.assertEqual(self.store.db.execute('SELECT status FROM review_revisions WHERE assertion_id=? AND assertion_revision=1',(derived,)).fetchone()[0],'needs_review')

    def test_interruption_rolls_back_withdrawal_and_every_review(self):
        original=KnowledgeReview._write
        def fail_after(instance,*args,**kwargs):
            original(instance,*args,**kwargs);raise RuntimeError('Synthetic withdrawal interruption')
        with patch.object(KnowledgeReview,'_write',autospec=True,side_effect=fail_after):
            with self.assertRaises(RuntimeError):self.remove(8)
        self.assertEqual(self.f.read()['count'],2)
        for table in ('legacy_fact_withdrawals','review_revisions'):
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)
        self.assertTrue(self.remove(8)['removed'])

    def test_changed_or_missing_parts_and_scope_fail_before_withdrawal(self):
        item=self.f.read()['facts'][1];part,version=next(iter(item['native_revisions'].items()))
        for changes in ({'expected_revisions':{part:version}}, {'expected_revisions':{part:99}}, {'instance_id':'unknown'}):
            with self.assertRaises(PlatformError):self.remove(8,**changes)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_fact_withdrawals').fetchone()[0],0)

    def test_new_alias_withdrawal_blocks_already_queued_archive_extraction(self):
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.extraction import Extraction
        from test_model_transport import configuration
        from test_extraction import FixtureLanguage
        added=self.tools.add(self.session,self.scope,instance_id='fixture',content='A queued source claim',operation_id='queued-add')
        ModelConfiguration(self.store).configure(self.f.f.admin,self.scope,values=configuration(),expected_revision=0,
            reason='Offline model fixture',operation_id='configure')
        source=self.store.db.execute('SELECT source_id FROM legacy_tool_facts WHERE fact_id=?',(added['fact_id'],)).fetchone()[0]
        archived=SourceArchives(self.store).ensure(self.session,self.scope,source,1)
        transport=FixtureLanguage();extraction=Extraction(self.store,transport=transport)
        extraction.enqueue(self.session,self.scope,source_id=archived,source_revision=1,model_revision=1)
        self.remove(added['fact_id'])
        self.assertEqual(extraction.run_one(self.session,self.scope)['state'],'failed')
        self.assertEqual(transport.calls,0)

    def test_imported_relation_fact_reference_is_dependency_not_independent_evidence(self):
        scope=self.store.create_scope(self.f.f.admin,'Fact relation fixture')
        self.store.set_grants(self.f.f.admin,self.session.principal_id,scope,['read','write'])
        OfflineImporter(self.store).import_data(self.f.f.admin,scope,instance_id='relations',data={
            'entities':[{'entity_id':1,'name':'Service','entity_type':'service'},{'entity_id':2,'name':'Host','entity_type':'host'}],
            'facts':[{'fact_id':1,'content':'Service uses Host'}],
            'relations':[{'relation_id':5,'source_entity':1,'target_entity':2,'relation':'uses','fact_id':1}]})
        item=self.tools.read(self.session,scope,instance_id='relations',action='list')['facts'][0]
        self.assertEqual(Retrieval(self.store).search(self.session,scope,query='uses')['total'],2)
        result=self.tools.remove(self.session,scope,instance_id='relations',fact_id=1,
            expected_revisions=item['native_revisions'],reason='Fact and dependent relationship withdrawn',operation_id='remove-relation-fact')
        self.assertEqual(result['held_revisions'],2)
        self.assertEqual(Retrieval(self.store).search(self.session,scope,query='uses')['total'],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_fact_withdrawal_sources WHERE scope_id=?',(scope,)).fetchone()[0],2)
