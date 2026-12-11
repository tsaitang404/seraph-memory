"""Actual delegated-policy wire calls do not bypass native gates or output commit."""
import unittest
from unittest.mock import patch
from seraph_platform.core import fail
from seraph_platform.tool_outputs import validate
from seraph_platform.evidence_append_policy import DEFAULTS
import test_automatic_evidence_append as fixtures
import test_evidence_review_commands as wire

class AutomaticWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AutomaticEvidenceTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.ready();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.key=self.h.key
 def wire(self):return wire.ReviewCommandsTests.wire(self)
 def config(self):return dict(values=DEFAULTS|dict(enabled=True),expected_revision=0,reason='Synthetic wire policy delegation',operation_id='wire-auto-policy')
 def test_actual_policy_configure_preview_execute_and_protocol_retries(self):
  from seraph_platform.mcp import VERSIONS
  with self.wire() as call:
   policy=call('evidence_append_policy_get',{},agent=True);self.assertFalse(policy['values']['enabled']);configured=call('evidence_append_policy_configure',self.config(),version=VERSIONS[0]);self.assertEqual(configured['revision'],1);validate('evidence_append_policy_configure',configured,arguments=self.config());preview=call('evidence_append_preview',dict(extension_id=self.key),agent=True,version=VERSIONS[1]);self.assertTrue(preview['eligible'],preview['reasons']);args=dict(extension_id=self.key,expected_digest=preview['input_digest'],operation_id='wire-auto-execute');before=self.h.h.h.snapshot();self.assertTrue(call('evidence_append_execute',args,agent=True)['isError']);self.assertEqual(before,self.h.h.h.snapshot());result=call('evidence_append_execute',args,version=VERSIONS[-1]);self.assertTrue(result['application']['routing_revalidated']);self.assertEqual(call('evidence_review_get',dict(extension_id=self.key))['state'],'active_support');before=self.h.h.h.snapshot()
   for version in VERSIONS:self.assertEqual(call('evidence_append_execute',args,version=version),result)
   self.assertEqual(before,self.h.h.h.snapshot())
 def test_policy_and_execution_wire_output_failure_rolls_back_nested_changes(self):
  def rejecting(target):
   def checked(name,value,**kwargs):
    validate(name,value,**kwargs)
    if name==target:fail('OUTPUT_CONTRACT_INVALID','Synthetic policy output failure')
   return checked
  with self.wire() as call:
   before=self.h.h.h.snapshot()
   with patch('seraph_platform.tool_outputs.validate',side_effect=rejecting('evidence_append_policy_configure')):self.assertTrue(call('evidence_append_policy_configure',self.config())['isError'])
   self.assertEqual(before,self.h.h.h.snapshot());self.assertEqual(call('evidence_append_policy_configure',self.config())['revision'],1);preview=call('evidence_append_preview',dict(extension_id=self.key),agent=True);args=dict(extension_id=self.key,expected_digest=preview['input_digest'],operation_id='wire-auto-output-execute');before=self.h.h.h.snapshot()
   with patch('seraph_platform.tool_outputs.validate',side_effect=rejecting('evidence_append_execute')):self.assertTrue(call('evidence_append_execute',args)['isError'])
   self.assertEqual(before,self.h.h.h.snapshot());self.assertTrue(call('evidence_append_execute',args)['policy_delegated'])
 def test_disabled_or_changed_policy_blocks_execution_without_new_approval(self):
  with self.wire() as call:
   configured=call('evidence_append_policy_configure',self.config());preview=call('evidence_append_preview',dict(extension_id=self.key),agent=True);disabled=call('evidence_append_policy_configure',dict(values=DEFAULTS,expected_revision=1,reason='Synthetic delegation disabled',operation_id='wire-auto-disable'));self.assertEqual(disabled['source_id'],configured['source_id']);before=self.h.h.h.snapshot();held=call('evidence_append_execute',dict(extension_id=self.key,expected_digest=preview['input_digest'],operation_id='wire-auto-disabled-execute'));self.assertTrue(held['isError']);self.assertEqual(before,self.h.h.h.snapshot());self.assertFalse(call('evidence_append_policy_get',{},agent=True)['values']['enabled'])
 def test_confirmation_threshold_holds_and_policy_namespace_cannot_be_overwritten(self):
  with self.wire() as call:
   config=self.config()|dict(values=dict(enabled=True,append_at=1,confirm_below=.99));call('evidence_append_policy_configure',config);decision=call('evidence_append_preview',dict(extension_id=self.key),agent=True);self.assertTrue(decision['agent_confirmation_required']);self.assertFalse(decision['eligible']);self.assertIn('AGENT_CONFIRMATION_REQUIRED',decision['reasons']);before=self.h.h.h.snapshot();self.assertTrue(call('evidence_append_execute',dict(extension_id=self.key,expected_digest=decision['input_digest'],operation_id='wire-auto-threshold-held'))['isError']);self.assertEqual(before,self.h.h.h.snapshot())
   from seraph_platform.evidence_append_policy import SYSTEM
   denied=call('source_record',dict(system=SYSTEM,external_id=self.scope,content='{}',operation_id='wire-forged-policy'));self.assertTrue(denied['isError']);self.assertEqual(before,self.h.h.h.snapshot())
 def test_published_policy_input_schema_supports_default_cas_zero_and_numeric_history(self):
  from seraph_platform.service import ToolService
  tools={v['name']:v for v in ToolService(self.store,[]).descriptors()};configure=tools['evidence_append_policy_configure']['inputSchema']['properties'];self.assertEqual(configure['expected_revision']['minimum'],0);self.assertEqual(configure['values']['type'],'object');self.assertFalse(configure['values']['additionalProperties']);self.assertEqual(tools['evidence_append_policy_get']['inputSchema']['properties']['policy_revision']['type'],['integer','null'])
 def test_actual_pipeline_tool_consumes_enabled_policy_without_manual_execute(self):
  with self.wire() as call:
   call('evidence_append_policy_configure',self.config());before=self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0];result=call('pipeline_run_once',dict(limit=10));self.assertEqual(result['state'],'stepped');self.assertEqual(result['automatic_evidence']['applied'],1);self.assertFalse(result['model_called']);self.assertEqual(call('evidence_review_get',dict(extension_id=self.key),agent=True)['state'],'active_support');self.assertEqual(before,self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0])
