"""Threshold writes are policy receipts, not knowledge approval or worker completion."""
import copy,unittest
from dataclasses import replace
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform.automation import DEFAULTS as VERIFICATION
from seraph_platform.promotion import DEFAULTS as PROMOTION
from seraph_platform.tool_outputs import metadata,validate
from seraph_platform import PlatformError

class PolicyWriteOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def owner(self):return patch.object(self.f.service,'credentials',tuple(replace(c,principal_id=self.f.owner.principal_id) for c in self.f.service.credentials))
 def args(self,name,revision=0,operation=None,**change):
  values=dict(VERIFICATION if name=='automation_policy_configure' else PROMOTION);values.update(change)
  return dict(values=values,expected_revision=revision,reason='Synthetic threshold change',operation_id=operation or name+'-output')
 def save(self,name,args):
  with self.owner():return self.h.rpc(name,args)
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_verification_threshold_receipt_is_persisted_and_replayed_without_jobs(self):
  name='automation_policy_configure';args=self.args(name,verify_below=.8);value=self.save(name,args)
  self.assertEqual((value['revision'],value['origin']),(1,'configured'));self.assertEqual(value['values'],args['values'])
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
  self.assertEqual(self.h.rpc('automation_policy_get'),value);before=self.snapshot()
  with self.owner():self.assertEqual(self.h.rpc(name,args,version='2025-03-26'),value)
  self.assertEqual(self.snapshot(),before)
 def test_promotion_write_queues_policy_work_but_does_not_accept_knowledge(self):
  self.h.fact('Synthetic candidate');name='promotion_policy_configure';args=self.args(name,min_confidence=.9,min_independent_sources=3)
  value=self.save(name,args);self.assertEqual(value['revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='promotion.scope' AND state='queued'").fetchone()[0],1)
  before=self.snapshot();self.assertEqual(self.save(name,args),value);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.h.rpc('promotion_policy_get'),value)
 def test_old_policy_receipts_never_overwrite_new_current_policy(self):
  for name in ('automation_policy_configure','promotion_policy_configure'):
   args=self.args(name);old=self.save(name,args)
   changes={'auto_verify':False} if name=='automation_policy_configure' else {'enabled':False}
   new=self.save(name,self.args(name,1,name+'-next',**changes));before=self.snapshot()
   self.assertEqual(self.save(name,args),old);self.assertEqual(self.snapshot(),before)
   self.assertEqual(self.h.rpc(name.replace('_configure','_get')),new)
 def rollback(self,name):
  args=self.args(name);original,description=self.f.service.tools[name]
  def broken(*a,**kw):
   result=original(*a,**kw);result['values']['auto_verify' if name.startswith('automation') else 'enabled']=False;return result
  self.f.service.tools[name]=(broken,description);before=self.snapshot()
  try:
   with self.owner():result=wire.RecordOutputTests.raw(self,name,args)
   self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result)
   self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  self.assertEqual(self.save(name,args)['revision'],1)
 def test_verification_bad_result_rolls_back_head_history_receipt_and_event(self):self.rollback('automation_policy_configure')
 def test_promotion_bad_result_also_rolls_back_real_policy_queue_job(self):
  self.rollback('promotion_policy_configure')
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='promotion.scope'").fetchone()[0],1)
 def test_shape_and_requested_values_include_strict_boolean_and_version_checks(self):
  for name in ('automation_policy_configure','promotion_policy_configure'):
   args=self.args(name);value=self.save(name,args)
   bad=copy.deepcopy(value);bad['revision']=0
   with self.assertRaises(PlatformError):validate(name,bad,arguments=args)
   bad=copy.deepcopy(value);bad['values']['auto_verify' if name.startswith('automation') else 'enabled']=1
   with self.assertRaises(PlatformError):validate(name,bad,arguments=args)
   if name.startswith('automation'):
    bad=copy.deepcopy(value);bad['origin']='defaults-v1'
    with self.assertRaises(PlatformError):validate(name,bad,arguments=args)
   self.assertFalse(metadata(name)['annotations']['readOnlyHint']);self.assertTrue(metadata(name)['annotations']['idempotentHint'])
 def test_admin_cas_and_scope_checks_do_not_mutate_configuration(self):
  for name in ('automation_policy_configure','promotion_policy_configure'):
   args=self.args(name);before=self.snapshot()
   self.assertTrue(wire.RecordOutputTests.raw(self,name,args)['isError']);self.assertEqual(self.snapshot(),before)
   self.save(name,args);before=self.snapshot()
   stale=self.args(name,operation=name+'-stale')
   with self.owner():self.assertTrue(wire.RecordOutputTests.raw(self,name,stale)['isError'])
   self.assertEqual(self.snapshot(),before)
 def test_policy_changes_leave_existing_candidate_and_manual_acceptance_untouched(self):
  key,source=self.h.fact('Synthetic manually accepted candidate')
  self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic manual acceptance',operation_id='policy-output-manual')
  before=list(self.f.store.db.execute('SELECT * FROM acceptances'));body=self.h.rpc('assertion_get',dict(assertion_id=key))
  self.save('automation_policy_configure',self.args('automation_policy_configure',auto_verify=False))
  self.save('promotion_policy_configure',self.args('promotion_policy_configure',enabled=False,min_confidence=1))
  self.assertEqual(list(self.f.store.db.execute('SELECT * FROM acceptances')),before);self.assertEqual(self.h.rpc('assertion_get',dict(assertion_id=key)),body)
