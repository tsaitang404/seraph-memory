"""Actual context packets preserve budgets, layer authority and summary provenance."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.cache import MemoryCache
from seraph_platform.profiles import Profiles
from seraph_platform.tool_outputs import validate

class ContextOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def reseal(self,value):value['context_digest']=digest({k:v for k,v in value.items() if k!='context_digest'});return value
    def accepted(self):
        key,source=self.h.fact('memory context accepted')
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='context-output-accept')
        return key,source
    def test_mcp_versions_keep_l3_old_and_l2_candidate_and_do_not_write(self):
        key,source=self.accepted()
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body={'text':'memory context new candidate'},source_id=source,
            source_revision=1,expected_revision=1,reason='Synthetic',operation_id='context-output-new')
        before=self.f.store.db.total_changes
        for protocol in ('2025-11-25','2025-03-26'):
            value=self.h.rpc('memory_context_build',dict(task=' memory ',include_l2=True),version=protocol)
            self.assertEqual([(i['section'],i['ref']['revision']) for i in value['items']],[('L3',1),('L2',2)])
            self.assertFalse(value['items'][0]['needs_verification']);self.assertTrue(value['items'][1]['needs_verification'])
            self.assertIsNone(value['items'][1]['confidence']);self.assertFalse(value['agent_load_confirmed'])
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_profile_cache_and_budget_omissions_remain_separate(self):
        f=self.f;p=Profiles(f.store);preset=p.create(f.agent,f.scope,name='Synthetic profile',description='',operation_id='context-output-profile')['preset_id']
        p.file_create(f.agent,f.scope,preset_id=preset,path='USER.md',category='user',visibility='private',content='Style',
            enabled=True,load_order=0,operation_id='context-output-file')
        p.select(f.agent,f.scope,preset_id=preset,expected_revision=0,expected_preset_revision=2,reason='Synthetic',operation_id='context-output-select')
        cache=MemoryCache(f.store).create(f.owner,f.scope,name='WORKING.md',content='x'*80,capacity_chars=200,auto_compress=False,
            operation_id='context-output-cache')['cache_id']
        before=f.store.db.total_changes
        value=self.h.rpc('memory_context_build',dict(task='memory',cache_ids=[cache],budget_chars=64))
        self.assertEqual(value['items'][0]['section'],'profile');self.assertEqual(value['items'][0]['authority'],'user_configuration')
        self.assertEqual(value['omitted'][0]['reason'],'CHARACTER_BUDGET');self.assertFalse(value['budget_selection_complete'])
        self.assertEqual(f.store.db.total_changes,before)
    def test_resident_summary_and_stale_fallback_contracts_use_synthetic_model_only(self):
        import test_resident_context as fixtures
        h=fixtures.ResidentContextTests();h.setUp();self.addCleanup(h.doCleanups);h.generate()
        before=h.f.store.db.total_changes;calls=h.h.model.calls
        value=h.build();validate('memory_context_build',value)
        self.assertTrue(value['resident_summary']['used']);self.assertEqual(value['items'][0]['authority'],'model_candidate')
        self.assertEqual(value['items'][0]['skill']['revision'],0);self.assertEqual(h.f.store.db.total_changes,before)
        self.assertEqual(h.h.model.calls,calls)
        h.f.store.record_source(h.f.admin,h.f.scope,system='test',external_id='1',content='Changed source',expected_revision=1,operation_id='context-output-stale')
        value=h.build();validate('memory_context_build',value)
        self.assertEqual(value['resident_summary']['state'],'stale');self.assertEqual(value['items'],[])
    def test_bad_digest_budget_authority_and_request_scope_are_rejected(self):
        self.accepted();value=self.h.rpc('memory_context_build',dict(task='memory'))
        bad=copy.deepcopy(value);bad['context_digest']='0'*64
        with self.assertRaises(PlatformError):validate('memory_context_build',bad)
        for mutate in (lambda v:v['budget'].update(used=0),lambda v:v['items'][0].update(characters=0),
                lambda v:v['items'][0].update(needs_verification=True),lambda v:v.update(budget_selection_complete=False),
                lambda v:v['items'][0].update(authority='user_configuration')):
            bad=copy.deepcopy(value);mutate(bad);self.reseal(bad)
            with self.assertRaises(PlatformError):validate('memory_context_build',bad)
        for args in (dict(scope_id='other',task='memory'),dict(scope_id=self.f.scope,task='different'),
                dict(scope_id=self.f.scope,task='memory',include_l2=True),dict(scope_id=self.f.scope,task='memory',include_profile=False)):
            with self.assertRaises(PlatformError):validate('memory_context_build',value,arguments=args)
    def test_v2_without_pins_does_not_claim_summary_generation(self):
        value=self.h.rpc('memory_context_build',dict(task='memory',include_resident_summary=True,include_pins=False))
        self.assertEqual(value['resident_summary'],{'state':'disabled','used':False});self.assertIsNone(value['pins'])
        self.assertFalse(value['model_called']);self.assertFalse(value['generated_summary'])
    def test_invalid_output_cannot_deliver_partial_context(self):
        import test_mcp_record_output as records
        self.accepted();original,description=self.f.service.tools['memory_context_build']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['agent_load_confirmed']=True;return value
        self.f.service.tools['memory_context_build']=(broken,description)
        result=records.RecordOutputTests.raw(self,'memory_context_build',dict(task='memory'))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')

    def test_resealed_legacy_draft_or_foreign_cache_omission_is_still_rejected(self):
        import test_resident_context as fixtures
        h=fixtures.ResidentContextTests();h.setUp();self.addCleanup(h.doCleanups);h.generate()
        value=h.build();value['schema']='seraph.memory-context/1';value.pop('resident_summary')
        value['selection_order']=['profile','pinned_L3','L1','L3','L2'];self.reseal(value)
        with self.assertRaises(PlatformError):validate('memory_context_build',value)
        value=self.h.rpc('memory_context_build',dict(task='memory'))
        value['omitted'].append(dict(section='L1',ref=dict(cache_id='foreign',revision=1,source_id='foreign',source_revision=1),reason='CHARACTER_BUDGET'))
        value['budget_selection_complete']=False;self.reseal(value)
        with self.assertRaises(PlatformError):validate('memory_context_build',value,arguments=dict(scope_id=self.f.scope,task='memory'))

    def test_redirect_warning_does_not_transfer_verification_to_l3_identity(self):
        from seraph_platform.entity_redirects import EntityRedirects
        target=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='context-output',external_key='target',
            type_key='host',name='Synthetic target',operation_id='context-output-target')['entity_id']
        key,_=self.h.fact('memory identity warning',subject_id=self.h.entity,predicate='hosts',object_entity_id=target)
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='context-output-identity-accept')
        with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.owner,self.f.scope,
            source_id=self.h.entity,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,
            expected_target_revision=1,reason='Synthetic',operation_id='context-output-redirect')
        value=self.h.rpc('memory_context_build',dict(task='memory'));item=value['items'][0]
        self.assertEqual(item['section'],'L3');self.assertTrue(item['needs_verification'])
        self.assertTrue(item['requires_identity_review']);self.assertFalse(item['entity_resolution']['identity_verification_transferred'])

    def test_ready_summary_budget_fallback_and_unknown_confidence_invariants(self):
        import test_resident_context as fixtures
        h=fixtures.ResidentContextTests();h.setUp();self.addCleanup(h.doCleanups);h.generate();h.profile('p'*63)
        value=h.build(budget_chars=64);validate('memory_context_build',value)
        self.assertEqual(value['resident_summary'],dict(state='ready',used=False,reason='CHARACTER_BUDGET'))
        self.assertEqual([i['section'] for i in value['items']],['profile'])
        bad=copy.deepcopy(value);bad['resident_summary'].pop('reason');self.reseal(bad)
        with self.assertRaises(PlatformError):validate('memory_context_build',bad)
        self.accepted();value=self.h.rpc('memory_context_build',dict(task='memory'))
        bad=copy.deepcopy(value);bad['items'][0]['confidence']=0;self.reseal(bad)
        with self.assertRaises(PlatformError):validate('memory_context_build',bad)
