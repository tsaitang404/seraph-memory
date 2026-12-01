"""Read-only resident draft selection, citation coverage and exact original fallback."""
import json,unittest
import test_resident_summary as fixtures
from seraph_platform.context import MemoryContext
from seraph_platform.profiles import Profiles

class ResidentContextTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ResidentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.context=MemoryContext(self.f.store)
    def generate(self,**kwargs):self.h.enqueue(**kwargs);self.assertEqual(self.h.process()['state'],'succeeded')
    def build(self,**kwargs):
        args={'include_resident_summary':True,**kwargs}
        return self.context.build(self.f.agent,self.f.scope,task='nonmatching',**args)
    def second(self):
        f=self.f;fact,_=f.add('additional fact text')
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted fact',operation_id='context-second-accept')
        ref={'assertion_id':fact['assertion_id'],'assertion_revision':1,'acceptance_revision':1}
        f.pins.set(f.agent,f.scope,references=[self.h.ref,ref],expected_revision=1,reason='Two fixed facts',operation_id='context-two-pins')
        return ref
    def profile(self,content):
        f=self.f;p=Profiles(f.store);preset=p.create(f.agent,f.scope,name='Context budget',description='',operation_id='context-profile')['preset_id']
        p.file_create(f.agent,f.scope,preset_id=preset,path='USER.md',category='user',visibility='private',content=content,enabled=True,load_order=0,operation_id='context-profile-file')
        p.select(f.agent,f.scope,preset_id=preset,expected_revision=0,expected_preset_revision=2,reason='Synthetic profile',operation_id='context-profile-select')
    def test_ready_summary_replaces_only_its_cited_fixed_version_without_model_calls_or_writes(self):
        self.generate();f=self.f;before=f.store.db.total_changes;calls=self.h.model.calls
        result=self.context.build(f.agent,f.scope,task='memory',include_resident_summary=True)
        self.assertEqual([i['section'] for i in result['items']],['resident_summary'])
        draft=result['items'][0];self.assertEqual(draft['content'],'stable')
        self.assertEqual(draft['authority'],'model_candidate');self.assertFalse(draft['independent_evidence'])
        self.assertEqual(draft['knowledge_references'],[self.h.ref]);self.assertFalse(draft['semantic_coverage_verified'])
        self.assertTrue(result['resident_summary']['used']);self.assertFalse(result['generated_summary']);self.assertFalse(result['model_called'])
        self.assertEqual(f.store.db.total_changes,before);self.assertEqual(self.h.model.calls,calls)
    def test_explicit_disable_uses_original_and_disabling_pins_disables_their_summary(self):
        self.generate();result=self.build(include_resident_summary=False)
        self.assertEqual(result['items'][0]['section'],'L3');self.assertEqual(result['items'][0]['content'],'memory stable knowledge')
        self.assertEqual(result['schema'],'seraph.memory-context/1');self.assertNotIn('resident_summary',result);self.assertEqual(self.build(include_pins=False)['items'],[])
    def test_stale_source_never_loads_old_draft_or_old_knowledge(self):
        self.generate();f=self.f
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed source',expected_revision=1,operation_id='context-source-change')
        result=self.build();self.assertEqual(result['items'],[]);self.assertEqual(result['resident_summary']['state'],'stale')
        self.assertEqual(result['omitted'][0]['reason'],'PIN_STALE_OR_UNAVAILABLE')
    def test_uncited_fixed_facts_remain_as_originals(self):
        second=self.second();self.generate(expected_pin_revision=2)
        result=self.build();self.assertEqual([i['section'] for i in result['items']],['resident_summary','L3'])
        self.assertEqual(result['items'][1]['ref']['assertion_id'],second['assertion_id'])
        self.assertEqual(result['resident_summary']['input_reference_count'],2);self.assertEqual(result['resident_summary']['cited_reference_count'],1)
    def test_budget_falls_back_to_all_originals_without_claiming_knowledge_omission(self):
        self.second();self.profile('p'*21)
        def longer(values,*,instructions,content):
            request=json.loads(content);return json.dumps({'schema':'seraph.compression/1','items':[{'text':'a'*44,'evidence':[{'segment_id':request['segments'][0]['id'],'quote':'stable'}]}]})
        self.h.model.language=longer;self.generate(expected_pin_revision=2)
        result=self.build(budget_chars=64)
        self.assertEqual([i['section'] for i in result['items']],['profile','L3','L3'])
        self.assertEqual(result['budget']['used'],64);self.assertTrue(result['budget_selection_complete'])
        self.assertEqual(result['resident_summary']['reason'],'CHARACTER_BUDGET');self.assertFalse(result['resident_summary']['used'])
    def test_l2_draft_stays_separate_from_resident_accepted_version(self):
        self.generate();f=self.f
        f.store.revise_assertion(f.admin,f.scope,self.h.ref['assertion_id'],body={'text':'memory revised draft'},source_id=self.h.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic L2 revision',operation_id='context-draft')
        result=self.context.build(f.agent,f.scope,task='memory',include_l2=True,include_resident_summary=True)
        self.assertEqual([i['section'] for i in result['items']],['resident_summary','L2'])
        self.assertEqual(result['items'][0]['knowledge_references'][0]['assertion_revision'],1)
        self.assertEqual(result['items'][1]['ref']['revision'],2)
    def test_missing_and_other_principal_summaries_are_not_loaded_or_created(self):
        f=self.f;before=f.store.db.total_changes;self.assertEqual(self.build()['resident_summary']['state'],'missing')
        self.assertEqual(f.store.db.total_changes,before)
        self.generate();result=self.context.build(f.admin,f.scope,task='nonmatching',include_resident_summary=True)
        self.assertEqual(result['items'],[]);self.assertFalse(result['resident_summary']['used'])

    def test_existing_default_contract_keeps_originals_even_with_a_ready_draft(self):
        self.generate();result=self.context.build(self.f.agent,self.f.scope,task='nonmatching')
        self.assertEqual(result['schema'],'seraph.memory-context/1');self.assertNotIn('resident_summary',result)
        self.assertEqual([item['section'] for item in result['items']],['L3'])
