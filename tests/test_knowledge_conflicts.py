"""Conflict reports are bounded observations, never automatic adjudication."""
import hashlib
import threading
import unittest
from seraph_platform import PlatformError
from seraph_platform.conflicts import KnowledgeConflicts
from seraph_platform.review import KnowledgeReview
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.client import PlatformClient
import test_platform_core as fixtures


class KnowledgeConflictTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.owner,self.scope=self.f.store,self.f.admin,self.f.scope
        self.subject=self.f.entity()['entity_id']
        self.target=self.f.entity(external_key='target')['entity_id']
        self.conflicts=KnowledgeConflicts(self.store);self.counter=0

    def add(self,polarity='positive',**changes):
        self.counter+=1
        body=dict(text='Claim '+str(self.counter),subject_id=self.subject,predicate='supports',
            object_entity_id=self.target,polarity=polarity)
        body.update(changes)
        if body.get('object_value') is not None:body.pop('object_entity_id',None)
        source=self.f.source(external_id='source-'+str(self.counter))
        assertion=self.store.create_assertion(self.owner,self.scope,body=body,source_id=source['source_id'],
            source_revision=1,operation_id=self.f.op())
        return assertion['assertion_id'],source

    def find(self,**changes):return self.conflicts.find(self.f.agent,self.scope,**changes)

    def accept(self,key):
        self.store.accept(self.owner,self.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Fixture acceptance',operation_id=self.f.op())

    def test_exact_opposites_keep_versions_evidence_and_do_not_write(self):
        positive,_=self.add();negative,_=self.add('negative')
        before=self.f.counts();changes=self.store.db.total_changes
        result=self.find();pair=result['items'][0]
        self.assertEqual((pair['positive']['assertion_id'],pair['negative']['assertion_id']),(positive,negative))
        self.assertEqual(pair['positive']['revision'],1);self.assertTrue(pair['negative']['evidence'])
        self.assertFalse(pair['verified_contradiction']);self.assertIsNone(pair['positive']['confidence'])
        self.assertFalse(result['automatic_changes']);self.assertFalse(result['absence_proves_consistency'])
        self.assertEqual(before,self.f.counts());self.assertEqual(changes,self.store.db.total_changes)

    def test_similar_words_different_objects_predicates_and_context_do_not_make_pairs(self):
        self.add(text='same words')
        self.add('negative',text='same words',predicate='different')
        self.add('negative',text='same words',object_entity_id=self.subject)
        self.add('negative',text='same words',qualifiers={'environment':'test'})
        self.add('negative',text='same words',episode_id='different-episode')
        self.f.assertion(body={'text':'same words','polarity':'negative'})
        self.assertEqual(self.find()['count'],0)
        self.assertFalse(self.find()['text_only_examined'])

    def test_typed_values_are_exact_and_multiple_positive_values_are_not_single_valued(self):
        self.add(object_value={'type':'number','value':1})
        self.add('negative',object_value={'type':'string','value':'1'})
        self.add(object_value={'type':'number','value':2})
        self.assertEqual(self.find()['count'],0)
        self.add('negative',object_value={'type':'number','value':1})
        self.assertEqual(self.find()['count'],1)

    def test_stale_and_inactive_sources_and_review_holds_are_not_used(self):
        self.add();negative,source=self.add('negative')
        self.assertEqual(self.find()['count'],1)
        KnowledgeReview(self.store).feedback(self.f.agent,self.scope,negative,assertion_revision=1,
            kind='uncertain',reason='Fixture verification',operation_id='hold')
        self.assertEqual(self.find()['count'],0)
        self.add('negative',predicate='future',valid_from='2099-01-01T00:00:00Z')
        self.add(predicate='future')
        self.add('negative',predicate='expired',valid_until='1969-01-01T00:00:00Z')
        self.add(predicate='expired')
        self.add(predicate='stale');_,stale=self.add('negative',predicate='stale')
        self.store.record_source(self.owner,self.scope,system='fixture',external_id='source-'+str(self.counter),
            content='Source was replaced',expected_revision=1,operation_id='replace-source')
        self.assertEqual(self.find()['count'],0)

    def test_l3_uses_accepted_revisions_and_l2_current_revisions(self):
        positive,source=self.add();negative,_=self.add('negative')
        self.assertEqual(self.find(layer='L3')['count'],0)
        self.accept(positive);self.accept(negative)
        self.store.revise_assertion(self.owner,self.scope,positive,body=dict(text='Current proposal',
            subject_id=self.subject,predicate='different',object_entity_id=self.target),
            source_id=source['source_id'],source_revision=1,expected_revision=1,
            reason='Candidate change',operation_id='new-candidate')
        self.assertEqual(self.find()['count'],0)
        pair=self.find(layer='L3')['items'][0]
        self.assertEqual((pair['positive']['revision'],pair['positive']['current_revision']),(1,2))

    def test_limit_truncation_determinism_and_entity_filter(self):
        for predicate in ('one','two','three'):
            self.add(predicate=predicate);self.add('negative',predicate=predicate)
        first=self.find(limit=2)
        self.assertEqual(first,self.find(limit=2));self.assertTrue(first['truncated'])
        self.assertEqual(first['count'],2)
        self.assertFalse(self.find(limit=3)['truncated'])
        self.assertEqual(self.find(entity_id=self.target)['count'],3)
        unrelated=self.f.entity(external_key='unrelated')['entity_id']
        self.assertEqual(self.find(entity_id=unrelated)['count'],0)

    def test_bad_arguments_scope_and_revoked_read_permission_fail(self):
        for changes in ({'layer':'all'},{'limit':True},{'limit':101},{'entity_id':''},{'entity_id':'missing'}):
            with self.assertRaises(PlatformError):self.find(**changes)
        with self.assertRaises(PlatformError):self.conflicts.find(self.f.agent,self.f.private)
        self.store.set_grants(self.owner,self.f.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.find()

    def test_complete_large_claims_fail_instead_of_silently_dropping_evidence(self):
        for index in range(20):
            for polarity in ('positive','negative'):
                self.add(polarity,predicate='p'+str(index),text='x'*20000)
        with self.assertRaises(PlatformError) as caught:self.find(limit=20)
        self.assertEqual(caught.exception.code,'CONFLICT_RESPONSE_TOO_LARGE')
        self.assertEqual(self.find(limit=1)['count'],1)

    def test_authenticated_tool_description_and_candidate_response(self):
        self.add();self.add('negative')
        token='synthetic-conflicts-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.agent.principal_id,
            frozenset({self.scope}),self.store.clock()+3600)
        server=local_server(ToolService(self.store,[credential]))
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient(f'http://127.0.0.1:{server.server_port}',self.scope,'secret://fixture',lambda _:token)
            schema=next(item for item in client.tools()['tools'] if item['name']=='knowledge_conflicts')
            self.assertIn('not verified contradictions',schema['description'])
            self.assertEqual(client.call('knowledge_conflicts',{})['count'],1)
        finally:server.shutdown();thread.join(5);server.server_close()
