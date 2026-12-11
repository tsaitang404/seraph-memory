"""Real entity commands invalidate endpoint reviews across cached reads and native jobs."""
import unittest
from unittest.mock import patch
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.retrieval import Retrieval
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform import PlatformError
import test_endpoint_review_lifecycle as fixtures


class EndpointReviewEntityEditTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.EndpointReviewLifecycleTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.aid=self.h.aid
        # This retained review witness is not the literal endpoint of the current body.
        self.witness=self.h.h.h.ids['root'];self.views=KnowledgeViews(self.store)
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','work'])

    def change(self,kind='name'):
        old=self.store.get_entity(self.f.admin,self.f.scope,self.witness)
        if kind=='type':return self.store.retype_entity(self.f.admin,self.f.scope,self.witness,type_key='service',
            expected_revision=old['current_revision'],reason='Synthetic reviewed witness type correction',operation_id='entity-witness-type')
        return self.store.revise_entity(self.f.admin,self.f.scope,self.witness,name='Synthetic corrected witness',description='Synthetic metadata correction',
            expected_revision=old['current_revision'],reason='Synthetic reviewed witness metadata correction',operation_id='entity-witness-name')

    def search(self,api,layer='L2'):
        return api.search(self.f.agent,self.f.scope,query='relationship',layer=layer)

    def test_rename_invalidates_inherited_review_immediately_without_rewriting_manual_score(self):
        self.h.h.inherit();before=self.h.state();self.change()
        read_changes=self.store.db.total_changes
        self.assertFalse(self.h.h.dependencies(3)['applicable'])
        self.assertEqual(self.search(Retrieval(self.store))['total'],0)
        self.assertEqual(self.search(Retrieval(self.store),'L3')['total'],0)
        self.assertEqual(self.h.state(),before)
        self.assertEqual(self.store.db.total_changes,read_changes)

    def test_retype_invalidates_review_and_keeps_historical_entity_type(self):
        old=self.store.get_entity(self.f.admin,self.f.scope,self.witness);self.change('type')
        self.assertEqual(self.store.get_entity(self.f.admin,self.f.scope,self.witness,1)['type_key'],old['type_key'])
        self.assertFalse(self.h.h.dependencies(2)['applicable'])
        self.assertEqual(self.search(Retrieval(self.store),'L3')['total'],0)

    def test_warm_l2_and_l3_projection_do_not_recall_changed_witness(self):
        reader=self.store.open_reader();self.addCleanup(reader.close)
        api=Retrieval(reader,result_projection=True,l3_projection=True)
        for layer in ('L2','L3'):
            self.assertEqual(self.search(api,layer)['total'],1);self.assertEqual(self.search(api,layer)['total'],1)
        self.change()
        for layer in ('L2','L3'):self.assertEqual(self.search(api,layer)['total'],0)
        self.assertEqual(reader.db.total_changes,0)

    def test_graph_detail_and_sync_agree_after_witness_edit(self):
        self.change();changes=self.store.db.total_changes
        detail=self.views.detail(self.f.agent,self.f.scope,assertion_id=self.aid)
        self.assertFalse(detail['endpoint_dependencies']['applicable'])
        edges=[e for e in self.views.graph(self.f.agent,self.f.scope)['edges'] if e['assertion_id']==self.aid]
        self.assertEqual(len(edges),1);self.assertEqual(edges[0]['layer'],'L2')
        self.assertFalse(edges[0]['endpoint_dependencies']['applicable'])
        subject=detail['record']['body']['subject_id']
        document=TriliumMapping(self.store).snapshot(self.f.agent,self.f.scope,subject)['document']
        self.assertEqual(document['assertions'][self.aid]['status'],'disputed')
        self.assertEqual(self.store.db.total_changes,changes)

    def test_entity_event_pauses_automatic_confidence_before_scheduling_fresh_verification(self):
        self.h.automated();old=self.h.state();self.change()
        for _ in range(80):
            result=self.h.h.promotion.run_one(self.f.admin,self.f.scope)
            if result['state']=='idle':break
        else:self.fail('Synthetic promotion queue did not settle')
        state=self.h.state();self.assertEqual(state['status'],'needs_review');self.assertIsNone(state['confidence'])
        self.assertGreater(state['review_revision'],old['review_revision'])
        historical=self.store.db.execute('SELECT confidence FROM review_revisions WHERE assertion_id=? AND revision=?',(self.aid,old['review_revision'])).fetchone()[0]
        self.assertEqual(historical,1)

    def test_failed_entity_edit_does_not_invalidate_approval_or_cached_recall(self):
        reader=self.store.open_reader();self.addCleanup(reader.close)
        api=Retrieval(reader,result_projection=True);self.assertEqual(self.search(api)['total'],1)
        with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic entity event failure')):
            with self.assertRaises(RuntimeError):self.change()
        self.assertTrue(self.h.h.dependencies(2)['applicable']);self.assertEqual(self.search(api)['total'],1)

    def isolate_acceptance(self,keep=True):
        from seraph_platform.knowledge_lifecycle import KnowledgeLifecycle
        lifecycle=KnowledgeLifecycle(self.store)
        others=self.store.db.execute("SELECT assertion_id FROM acceptances WHERE scope_id=? AND (?=0 OR assertion_id!=?) AND status='accepted'",(self.f.scope,int(keep),self.aid)).fetchall()
        for row in others:
            plan=lifecycle.preview(self.f.admin,self.f.scope,assertion_id=row['assertion_id'])
            lifecycle.apply(self.f.admin,self.f.scope,assertion_id=row['assertion_id'],expected_assertion_revision=plan['assertion_revision'],
                expected_acceptance_revision=plan['acceptance_revision'],plan_digest=plan['plan_digest'],reason='Synthetic isolate one accepted dependency',operation_id='isolate:'+row['assertion_id'])

    def test_write_only_cannot_change_a_witness_required_by_accepted_endpoint_review(self):
        self.isolate_acceptance()
        body=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['body']
        self.assertNotIn(self.witness,(body.get('subject_id'),body.get('object_entity_id')))
        changes=self.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            self.store.revise_entity(self.f.agent,self.f.scope,self.witness,name='Unreviewed witness edit',description='',expected_revision=1,
                reason='Synthetic restricted witness correction',operation_id='restricted-witness-edit')
        self.assertEqual(error.exception.code,'NOT_FOUND')
        self.assertEqual(self.store.db.total_changes,changes)

    def test_witness_retype_and_graph_edit_use_same_accepted_review_gate(self):
        self.isolate_acceptance();changes=self.store.db.total_changes
        for action in ('type','graph'):
            with self.subTest(action=action),self.assertRaises(PlatformError) as error:
                if action=='type':self.store.retype_entity(self.f.agent,self.f.scope,self.witness,type_key='service',expected_revision=1,
                    reason='Synthetic restricted witness type',operation_id='restricted-witness-type')
                else:self.views.entity_edit(self.f.agent,self.f.scope,entity_id=self.witness,name='Restricted graph edit',description='',type_key='host',tags=[],
                    expected_revision=1,expected_tags_revision=0,reason='Synthetic restricted graph edit',operation_id='restricted-witness-graph')
            self.assertEqual(error.exception.code,'NOT_FOUND')
        self.assertEqual(self.store.db.total_changes,changes)

    def test_inherited_review_witness_is_protected_for_accepted_descendant(self):
        self.h.h.inherit();self.isolate_acceptance()
        accepted=self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0]
        self.assertEqual(accepted,3)
        with self.assertRaises(PlatformError):self.store.revise_entity(self.f.agent,self.f.scope,self.witness,name='Restricted inherited witness',description='',
            expected_revision=1,reason='Synthetic restricted inherited review',operation_id='restricted-inherited-witness')

    def test_review_witness_of_withdrawn_knowledge_remains_editable_without_accept(self):
        self.isolate_acceptance(keep=False)
        result=self.store.revise_entity(self.f.agent,self.f.scope,self.witness,name='Withdrawn knowledge witness corrected',description='',expected_revision=1,
            reason='Synthetic independent correction after withdrawal',operation_id='withdrawn-witness-edit')
        self.assertEqual(result['revision'],2)
