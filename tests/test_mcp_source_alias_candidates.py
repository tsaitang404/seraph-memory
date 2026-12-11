"""Read-only source name discovery over actual synthetic loopback MCP."""
import copy
import unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.entity_aliases import EntityAliases
from seraph_platform.tool_outputs import validate, metadata


class SourceAliasWireTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.entity=self.h.entity
        EntityAliases(self.f.store).set(self.f.owner,self.f.scope,entity_id=self.entity,aliases=['Synthetic host'],expected_revision=0,reason='Synthetic source alias',operation_id='wire-source-alias')
        self.source=self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id='wire-source-alias',content='The Synthetic host runs a service.',operation_id='wire-alias-source')
    def args(self):return dict(source_id=self.source['source_id'],source_revision=1)
    def test_both_protocols_return_exact_quoted_candidates_without_mutation(self):
        before=list(self.f.store.db.iterdump());value=self.h.rpc('entity_source_alias_candidates',self.args());self.assertEqual(self.h.rpc('entity_source_alias_candidates',self.args(),version='2025-03-26'),value)
        self.assertEqual(value['items'][0]['entity_id'],self.entity);self.assertEqual(value['items'][0]['quote'],'Synthetic host');self.assertFalse(value['identity_proven']);self.assertTrue(value['items'][0]['requires_identity_review']);self.assertEqual(list(self.f.store.db.iterdump()),before)
        self.assertTrue(metadata('entity_source_alias_candidates')['annotations']['readOnlyHint'])
    def test_closed_result_cannot_claim_identity_or_fake_quote_offsets(self):
        value=self.h.rpc('entity_source_alias_candidates',self.args());args=dict(scope_id=self.f.scope,**self.args())
        for change in (lambda v:v.update(identity_proven=True),lambda v:v.update(automatic_changes=True),lambda v:v.update(normalization_recall_complete=True),lambda v:v['items'][0].update(end=2),lambda v:v.update(items=v['items']*2),lambda v:v.update(matched_candidate_count=0),lambda v:v['items'][0].update(normalized_alias='different')):
            bad=copy.deepcopy(value);change(bad)
            with self.assertRaises(PlatformError):validate('entity_source_alias_candidates',bad,arguments=args)
    def test_capabilities_and_bounded_descriptor(self):
        tool=next(t for t in self.f.service.descriptors() if t['name']=='entity_source_alias_candidates')
        self.assertEqual(tool['inputSchema']['properties']['limit']['maximum'],80)
        caps=self.h.rpc('memory_capabilities')
        for group in ('L2','L3'):self.assertIn('entity_source_alias_candidates',{t['name'] for t in caps['groups'][group]})
