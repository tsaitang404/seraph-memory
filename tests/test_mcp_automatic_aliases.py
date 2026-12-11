"""Real MCP alias execution reports counts, not previous alias plaintext."""
import json
import unittest
import test_mcp_adjustment_execution as fixtures
from seraph_platform.core import digest
from seraph_platform.entity_aliases import SYSTEM


class AutomaticAliasWireTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.AdjustmentExecutionWireTests();self.h.prepare=lambda:self.h.h.build(alias_additions=['Primary host'],initial_aliases=['Original host']);self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def test_both_protocols_actual_alias_revision_and_exact_replay(self):
        preview=self.h.preview();args=self.h.args(preview);result=self.h.rpc('adjustment_execution_apply',args)
        self.assertTrue(result['aliases_changed']);self.assertFalse(result['knowledge_changed']);self.assertFalse(result['labels_changed']);self.assertNotIn('revision',result['items'][0])
        self.assertNotIn('Original host',json.dumps(result));self.assertNotIn('Original host',json.dumps(preview));before=self.h.snapshot()
        self.assertEqual(self.h.rpc('adjustment_execution_apply',args,version='2025-03-26'),result);self.assertEqual(self.h.snapshot(),before)
        aliases=self.h.rpc('entity_aliases_get',dict(entity_id=self.h.h.entities[0]));self.assertEqual(aliases['revision'],2);self.assertEqual(len(aliases['aliases']),2)
    def test_invalid_alias_flag_rolls_back_source_index_and_receipts(self):
        preview=self.h.preview();name='adjustment_execution_apply';original,description=self.h.service.tools[name]
        self.h.service.tools[name]=(lambda *a,**kw:dict(original(*a,**kw),aliases_changed=False),description);before=self.h.snapshot()
        try:
            result=self.h.raw(name,self.h.args(preview));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.h.snapshot(),before)
        finally:self.h.service.tools[name]=(original,description)
        self.assertTrue(self.h.rpc(name,self.h.args(preview))['aliases_changed'])
    def test_stop_blocks_nested_append_replay_but_root_contains_no_alias_text(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        preview=self.h.preview();args=self.h.args(preview);result=self.h.rpc('adjustment_execution_apply',args);f=self.f;target=preview['items'][0]['target']
        source=f.store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=? AND external_id=?',(f.scope,SYSTEM,target['id'])).fetchone()[0]
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic alias stop',operation_id='wire-alias-stop-record',confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='wire-alias-stop',confirm_local_stop=True)
        self.assertEqual(self.h.rpc('adjustment_execution_apply',args),result)
        nested=dict(entity_id=target['id'],aliases=['Primary host'],expected_revision=1,reason='Native reviewed existing-knowledge alias completion',operation_id='adjustment-native-aliases:'+digest(dict(operation_id=args['operation_id'],target=target)))
        before=self.h.snapshot();blocked=self.h.raw('entity_aliases_append',nested);self.assertTrue(blocked['isError']);self.assertEqual(blocked['content'][0]['text'],'SOURCE_USE_BLOCKED');self.assertNotIn('Original host',json.dumps(blocked));self.assertEqual(self.h.snapshot(),before)


class TripleAdjustmentWireTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.AdjustmentExecutionWireTests();self.h.prepare=lambda:self.h.h.build(alias_additions=['Primary host'],initial_aliases=['Original host'],tag_additions=['host'],initial_tags=['production'],mixed=True);self.h.setUp();self.addCleanup(self.h.doCleanups)
    def test_three_independent_changes_commit_and_replay(self):
        preview=self.h.preview();args=self.h.args(preview);result=self.h.rpc('adjustment_execution_apply',args)
        self.assertTrue(result['aliases_changed']);self.assertTrue(result['labels_changed']);self.assertTrue(result['knowledge_changed']);self.assertEqual(result['items'][0]['revision'],3)
        before=self.h.snapshot();self.assertEqual(self.h.rpc('adjustment_execution_apply',args,version='2025-03-26'),result);self.assertEqual(self.h.snapshot(),before)
    def test_wrong_alias_count_rolls_back_all_three_real_changes(self):
        preview=self.h.preview();name='adjustment_execution_apply';original,description=self.h.service.tools[name]
        def invalid(*a,**kw):
            value=original(*a,**kw);value['items'][0]['alias_change']['added_count']=0;return value
        self.h.service.tools[name]=(invalid,description);before=self.h.snapshot()
        try:
            response=self.h.raw(name,self.h.args(preview));self.assertTrue(response['isError']);self.assertEqual(response['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.h.snapshot(),before)
        finally:self.h.service.tools[name]=(original,description)
