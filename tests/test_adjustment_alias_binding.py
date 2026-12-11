"""Alias head/absence changes fence model work without becoming identity proof."""
import copy
import json
import unittest
from unittest.mock import patch
import test_adjustment_tasks as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import digest, encode
from seraph_platform.entity_aliases import EntityAliases, SYSTEM
from seraph_platform.adjustment_tasks import inputs_current, versions, AdjustmentTasks
from seraph_platform.adjustment_views import AdjustmentViews
from seraph_platform.skills import SkillRegistry, CONTRACTS
from seraph_platform.adjustment_skills import resolve
from seraph_platform.tool_outputs import validate


class AdjustmentAliasBindingTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.AdjustmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.entity=self.h.h.entity;self.api=EntityAliases(self.f.store);self.views=AdjustmentViews(self.f.store)
    def set(self,aliases,expected=0):
        return self.api.set(self.f.agent,self.f.scope,entity_id=self.entity,aliases=aliases,expected_revision=expected,reason='Synthetic alias dependency',operation_id='alias-binding-'+str(expected))
    def test_display_aliases_are_loaded_and_independently_pinned_not_used_as_evidence(self):
        saved=self.set(['Host A']);job=self.h.enqueue();head=job['payload']['alias_heads'][0]
        self.assertEqual(head['revision'],1);self.assertEqual(head['content_digest'],digest(saved['aliases']));self.assertIn(dict(type='source',id=head['source_id'],revision=1),job['input_versions'])
        self.assertEqual(self.h.process()['state'],'succeeded');context=self.h.h.calls[0]
        self.assertEqual(context['schema'],'seraph.adjustment-context/3');self.assertEqual(context['targets'][0]['fields']['aliases'],['Host A'])
        self.assertNotIn(head['source_id'],[e['reference']['source_id'] for e in context['evidence']])
    def test_first_alias_assignment_supersedes_absent_baseline_before_model_call(self):
        job=self.h.enqueue();self.assertEqual(job['payload']['alias_heads'],[dict(entity_id=self.entity,source_id=None,revision=0,content_digest=digest([]))]);self.set(['Host A'])
        self.assertEqual(self.h.process(),{'state':'idle'});self.assertEqual(self.h.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.h.calls,[])
    def test_create_then_clear_is_not_original_absence(self):
        job=self.h.enqueue();self.set(['Host A']);self.set([],1)
        self.assertFalse(inputs_current(self.f.store,self.f.scope,job['payload'],job['input_versions']));self.assertEqual(self.h.process(),{'state':'idle'})
    def test_alias_change_during_model_call_discards_result_without_entity_edit(self):
        self.set(['Host A']);self.h.enqueue();self.h.h.hook=lambda:self.set(['Host B'],1)
        self.assertEqual(self.h.process()['state'],'superseded');self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)['current_revision'],1)
    def test_saved_proposal_retains_exact_positive_alias_history(self):
        self.set(['Host A']);job=self.h.enqueue();done=self.h.process();self.set(['Host B'],1);before=list(self.f.store.db.iterdump())
        value=self.views.get(self.f.agent,self.f.scope,job['id'])
        self.assertEqual(value['plan_state'],'available');self.assertEqual(value['current_inputs']['state'],'stale');self.assertEqual(value['plan'],done['result']);self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_saved_original_absence_stays_empty_after_assignment(self):
        job=self.h.enqueue();done=self.h.process();self.set(['Host A'])
        value=self.views.get(self.f.agent,self.f.scope,job['id']);self.assertEqual(value['plan_state'],'available');self.assertEqual(value['plan'],done['result']);self.assertEqual(value['current_inputs']['state'],'stale')
    def test_missing_forged_or_duplicate_alias_dependencies_are_rejected(self):
        self.set(['Host A']);job=self.h.enqueue();head=job['payload']['alias_heads'][0]
        for replacement in ([],[dict(head,revision=True)],[dict(head,content_digest='0'*64)],[head,head]):
            payload=dict(job['payload'],alias_heads=replacement)
            self.assertFalse(inputs_current(self.f.store,self.f.scope,payload,versions(payload,self.f.scope)))
        payload=dict(job['payload']);payload.pop('alias_heads');self.assertFalse(inputs_current(self.f.store,self.f.scope,payload,job['input_versions']))
    def test_alias_proposal_uses_loaded_names_but_cannot_write_aliases(self):
        self.set(['Host A']);outer=self
        class Language:
            def language(self,config,*,instructions,content):
                context=json.loads(content);target=context['targets'][0];outer.assertEqual(target['fields']['aliases'],['Host A'])
                return encode(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch={'add_aliases':['Host A','Host B']},evidence_ids=[context['evidence'][0]['id']],reason='Synthetic alias candidate',confidence=.99)]))
        tasks=AdjustmentTasks(self.f.store,transport=Language());tasks.enqueue(self.f.agent,self.f.scope,**self.h.args());done=tasks.run_one(self.f.agent,self.f.scope)
        self.assertEqual(done['state'],'succeeded');self.assertEqual(done['result']['proposal']['changes'][0]['patch'],{'add_aliases':['Host B']})
        self.assertEqual(self.api.get(self.f.agent,self.f.scope,entity_id=self.entity)['aliases'],[dict(display_alias='Host A',normalized_alias='host a')]);self.assertFalse(done['result']['knowledge_changed'])
    def test_source_stop_fences_queued_generation_and_suppresses_saved_plan(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        self.set(['Host A']);job=self.h.enqueue();self.h.process();self.f.store.revise_entity(self.f.admin,self.f.scope,self.entity,name='Host',description='Changed baseline',expected_revision=1,reason='Next synthetic generation',operation_id='alias-new-target');queued=self.h.enqueue()
        f=self.f;source=f.store.db.execute('SELECT id FROM sources WHERE system=? AND external_id=?',(SYSTEM,self.entity)).fetchone()[0]
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic alias stop',operation_id='alias-binding-stop-record',confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='alias-binding-stop',confirm_local_stop=True)
        self.assertEqual(self.h.process(),{'state':'idle'});self.assertEqual(self.h.api.get(f.agent,f.scope,queued['id'])['state'],'superseded')
        value=self.views.get(f.agent,f.scope,job['id']);self.assertIsNone(value['plan']);self.assertIsNone(value['plan_digest']);self.assertNotEqual(value['plan_state'],'available')
    def test_old_context2_skill_retry_is_historical_not_silently_upgraded(self):
        f=self.f;registry=SkillRegistry(f.store);args=dict(purpose='adjust',instructions='Historical tag-aware guidance',expected_revision=0,reason='Old context',operation_id='old-context2-draft')
        with patch.dict(CONTRACTS,adjust=('seraph.adjustment-context/2','seraph.adjustment-proposal/1')):
            draft=registry.save_draft(f.admin,f.scope,'team.alias-adjust',**args);published=registry.publish(f.admin,f.scope,'team.alias-adjust',expected_revision=1,release_version='1.0.0',reason='Old publication',operation_id='old-context2-publish')
        validate('skill_get',registry.get(f.agent,f.scope,'team.alias-adjust'),arguments=dict(skill_id='team.alias-adjust'))
        before=list(f.store.db.iterdump());self.assertEqual(registry.save_draft(f.admin,f.scope,'team.alias-adjust',**args),draft)
        self.assertEqual(registry.publish(f.admin,f.scope,'team.alias-adjust',expected_revision=1,release_version='1.0.0',reason='Old publication',operation_id='old-context2-publish'),published);self.assertEqual(list(f.store.db.iterdump()),before)
        with self.assertRaises(PlatformError):resolve(f.store,f.agent,f.scope,'team.alias-adjust')
