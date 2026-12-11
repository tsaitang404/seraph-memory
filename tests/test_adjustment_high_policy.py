"""Independent high-impact intent remains versioned configuration, not authority."""
import unittest
import test_adjustment_policy as fixtures
from seraph_platform.adjustment_policy import DEFAULTS,HIGH_IMPACT_DEFAULTS,high_impact_values
from seraph_platform import PlatformError,PlatformStore

class HighPolicyTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentPolicyTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def test_legacy_defaults_remain_identical_and_every_high_action_is_off(self):
  before=list(self.f.store.db.iterdump());value=self.h.policy.get(self.f.agent,self.f.scope)
  self.assertEqual(value['values'],DEFAULTS);self.assertEqual(high_impact_values(value['values']),HIGH_IMPACT_DEFAULTS);self.assertFalse(any(high_impact_values(value['values']).values()));self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_independent_flags_preserve_history_exact_retry_and_reopen(self):
  high=dict(HIGH_IMPACT_DEFAULTS,rename=True);first=self.h.configure(high_impact=high)
  self.assertEqual(first,self.h.configure(high_impact=high));self.assertEqual(first['values']['high_impact'],high)
  second=self.h.configure(expected=1,high_impact=dict(HIGH_IMPACT_DEFAULTS,retype=True));self.assertTrue(second['values']['high_impact']['retype']);self.assertFalse(second['values']['high_impact']['rename']);self.assertEqual(self.h.policy.get(self.f.agent,self.f.scope,policy_revision=1)['values']['high_impact'],high)
  other=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:
   from seraph_platform.adjustment_policy import AdjustmentPolicy
   self.assertEqual(AdjustmentPolicy(other).get(self.f.agent,self.f.scope)['values'],second['values'])
  finally:other.close()
  self.assertFalse(second['knowledge_changed']);self.assertFalse(second['model_called']);self.assertEqual(self.h.h.h.calls,[])
 def test_partial_unknown_and_nonboolean_flags_do_not_write(self):
  f=self.f;before=list(f.store.db.iterdump())
  for high in ({'rename':True},{**HIGH_IMPACT_DEFAULTS,'sql':True},{**HIGH_IMPACT_DEFAULTS,'split':1},None):
   with self.assertRaises(PlatformError):self.h.configure(high_impact=high)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_high_policy_changes_supersede_old_planning_inputs(self):
  job=self.h.h.enqueue();self.h.configure(high_impact=dict(HIGH_IMPACT_DEFAULTS,rename=True));self.assertEqual(self.h.h.process(),dict(state='idle'));self.assertEqual(self.h.h.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded')
