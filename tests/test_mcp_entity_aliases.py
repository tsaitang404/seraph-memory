"""Alias tools over real loopback MCP, with synthetic credentials only."""
import copy
import unittest
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate, metadata


class AliasWireTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.entity=self.h.entity
    def args(self,**kw):
        args=dict(entity_id=self.entity,aliases=['Synthetic Host'],expected_revision=0,reason='Synthetic alias',operation_id='wire-alias');args.update(kw);return args
    def rpc(self,name,args=None,**kw):return self.h.rpc(name,args,**kw)
    def test_current_history_append_set_candidates_and_legacy_protocol(self):
        before=list(self.f.store.db.iterdump());self.assertEqual(self.rpc('entity_aliases_get',dict(entity_id=self.entity)),dict(entity_id=self.entity,revision=0,aliases=[]));self.assertEqual(list(self.f.store.db.iterdump()),before)
        first=self.rpc('entity_aliases_append',self.args());self.assertTrue(first['changed'])
        current=self.rpc('entity_aliases_get',dict(entity_id=self.entity));self.assertEqual(current['aliases'],first['aliases'])
        page=self.rpc('entity_alias_candidates',dict(alias='SYNTHETIC  HOST',limit=1));self.assertEqual(page['items'],[dict(entity_id=self.entity,aliases_revision=1)]);self.assertFalse(page['identity_proven'])
        self.rpc('entity_aliases_set',self.args(aliases=[],expected_revision=1,operation_id='wire-alias-clear'))
        self.assertEqual(self.rpc('entity_alias_candidates',dict(alias='Synthetic Host'))['items'],[])
        self.assertEqual(self.rpc('entity_aliases_get',dict(entity_id=self.entity,aliases_revision=1))['aliases'],first['aliases'])
        before=list(self.f.store.db.iterdump());self.assertEqual(self.rpc('entity_aliases_append',self.args(),version='2025-03-26'),first);self.assertEqual(list(self.f.store.db.iterdump()),before)
        for name in ('entity_aliases_get','entity_alias_candidates'):self.assertTrue(metadata(name)['annotations']['readOnlyHint'])
        for name in ('entity_aliases_set','entity_aliases_append'):self.assertFalse(metadata(name)['annotations']['readOnlyHint'])
    def test_output_contract_rejects_fake_identity_proof_duplicate_or_wrong_versions(self):
        first=self.rpc('entity_aliases_append',self.args());args=dict(scope_id=self.f.scope,**self.args())
        mutations=[dict(revision=2),dict(changed=False),dict(previous_revision=1),dict(aliases=first['aliases']*2),dict(aliases=[dict(normalized_alias='other',display_alias='Synthetic Host')])]
        for mutation in mutations:
            value=copy.deepcopy(first);value.update(mutation)
            with self.assertRaises(PlatformError):validate('entity_aliases_append',value,arguments=args)
        page=self.rpc('entity_alias_candidates',dict(alias='Synthetic Host'));page['identity_proven']=True
        with self.assertRaises(PlatformError):validate('entity_alias_candidates',page,arguments=dict(scope_id=self.f.scope,alias='Synthetic Host'))
    def test_output_contract_failure_rolls_back_source_index_and_operation(self):
        api=self.f.service.entity_aliases;native=api.append
        def malformed(*a,**kw):return dict(native(*a,**kw),revision=999)
        # ToolService stores bound methods; alter that entry for a synthetic
        # broken native adapter, keeping the real write and outer transaction.
        original=self.f.service.tools['entity_aliases_append'];self.f.service.tools['entity_aliases_append']=(malformed,original[1])
        before=list(self.f.store.db.iterdump())
        try:
            value=wire.RecordOutputTests.raw(self,'entity_aliases_append',self.args())
            self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
        finally:self.f.service.tools['entity_aliases_append']=original
        self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_reserved_source_cannot_be_overwritten_through_generic_mcp(self):
        self.rpc('entity_aliases_append',self.args());before=list(self.f.store.db.iterdump())
        result=wire.RecordOutputTests.raw(self,'source_record',dict(system='platform.entity-aliases/1',external_id=self.entity,content='[]',expected_revision=1,operation_id='generic-alias-overwrite'))
        self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'CACHE_MANAGED');self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_descriptors_expose_independent_versions_and_bounded_inputs(self):
        tools={tool['name']:tool for tool in self.f.service.descriptors()}
        for name in ('entity_aliases_set','entity_aliases_append'):
            self.assertEqual(tools[name]['inputSchema']['properties']['expected_revision']['minimum'],0)
        self.assertEqual(tools['entity_aliases_append']['inputSchema']['properties']['aliases']['maxItems'],32)
        self.assertEqual(tools['entity_aliases_set']['inputSchema']['properties']['aliases']['maxItems'],128)
        self.assertEqual(tools['entity_aliases_get']['inputSchema']['properties']['aliases_revision']['minimum'],0)
        caps=self.rpc('memory_capabilities')
        for group in ('L2','L3'):self.assertTrue({'entity_aliases_get','entity_aliases_append','entity_alias_candidates'}<={t['name'] for t in caps['groups'][group]})
