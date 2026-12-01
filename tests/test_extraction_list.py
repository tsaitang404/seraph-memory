"""Held proposals remain discoverable without reading every extraction job."""
import unittest
import test_extraction as fixture
from seraph_platform import PlatformError

class ExtractionListTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_successful_held_proposals_are_scoped_read_only_and_paginated(self):
        f=self.f;f.transport.mode='unknown-entity';held=f.enqueue();f.process()
        other=f.store.record_source(f.admin,f.scope,system='L1',external_id='second',content='Another fictional observation.',operation_id='second-source')
        f.transport.mode='valid';good=f.enqueue(other);f.process()
        before=f.store.db.total_changes
        result=f.extraction.list(f.agent,f.scope,needs_review=True,state='succeeded')
        self.assertEqual(len(result['items']),1);item=result['items'][0]
        self.assertEqual(item['id'],held['id']);self.assertEqual(item['review_count'],1);self.assertEqual(item['ingested_count'],0)
        self.assertNotIn('proposal',str(result));self.assertNotIn('source content',str(result));self.assertFalse(result['review_resolution_tracked'])
        first=f.extraction.list(f.agent,f.scope,limit=1);self.assertTrue(first['has_more'])
        second=f.extraction.list(f.agent,f.scope,limit=1,after=first['next_after']);self.assertFalse(second['has_more'])
        self.assertEqual({first['items'][0]['id'],second['items'][0]['id']},{held['id'],good['id']})
        clean=f.extraction.list(f.agent,f.scope,needs_review=False)
        self.assertEqual([x['id'] for x in clean['items']],[good['id']])
        self.assertEqual(f.store.db.total_changes,before)
        private=f.store.create_scope(f.admin,'Private extraction')
        with self.assertRaises(PlatformError):f.extraction.list(f.agent,private)
        self.assertEqual(f.extraction.list(f.admin,private)['items'],[])
    def test_queued_jobs_without_saved_reviews_do_not_imply_approval(self):
        f=self.f;job=f.enqueue();r=f.extraction.list(f.agent,f.scope,needs_review=False)
        self.assertEqual(r['items'][0]['id'],job['id']);self.assertEqual(r['items'][0]['state'],'queued')
        self.assertFalse(r['current_inputs_checked']);self.assertFalse(r['review_resolution_tracked'])
        for args in ({'needs_review':1},{'state':'approved'},{'limit':True},{'limit':101}):
            with self.assertRaises(PlatformError):f.extraction.list(f.agent,f.scope,**args)
