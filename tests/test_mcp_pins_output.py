"""Fixed reference choices remain private, versioned and independently revalidated."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.context_pins import ContextPins
from seraph_platform.tool_outputs import validate

class PinsOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.p=ContextPins(self.f.store)
    def accepted(self,label='memory pinned output',**body):
        key,source=self.h.fact(label,**body)
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-'+label)
        return dict(assertion_id=key,assertion_revision=1,acceptance_revision=1),source
    def save(self,refs,revision=0,operation='pins-output-save'):
        return self.p.set(self.f.agent,self.f.scope,references=refs,expected_revision=revision,reason='Synthetic selection',operation_id=operation)
    def test_empty_and_historical_choices_remain_private_readonly(self):
        self.assertEqual(self.h.rpc('context_pins_get')['revision'],0)
        self.assertEqual(self.h.rpc('context_pins_inspect')['items'],[])
        ref,_=self.accepted();self.save([ref]);self.save([],1,'pins-output-clear');before=self.f.store.db.total_changes
        for version in ('2025-11-25','2025-03-26'):
            old=self.h.rpc('context_pins_get',dict(selection_revision=1),version=version)
            now=self.h.rpc('context_pins_get',version=version)
            self.assertEqual(old['references'],[ref]);self.assertFalse(old['current_eligibility_checked'])
            self.assertEqual(now['revision'],2);self.assertEqual(now['references'],[])
        other=self.p.get(self.f.owner,self.f.scope);validate('context_pins_get',other);self.assertEqual(other['revision'],0)
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_l3_old_body_survives_candidate_but_new_acceptance_omits_old_reference(self):
        ref,source=self.accepted();self.save([ref]);key=ref['assertion_id']
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body={'text':'memory pinned new candidate'},source_id=source,
            source_revision=1,expected_revision=1,reason='Synthetic',operation_id='pins-output-new')
        value=self.h.rpc('context_pins_inspect');self.assertEqual(value['items'][0]['reference'],ref)
        self.assertEqual(value['items'][0]['text'],'memory pinned output');self.assertEqual(value['items'][0]['current_revision'],2)
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=2,expected_assertion_revision=2,
            expected_acceptance_revision=1,reason='Synthetic new acceptance',operation_id='pins-output-accept-new')
        before=self.f.store.db.total_changes;value=self.h.rpc('context_pins_inspect')
        self.assertEqual(value['references'],[ref]);self.assertEqual(value['items'],[])
        self.assertEqual(value['omitted'][0]['reason'],'PIN_STALE_OR_UNAVAILABLE');self.assertEqual(self.f.store.db.total_changes,before)
    def test_changed_source_keeps_choice_without_delivering_old_body(self):
        ref,source=self.accepted();self.save([ref])
        self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id='memory pinned output',content='Changed source',
            expected_revision=1,operation_id='pins-output-source-change')
        before=self.f.store.db.total_changes;value=self.h.rpc('context_pins_inspect')
        self.assertEqual(value['references'],[ref]);self.assertEqual(value['items'],[])
        self.assertEqual(len(value['omitted']),1);self.assertEqual(self.f.store.db.total_changes,before)
    def test_invalid_partition_versions_and_claimed_eligibility_are_rejected(self):
        ref,_=self.accepted();self.save([ref]);value=self.h.rpc('context_pins_inspect')
        for update in ({'items':[]},{'references':[ref,ref]},{'revision':0},{'current_eligibility_checked':False},
                {'items':value['items']*2},{'scope_id':'other'}):
            bad=copy.deepcopy(value);bad.update(update)
            with self.assertRaises(PlatformError):validate('context_pins_inspect',bad,arguments=dict(scope_id=self.f.scope))
        bad=copy.deepcopy(value);bad['items'][0]['reference']['acceptance_revision']=2
        with self.assertRaises(PlatformError):validate('context_pins_inspect',bad)
        stored=self.h.rpc('context_pins_get')
        with self.assertRaises(PlatformError):validate('context_pins_get',stored,arguments=dict(selection_revision=2))
    def test_invalid_output_cannot_return_partial_pinned_text(self):
        import test_mcp_record_output as records
        ref,_=self.accepted();self.save([ref]);original,description=self.f.service.tools['context_pins_inspect']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['knowledge_changed']=True;return value
        self.f.service.tools['context_pins_inspect']=(broken,description)
        result=records.RecordOutputTests.raw(self,'context_pins_inspect',{})
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
    def test_mixed_live_and_omitted_references_form_exact_partition(self):
        first,source=self.accepted();second,_=self.accepted('memory second pinned output');self.save([first,second])
        self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id='memory pinned output',content='Changed source',
            expected_revision=1,operation_id='pins-output-mixed-source')
        value=self.h.rpc('context_pins_inspect')
        self.assertEqual([i['reference'] for i in value['items']],[second])
        self.assertEqual(value['omitted'][0]['ref']['assertion_id'],first['assertion_id'])
        for update in ({'omitted':[]},{'omitted':value['omitted']*2}):
            bad=copy.deepcopy(value);bad.update(update)
            with self.assertRaises(PlatformError):validate('context_pins_inspect',bad)
        bad=copy.deepcopy(value);bad['omitted'][0]['ref']['revision']=2
        with self.assertRaises(PlatformError):validate('context_pins_inspect',bad)
    def test_redirected_endpoint_warning_keeps_original_reference_identity(self):
        from seraph_platform.entity_redirects import EntityRedirects
        target=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='pins-output',external_key='target',type_key='host',
            name='Synthetic target',operation_id='pins-output-target')['entity_id']
        ref,_=self.accepted(subject_id=self.h.entity,predicate='hosts',object_entity_id=target);self.save([ref])
        with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.owner,self.f.scope,
            source_id=self.h.entity,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,
            expected_target_revision=1,reason='Synthetic',operation_id='pins-output-redirect')
        before=self.f.store.db.total_changes;value=self.h.rpc('context_pins_inspect');item=value['items'][0]
        self.assertEqual(item['reference'],ref);self.assertTrue(item['requires_identity_review'])
        self.assertFalse(item['entity_resolution']['identity_verification_transferred'])
        self.assertEqual(self.f.store.db.total_changes,before)
        bad=copy.deepcopy(value);bad['items'][0]['entity_resolution']['endpoints']={}
        with self.assertRaises(PlatformError):validate('context_pins_inspect',bad)
