"""Fixed-context saves commit exact caller-private references, never knowledge."""
import copy,unittest
import test_mcp_pins_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata


class PinWriteOutputTests(unittest.TestCase):
 def setUp(self):
  self.p=fixtures.PinsOutputTests();self.p.setUp();self.addCleanup(self.p.doCleanups);self.h=self.p.h;self.f=self.p.f
  self.ref,self.source=self.p.accepted('fixed write synthetic')
 def args(self,**kw):
  args=dict(references=[self.ref],expected_revision=0,reason='Synthetic fixed context',operation_id='fixed-write-save');args.update(kw);return args
 def snapshot(self):return list(self.f.store.db.iterdump())
 def reject(self,args,code):
  before=self.snapshot();value=wire.RecordOutputTests.raw(self,'context_pins_set',args)
  self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],code);self.assertNotIn('structuredContent',value);self.assertEqual(self.snapshot(),before)
 def test_exact_version_selection_clear_and_historical_retry_are_not_acceptance(self):
  args=self.args(references=[dict(self.ref,assertion_id=' '+self.ref['assertion_id']+' ')])
  first=self.h.rpc('context_pins_set',args)
  self.assertEqual(first,dict(revision=1,references=[self.ref],selection_recorded=True,knowledge_changed=False,host_files_changed=False))
  cleared=self.h.rpc('context_pins_set',self.args(references=[],expected_revision=1,operation_id='fixed-write-clear'))
  self.assertEqual(cleared['revision'],2);self.assertEqual(cleared['references'],[])
  before=self.snapshot();self.assertEqual(self.h.rpc('context_pins_set',args,version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.h.rpc('context_pins_get')['references'],[])
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],1)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
 def test_same_selection_is_a_new_revision_and_stays_caller_private(self):
  self.h.rpc('context_pins_set',self.args())
  second=self.h.rpc('context_pins_set',self.args(expected_revision=1,operation_id='fixed-write-same'))
  self.assertEqual(second['revision'],2);self.assertEqual(second['references'],[self.ref])
  self.assertEqual(self.p.p.get(self.f.owner,self.f.scope)['revision'],0)
  self.assertFalse(metadata('context_pins_set')['annotations']['readOnlyHint'])
 def test_stale_acceptance_source_or_duplicate_references_never_write(self):
  self.reject(self.args(references=[self.ref,self.ref]),'INPUT_INVALID')
  self.reject(self.args(references=[dict(self.ref,acceptance_revision=2)]),'CONTEXT_PIN_UNAVAILABLE')
  self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id='fixed write synthetic',content='Changed source',expected_revision=1,operation_id='fixed-write-source-change')
  self.reject(self.args(),'CONTEXT_PIN_UNAVAILABLE')
 def test_read_without_write_cannot_save(self):
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read'])
  self.reject(self.args(),'NOT_FOUND')
 def rollback(self,corrupt):
  name='context_pins_set';original,description=self.f.service.tools[name]
  self.f.service.tools[name]=(lambda *a,**kw:corrupt(original(*a,**kw)),description)
  try:self.reject(self.args(),'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools[name]=(original,description)
  self.assertEqual(self.h.rpc(name,self.args())['revision'],1)
 def test_invalid_result_rolls_back_selection_head_history_event_and_receipt(self):
  self.rollback(lambda value:dict(value,host_files_changed=True))
 def test_plausible_result_still_must_match_exact_request(self):
  self.rollback(lambda value:dict(value,references=[]))
 def test_contract_rejects_duplicate_references_and_boolean_revision(self):
  value=self.h.rpc('context_pins_set',self.args())
  for changes in (dict(revision=True),dict(references=[self.ref,self.ref]),dict(selection_recorded=False),dict(extra='invented')):
   bad=copy.deepcopy(value);bad.update(changes)
   with self.assertRaises(PlatformError) as error:validate('context_pins_set',bad)
   self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
