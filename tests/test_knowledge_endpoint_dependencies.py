"""Audit views expose live inherited admission without rewriting historical decisions."""
import unittest
from unittest.mock import patch
from seraph_platform.knowledge_views import KnowledgeViews
import test_endpoint_review_read_admission as fixtures


class KnowledgeEndpointDependenciesTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.EndpointReviewReadAdmissionTests()
        self.addCleanup(self.h.doCleanups)
        self.h.setUp()
        self.views=KnowledgeViews(self.h.store)

    def detail(self,version=None):
        return self.views.detail(self.h.f.agent,self.h.f.scope,assertion_id=self.h.aid,assertion_revision=version)

    def test_inherited_dependency_is_visible_before_background_reassessment(self):
        self.h.h.inherit();self.h.h.revoke()
        before=self.h.store.db.total_changes
        data=self.detail()
        self.assertFalse(data['endpoint_review']['recorded'])
        dependency=data['endpoint_dependencies']
        self.assertEqual(dependency['assertion_id'],self.h.aid)
        self.assertEqual(dependency['assertion_revision'],3)
        self.assertEqual(dependency['required_revisions'],[2])
        self.assertEqual(dependency['inactive_revisions'],[2])
        self.assertFalse(dependency['applicable'])
        self.assertEqual(data['review']['confidence'],1)
        self.assertEqual(data['acceptance']['status'],'accepted')
        rows=self.views.list(self.h.f.agent,self.h.f.scope)['items']
        row=next(r for r in rows if r['assertion_id']==self.h.aid)
        self.assertEqual(row['endpoint_dependencies'],dependency)
        self.assertEqual(row['review']['status'],'verified')
        self.assertEqual(self.h.store.db.total_changes,before)

    def test_selected_history_does_not_borrow_independent_current_admission(self):
        self.h.test_fresh_independent_l2_is_preserved_when_old_accepted_revision_is_blocked()
        current=self.detail();old=self.detail(2)
        self.assertTrue(current['endpoint_dependencies']['applicable'])
        self.assertEqual(current['endpoint_dependencies']['required_revisions'],[])
        self.assertFalse(old['endpoint_dependencies']['applicable'])
        self.assertEqual(old['endpoint_dependencies']['assertion_revision'],2)
        self.assertEqual(old['record']['current_revision'],3)

    def test_protected_record_does_not_expose_dependency_metadata(self):
        with patch('seraph_platform.knowledge_views.credential_like',return_value=True):
            data=self.detail()
            self.assertTrue(data['protected_content'])
            self.assertIsNone(data['endpoint_dependencies'])
            rows=self.views.list(self.h.f.agent,self.h.f.scope)['items']
            self.assertTrue(rows)
            self.assertTrue(all(row['endpoint_dependencies'] is None for row in rows))

    def test_active_dependency_is_metadata_only_and_reader_does_not_write(self):
        reader=self.h.store.open_reader();self.addCleanup(reader.close)
        data=KnowledgeViews(reader).detail(self.h.f.agent,self.h.f.scope,assertion_id=self.h.aid)
        self.assertTrue(data['endpoint_dependencies']['applicable'])
        self.assertTrue(data['endpoint_dependencies']['metadata_only'])
        self.assertEqual(data['endpoint_dependencies']['schema'],'seraph.endpoint-review-dependencies/1')
        self.assertEqual(reader.db.total_changes,0)

    def test_graph_stale_inherited_edge_is_a_candidate_with_exact_dependency(self):
        self.h.h.inherit();self.h.h.revoke();before=self.h.store.db.total_changes
        graph=self.views.graph(self.h.f.agent,self.h.f.scope)
        edges=[edge for edge in graph['edges'] if edge['assertion_id']==self.h.aid]
        self.assertEqual(len(edges),1)
        self.assertEqual((edges[0]['revision'],edges[0]['layer'],edges[0]['status']),(3,'L2','candidate'))
        self.assertFalse(edges[0]['endpoint_dependencies']['applicable'])
        self.assertEqual(edges[0]['endpoint_dependencies']['inactive_revisions'],[2])
        accepted_only=self.views.graph(self.h.f.agent,self.h.f.scope,include_candidates=False)
        self.assertFalse(any(edge['assertion_id']==self.h.aid for edge in accepted_only['edges']))
        self.assertEqual(self.h.store.db.total_changes,before)

    def test_graph_independent_current_and_inactive_historical_acceptance_do_not_mix(self):
        self.h.test_fresh_independent_l2_is_preserved_when_old_accepted_revision_is_blocked()
        graph=self.views.graph(self.h.f.agent,self.h.f.scope)
        edges=[edge for edge in graph['edges'] if edge['assertion_id']==self.h.aid]
        self.assertEqual(len(edges),1)
        self.assertEqual((edges[0]['revision'],edges[0]['layer']),(3,'L2'))
        self.assertTrue(edges[0]['endpoint_dependencies']['applicable'])
        self.assertEqual(edges[0]['endpoint_dependencies']['required_revisions'],[])
