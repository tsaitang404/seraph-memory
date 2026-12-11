"""Persisted action thresholds reuse native policy identity and historical receipts."""
import copy,math,unittest
import test_adjustment_policy as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,EXECUTION_DEFAULTS,execution_values,threshold_order
from seraph_platform.automation import AutomationPolicy
from seraph_platform.promotion import Promotion
from seraph_platform.tool_outputs import validate

class AdjustmentThresholdTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentPolicyTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=self.h.policy
 def configure(self,execution=None,expected=0,operation=None):
  return self.api.configure(self.f.admin,self.f.scope,values=dict(DEFAULTS,execution=EXECUTION_DEFAULTS if execution is None else execution),expected_revision=expected,reason='Synthetic adjustment action settings',operation_id=operation or 'adjustment-execution-'+str(expected))
 def test_defaults_are_explicit_without_rewriting_legacy_policy(self):
  before=list(self.f.store.db.iterdump());old=self.api.get(self.f.agent,self.f.scope)
  self.assertEqual(old['values'],DEFAULTS);self.assertEqual(execution_values(old['values']),EXECUTION_DEFAULTS);self.assertTrue(threshold_order(self.f.store,self.f.scope,old['values']));self.assertEqual(list(self.f.store.db.iterdump()),before)
  legacy=self.h.configure();self.assertEqual(set(legacy['values']),{'enabled','skill_id'});self.assertEqual(self.api.get(self.f.agent,self.f.scope,policy_revision=1)['values'],DEFAULTS)
 def test_settings_persist_reopen_cas_and_old_receipt(self):
  execution=dict(EXECUTION_DEFAULTS,adjust_at=.9,auto_aliases=False);first=self.configure(execution);self.assertEqual(first,self.configure(execution));self.assertFalse(first['knowledge_changed']);self.assertFalse(first['model_called'])
  validate('adjustment_policy_configure',first,arguments=dict(scope_id=self.f.scope,values=dict(DEFAULTS,execution=execution),expected_revision=0,reason='Synthetic adjustment action settings'))
  second=self.configure(dict(EXECUTION_DEFAULTS,auto_tags=False),expected=1)
  self.assertEqual(first,self.configure(execution));self.assertEqual(self.api.get(self.f.agent,self.f.scope,policy_revision=1)['values']['execution'],execution)
  other=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:
   value=AdjustmentPolicy(other).get(self.f.agent,self.f.scope);self.assertEqual(value['revision'],2);self.assertEqual(value['values'],second['values']);validate('adjustment_policy_get',value,arguments=dict(scope_id=self.f.scope))
  finally:other.close()
  with self.assertRaises(PlatformError):self.configure(expected=0,operation='stale-execution')
 def test_invalid_types_missing_fields_and_threshold_order_leave_database_unchanged(self):
  invalid=[dict(EXECUTION_DEFAULTS,adjust_at=x) for x in (True,float('nan'),float('inf'),-.1,1.1,.64,.96)]+[{},dict(EXECUTION_DEFAULTS,auto_description=1),dict(EXECUTION_DEFAULTS,auto_merge=True)]
  for execution in invalid:
   before=list(self.f.store.db.iterdump())
   with self.assertRaises(PlatformError):self.configure(execution)
   self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_order_uses_current_other_policy_heads_and_replay_is_historical(self):
  saved=self.configure();f=self.f
  AutomationPolicy(f.store).configure(f.admin,f.scope,values=dict(auto_verify=True,verify_below=.9),expected_revision=0,reason='Synthetic stricter verification',operation_id='adjustment-threshold-verify')
  self.assertFalse(threshold_order(f.store,f.scope,self.api.get(f.agent,f.scope)['values']));self.assertEqual(self.configure(),saved)
  with self.assertRaises(PlatformError) as error:self.configure(expected=1)
  self.assertEqual(error.exception.code,'THRESHOLD_ORDER')
  self.configure(dict(EXECUTION_DEFAULTS,adjust_at=.91),expected=1)
  values=Promotion(f.store)._policy(f.scope)['values'];values['min_confidence']=.9
  Promotion(f.store).policy_configure(f.admin,f.scope,values=values,expected_revision=0,reason='Synthetic promotion threshold',operation_id='adjustment-threshold-promote')
  self.assertFalse(threshold_order(f.store,f.scope,self.api.get(f.agent,f.scope)['values']))
 def test_execution_edit_supersedes_enqueued_generation_without_model(self):
  job=self.h.h.enqueue();self.configure(dict(EXECUTION_DEFAULTS,auto_description=False))
  self.assertEqual(self.h.h.process(),{'state':'idle'});self.assertEqual(self.h.h.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.h.h.calls,[])
