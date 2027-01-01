from concurrent.futures import ThreadPoolExecutor
import unittest
import hashlib
import threading
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_fact_tools import LegacyFactTools
from seraph_platform.review import KnowledgeReview
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.client import PlatformClient
import test_platform_core as fixtures


class LegacyFactReadTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session,self.scope=self.f.store,self.f.agent,self.f.scope
        self.content='x'*16000+' complete tail'
        OfflineImporter(self.store).import_data(self.f.admin,self.scope,instance_id='fixture',data={
            'entities':[{'entity_id':1,'name':'Service','entity_type':'service'}, {'entity_id':2,'name':'Host','entity_type':'host'}],
            'facts':[{'fact_id':7,'content':'Cloudflare deployed service','category':'project','tags':'infra','trust_score':.8},
                     {'fact_id':8,'content':self.content,'category':'tool','trust_score':.2}],
            'fact_entities':[{'fact_id':7,'entity_id':1},{'fact_id':7,'entity_id':2},{'fact_id':8,'entity_id':2}]})
        self.reader=LegacyFactTools(self.store)

    def read(self,action='list',**changes):
        return self.reader.read(self.session,self.scope,instance_id='fixture',action=action,**changes)

    def test_integer_ids_full_chunk_reassembly_filters_and_no_side_effects(self):
        before=self.f.counts()
        result=self.read();self.assertEqual([row['fact_id'] for row in result['facts']],[7,8])
        self.assertEqual(result['facts'][1]['content'],self.content)
        self.assertEqual(len(result['facts'][1]['native_revisions']),2)
        self.assertEqual(result['facts'][0]['trust_score'],.8)
        self.assertEqual(self.read(category='project')['count'],1)
        self.assertEqual(self.read(min_trust=.5)['facts'][0]['fact_id'],7)
        self.assertEqual(self.read('search',query='cloudflare deployed')['results'][0]['fact_id'],7)
        self.assertEqual(before,self.f.counts())

    def test_exact_entity_probe_and_and_membership(self):
        self.assertEqual(self.read('probe',entity='Host')['count'],2)
        self.assertEqual(self.read('reason',entities=['Host','Service'])['results'][0]['fact_id'],7)
        self.store.create_entity(self.f.admin,self.scope,namespace='fixture.other',external_key='other',
            type_key='service',name='SERVICE',operation_id='ambiguous')
        with self.assertRaises(PlatformError) as caught:self.read('probe',entity='Service')
        self.assertEqual(caught.exception.code,'LEGACY_ENTITY_AMBIGUOUS')

    def test_one_ineligible_chunk_withholds_whole_fact(self):
        item=self.read()['facts'][1]
        assertion,revision=list(item['native_revisions'].items())[-1]
        KnowledgeReview(self.store).feedback(self.session,self.scope,assertion,assertion_revision=revision,
            kind='uncertain',reason='Synthetic hold',operation_id='hold')
        self.assertEqual([row['fact_id'] for row in self.read()['facts']],[7])

    def test_individually_edited_chunk_cannot_be_guessed_as_whole_legacy_fact(self):
        item=self.read()['facts'][1]
        assertion,revision=next(iter(item['native_revisions'].items()))
        source=self.store.record_source(self.f.admin,self.scope,system='fixture.correction',external_id='edit',
            content='Edited segment',operation_id='edit-source')
        self.store.revise_assertion(self.f.admin,self.scope,assertion,body={'text':'Edited segment'},
            source_id=source['source_id'],source_revision=1,expected_revision=revision,
            reason='Fixture correction',operation_id='edit-chunk')
        with self.assertRaises(PlatformError) as caught:self.read()
        self.assertEqual(caught.exception.code,'LEGACY_CHUNK_EDIT_NEEDS_REVIEW')

    def test_authorization_and_instance_cannot_be_bypassed(self):
        with self.assertRaises(PlatformError):
            self.reader.read(self.session,self.f.private,instance_id='fixture',action='list')
        self.store.set_grants(self.f.admin,self.session.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.read()

    def test_authenticated_http_descriptor_and_legacy_result_shape(self):
        token='synthetic-legacy-transport-token'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,
            frozenset({self.scope}),self.store.clock()+3600)
        server=local_server(ToolService(self.store,[credential]))
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient(f'http://127.0.0.1:{server.server_port}',self.scope,'secret://fixture',lambda _:token)
            schema=next(tool['inputSchema'] for tool in client.tools()['tools'] if tool['name']=='legacy_fact_read')
            self.assertEqual(schema['properties']['entities']['type'],['array','null'])
            self.assertIn('number',schema['properties']['min_trust']['type'])
            result=client.call('legacy_fact_read',dict(instance_id='fixture',action='reason',entities=['Host','Service']))
            self.assertEqual(result['results'][0]['fact_id'],7)
            self.assertTrue(result['historical_trust_is_not_confidence'])
            feedback=client.call('legacy_fact_feedback',dict(instance_id='fixture',fact_id=7,action='helpful',
                expected_revisions=result['results'][0]['native_revisions'],operation_id='http-feedback'))
            self.assertFalse(feedback['confidence_increased'])
        finally:server.shutdown();thread.join(5);server.server_close()

    def test_authenticated_legacy_scan_allows_adjudication_and_sync_writes(self):
        from seraph_platform.plugin_worker import NativePluginWorker
        from seraph_platform.retrieval import Retrieval
        from seraph_platform.verification import Verification

        writer = self.f.open_store()
        writer.db.execute('PRAGMA busy_timeout=50')
        adjudication_job = self.f.job(kind='knowledge.adjudicate')
        token = 'synthetic-legacy-contention-token'
        credential = Credential(hashlib.sha256(token.encode()).hexdigest(), self.session.principal_id,
                                frozenset({self.scope}), self.store.clock()+3600)
        server = local_server(ToolService(self.store, [credential]))
        server_thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        server_thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server_thread.join, 5)
        self.addCleanup(server.shutdown)
        client = PlatformClient(f'http://127.0.0.1:{server.server_port}', self.scope, 'secret://fixture',
                                lambda _: token)
        entered, release = threading.Event(), threading.Event()
        original = Retrieval._eligible

        def pause_scan(retrieval, *args, **kwargs):
            if retrieval.store is self.store:
                entered.set()  # The import lookup has already opened the snapshot.
                if not release.wait(5):
                    raise AssertionError('The test did not release the legacy scan')
            return original(retrieval, *args, **kwargs)

        with patch.object(Retrieval, '_eligible', pause_scan), ThreadPoolExecutor(max_workers=1) as executor:
            response = executor.submit(client.call, 'legacy_fact_read',
                                       {'instance_id': 'fixture', 'action': 'search', 'query': 'cloudflare'})
            try:
                self.assertTrue(entered.wait(5), 'The legacy HTTP request did not reach the scan')
                with self.subTest(consumer='adjudication'):
                    claim = Verification(writer).claim(self.f.admin, self.scope, stage='adjudicate')
                    assert claim is not None
                    self.assertEqual(claim['id'], adjudication_job['id'])
                with self.subTest(consumer='sync'):
                    worker = NativePluginWorker(writer, resolver=lambda _: None)
                    worker.step(self.f.admin, self.scope)
                    self.assertIsNotNone(worker._state(self.f.admin, self.scope, 'last_step', None))
            finally:
                release.set()
            self.assertEqual([item['fact_id'] for item in response.result(timeout=5)['results']], [7])

    def test_feedback_replay_no_confidence_boost_and_negative_holds_complete_fact(self):
        first,long=self.read()['facts']
        args=dict(instance_id='fixture',fact_id=7,action='helpful',expected_revisions=first['native_revisions'],operation_id='helpful')
        result=self.reader.feedback(self.session,self.scope,**args)
        self.assertEqual(result,self.reader.feedback(self.session,self.scope,**args))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM knowledge_feedback').fetchone()[0],1)
        self.assertFalse(result['confidence_increased'])
        self.assertEqual(self.read()['facts'][0]['trust_score'],.8)
        negative=self.reader.feedback(self.session,self.scope,instance_id='fixture',fact_id=8,action='unhelpful',
            expected_revisions=long['native_revisions'],operation_id='unhelpful')
        self.assertTrue(negative['review_required'])
        self.assertEqual(len(negative['results']),2)
        self.assertEqual([item['fact_id'] for item in self.read()['facts']],[7])

    def test_stale_feedback_rejects_every_part_without_new_feedback(self):
        item=self.read()['facts'][1]
        assertion,version=next(iter(item['native_revisions'].items()))
        source=self.store.record_source(self.f.admin,self.scope,system='fixture.correct',external_id='s',
            content='New content',operation_id='feedback-new-source')
        self.store.revise_assertion(self.f.admin,self.scope,assertion,body={'text':'New content'},
            source_id=source['source_id'],source_revision=1,expected_revision=version,
            reason='Fixture',operation_id='feedback-new-body')
        with self.assertRaises(PlatformError) as caught:
            self.reader.feedback(self.session,self.scope,instance_id='fixture',fact_id=8,action='unhelpful',
                expected_revisions=item['native_revisions'],operation_id='stale-feedback')
        self.assertEqual(caught.exception.code,'REVISION_CONFLICT')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM knowledge_feedback').fetchone()[0],0)

    def test_interrupted_multi_part_feedback_rolls_back_every_effect(self):
        item=self.read()['facts'][1]
        original=KnowledgeReview.feedback
        def fail_after(instance,*args,**kwargs):
            original(instance,*args,**kwargs)
            raise RuntimeError('Synthetic feedback interruption')
        with patch.object(KnowledgeReview,'feedback',autospec=True,side_effect=fail_after):
            with self.assertRaises(RuntimeError):
                self.reader.feedback(self.session,self.scope,instance_id='fixture',fact_id=8,action='unhelpful',
                    expected_revisions=item['native_revisions'],operation_id='interrupted-feedback')
        for table in ('knowledge_feedback','review_revisions','jobs'):
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)
        self.assertEqual(self.read()['count'],2)
