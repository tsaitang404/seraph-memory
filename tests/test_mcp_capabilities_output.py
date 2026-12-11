"""Onboarding contracts preserve scoped guidance and inert tool schema documents."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata

class CapabilityOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def test_modern_and_legacy_onboarding_are_readonly_and_not_runtime_attestations(self):
        before=self.f.store.db.total_changes
        for protocol in ('2025-11-25','2025-03-26'):
            value=self.h.rpc('memory_capabilities',version=protocol)
            self.assertTrue(value['groups_filtered_by_scope_permissions']);self.assertFalse(value['catalog_complete'])
            self.assertFalse(value['tool_visibility_grants_permission']);self.assertFalse(value['worker_observed'])
            self.assertFalse(value['model_availability_checked']);self.assertFalse(value['agent_load_confirmed'])
            self.assertEqual(value['policies']['verification']['revision'],0)
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_default_and_configured_policy_reads_keep_thresholds_and_origins(self):
        for name in ('automation_policy_get','promotion_policy_get'):
            self.assertEqual(self.h.rpc(name)['revision'],0)
        self.f.service.automation.configure(self.f.owner,self.f.scope,values=dict(auto_verify=False,verify_below=.7),
            expected_revision=0,reason='Synthetic',operation_id='capability-output-verification')
        values=dict(enabled=False,min_confidence=.8,min_independent_sources=1,require_structured=False)
        self.f.service.promotion.policy_configure(self.f.owner,self.f.scope,values=values,expected_revision=0,
            reason='Synthetic',operation_id='capability-output-promotion')
        before=self.f.store.db.total_changes;value=self.h.rpc('memory_capabilities')
        self.assertEqual(value['policies']['verification'],self.h.rpc('automation_policy_get'))
        self.assertEqual(value['policies']['promotion'],self.h.rpc('promotion_policy_get'))
        self.assertEqual(value['policies']['verification']['origin'],'configured')
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_embedded_schema_examples_remain_json_data_without_resolving_references(self):
        original=self.f.service.descriptors
        data={'$ref':'https://untrusted.invalid/never-fetch','nested':[None,False,{'自定义':4}]}
        def observed():
            values=original()
            for tool in values:
                if tool['name']=='memory_hybrid_search':tool['inputSchema']['properties']['query']['examples']=[data]
            return values
        self.f.service.descriptors=observed
        value=self.h.rpc('memory_capabilities')
        tool=next(t for t in value['groups']['L2'] if t['name']=='memory_hybrid_search')
        self.assertEqual(tool['inputSchema']['properties']['query']['examples'],[data])
        self.assertIn('outputSchema',tool)
    def test_inconsistent_runtime_policy_catalog_and_false_authority_are_rejected(self):
        value=self.h.rpc('memory_capabilities');bad_values=[]
        for update in ({'catalog_complete':True},{'worker_observed':True},{'groups_filtered_by_scope_permissions':False},
                {'tool_visibility_grants_permission':True},{'core_schema_version':77},{'context_output_contracts':['wrong']},{'scope_id':'other'}):
            bad=copy.deepcopy(value);bad.update(update);bad_values.append(bad)
        bad=copy.deepcopy(value);bad['read_runtime']['execution_limit']=1;bad_values.append(bad)
        bad=copy.deepcopy(value);bad['policies']['verification']['values']['verify_below']=.1;bad_values.append(bad)
        bad=copy.deepcopy(value);bad['groups']['L2']*=2;bad_values.append(bad)
        bad=copy.deepcopy(value);bad['groups']['L2'][0]['inputSchema']['required'].append('nonexistent');bad_values.append(bad)
        for bad in bad_values:
            with self.assertRaises(PlatformError):validate('memory_capabilities',bad,arguments=dict(scope_id=self.f.scope))
        with self.assertRaises(PlatformError):validate('automation_policy_get',dict(revision=0,origin='configured',values=dict(auto_verify=True,verify_below=.65)))
    def test_bad_guidance_is_blocked_without_partial_payload_at_mcp_boundary(self):
        import test_mcp_record_output as records
        # Corrupt helper data without replacing a reviewed native tool method;
        # method substitution correctly trips the earlier authority gate.
        original=self.f.service.automation.get
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['values']['verify_below']=.1;return value
        self.f.service.automation.get=broken
        result=records.RecordOutputTests.raw(self,'memory_capabilities',{})
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
    def test_schema_copies_do_not_mutate_registered_contract(self):
        first=metadata('memory_capabilities');first['outputSchema']['properties'].clear()
        self.assertIn('groups',metadata('memory_capabilities')['outputSchema']['properties'])

    def test_cross_group_contract_comparison_preserves_json_boolean_numeric_distinction(self):
        value=self.h.rpc('memory_capabilities')
        first=next(t for t in value['groups']['L2'] if t['name']=='memory_hybrid_search')
        index=next(i for i,t in enumerate(value['groups']['L3']) if t['name']=='memory_hybrid_search')
        value['groups']['L3'][index]=copy.deepcopy(value['groups']['L3'][index])
        second=value['groups']['L3'][index]
        first['inputSchema']['properties']['query']['examples']=[True]
        second['inputSchema']['properties']['query']['examples']=[1]
        self.assertEqual(first,second)  # Python equality alone loses this JSON distinction.
        with self.assertRaises(PlatformError):validate('memory_capabilities',value)
