"""Policy-independent metadata history with a bounded pinned event horizon."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.source_review_history import SourceReviewHistory
from seraph_platform.tool_outputs import validate
from seraph_platform.evidence_append_policy import DEFAULTS
import test_source_review_reevaluation as fixtures
class HistoryTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ReevaluationTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.extension=self.h.h.h.key;self.api=SourceReviewHistory(self.store)
 def test_indexed_pages_stay_bounded_pin_horizon_and_list_both_generations_when_policy_off(self):
  child=self.h.api.request(self.admin,self.scope,**self.h.args())['job_id'];self.h.h.h.policy.configure(self.admin,self.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic stop before read history',operation_id='history-policy-off');before=list(self.store.db.iterdump());after=0;through=None;items=[];empty=0
  for _ in range(300):
   args=dict(extension_id=self.extension,after_sequence=after,limit=1,**({} if through is None else dict(through_sequence=through)));page=self.api.list(self.agent,self.scope,**args);validate('evidence_source_review_history',page,arguments=dict(scope_id=self.scope,**args));self.assertLessEqual(page['scanned'],1);items.extend(page['items']);empty+=not page['items'];through=page['through_sequence']
   if not page['has_more']:break
   self.assertGreater(page['next_after'],after);after=page['next_after']
  else:self.fail('bounded retained horizon must finish')
  self.assertEqual(len(items),2);self.assertEqual([i['job_id'] for i in items],[self.h.job,child]);self.assertEqual(before,list(self.store.db.iterdump()));self.assertFalse(self.h.h.api.get(self.agent,self.scope,source_review_job_id=self.h.job)['eligible_for_preparation'])
 def test_cursor_bounds_scope_and_extension_are_checked(self):
  for changes in [dict(after_sequence=-1),dict(limit=101),dict(through_sequence=10**12),dict(extension_id='absent')]:
   with self.assertRaises(PlatformError):self.api.list(self.agent,self.scope,**(dict(extension_id=self.extension)|changes))
  from seraph_platform.core import request_authority
  with request_authority([],['read']),self.assertRaises(PlatformError):self.api.list(self.agent,self.scope,extension_id=self.extension)
 def test_public_history_metadata_and_asset_are_available_without_mutation(self):
  import test_evidence_review_commands as wire
  self.agent_permissions=frozenset({'read'})
  with wire.ReviewCommandsTests.wire(self) as call:
   before=list(self.store.db.iterdump());result=call('evidence_source_review_history',dict(extension_id=self.extension),agent=True);self.assertEqual([x['job_id'] for x in result['items']],[self.h.job]);self.assertEqual(before,list(self.store.db.iterdump()));self.assertNotIn('observation',str(result));self.assertNotIn('reason',str(result))
 def test_new_requests_after_pinned_horizon_require_a_fresh_history_read(self):
  first=self.api.list(self.agent,self.scope,extension_id=self.extension,limit=1);through=first['through_sequence'];self.assertFalse(first['has_more']);child=self.h.api.request(self.admin,self.scope,**self.h.args())['job_id'];pinned=self.api.list(self.agent,self.scope,extension_id=self.extension,through_sequence=through);self.assertEqual([r['job_id'] for r in pinned['items']],[self.h.job]);fresh=self.api.list(self.agent,self.scope,extension_id=self.extension);self.assertEqual([r['job_id'] for r in fresh['items']],[self.h.job,child]);self.assertGreater(fresh['through_sequence'],through)
