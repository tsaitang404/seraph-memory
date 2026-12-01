"""Exact preserved proposal plans are read-only, not approval or write authority."""
import unittest
import test_extraction as fixture
from seraph_platform import PlatformError

class ExtractionReviewPreviewTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f;f.transport.mode='unknown-entity';self.job=f.enqueue();f.process()
        self.target=f.store.create_assertion(f.admin,f.scope,body={'text':'Existing fictional target'},source_id=f.source['source_id'],source_revision=1,operation_id='preview-target')
    def preview(self,**values):
        f=self.f;return f.extraction.review_preview(f.agent,f.scope,job_id=self.job['id'],ordinal=0,**values)
    def test_dismiss_preview_is_stable_and_changes_no_report_or_knowledge(self):
        f=self.f;before=f.store.db.total_changes;report=f.extraction.get(f.agent,f.scope,self.job['id'])
        first=self.preview(action='dismiss');self.assertEqual(first,self.preview(action='dismiss'))
        self.assertTrue(first['read_only']);self.assertFalse(first['resolution_applied']);self.assertFalse(first['resolution_write_available'])
        self.assertFalse(first['assessment_applied']);self.assertFalse(first['promoted'])
        self.assertEqual(report,f.extraction.get(f.agent,f.scope,self.job['id']))
        self.assertEqual(f.store.db.total_changes,before)
    def test_unknown_entity_link_is_blocked_and_target_revision_changes_plan_digest(self):
        first=self.preview(action='link_existing',assertion_id=self.target['assertion_id'])
        self.assertEqual(first['blockers'],['ENTITY_ID_UNRESOLVED'])
        f=self.f;f.store.revise_assertion(f.admin,f.scope,self.target['assertion_id'],body={'text':'Corrected fictional target'},
            source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic correction',operation_id='preview-correction')
        second=self.preview(action='link_existing',assertion_id=self.target['assertion_id'])
        self.assertNotEqual(first['preview_digest'],second['preview_digest']);self.assertEqual(second['target']['revision'],2)
    def test_wrong_ordinal_action_target_and_scope_refuse_without_writes(self):
        f=self.f;before=f.store.db.total_changes
        for args in ({'job_id':self.job['id'],'ordinal':True,'action':'dismiss'},
                     {'job_id':self.job['id'],'ordinal':99,'action':'dismiss'},
                     {'job_id':self.job['id'],'ordinal':0,'action':'approve'},
                     {'job_id':self.job['id'],'ordinal':0,'action':'dismiss','assertion_id':self.target['assertion_id']}):
            with self.assertRaises(PlatformError):f.extraction.review_preview(f.agent,f.scope,**args)
        self.assertEqual(f.store.db.total_changes,before)
