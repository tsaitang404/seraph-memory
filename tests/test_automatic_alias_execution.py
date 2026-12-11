"""Alias-only and mixed native execution preserves identity and atomicity."""
import copy
import unittest
from unittest.mock import patch
import test_adjustment_execution as fixtures
from seraph_platform import PlatformError
from seraph_platform.entity_aliases import EntityAliases
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks, KIND
from seraph_platform.worker import PipelineWorker
from seraph_platform.core import digest
from seraph_platform.tool_outputs import validate


class AutomaticAliasTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def build(self,**kw):
        args=dict(alias_additions=['Primary host'],initial_aliases=['Original host']);args.update(kw);self.h.build(**args)
    def aliases(self,index=0):return EntityAliases(self.f.store).get(self.f.agent,self.f.scope,entity_id=self.h.entities[index])
    def test_alias_only_has_independent_revision_and_no_fact_or_identity_changes(self):
        self.build();f=self.f;tables=('entities','entity_revisions','entity_keys','assertion_revisions','review_revisions','acceptances')
        before={t:[tuple(r) for r in f.store.db.execute('SELECT * FROM '+t)] for t in tables}
        preview=self.h.preview();item=preview['items'][0];self.assertFalse(item['description_change']);self.assertEqual(item['alias_change'],dict(previous_revision=1,revision=2,added_count=1,changed=True));self.assertEqual(item['confidence'],.9)
        result=self.h.apply(preview);self.assertTrue(result['aliases_changed']);self.assertFalse(result['knowledge_changed']);self.assertFalse(result['labels_changed']);self.assertNotIn('revision',result['items'][0])
        self.assertEqual(self.aliases()['revision'],2);self.assertEqual([a['display_alias'] for a in self.aliases()['aliases']],['Original host','Primary host'])
        for t in tables:self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM '+t)],before[t])
        snapshot=list(f.store.db.iterdump());self.assertEqual(self.h.apply(preview),result);self.assertEqual(list(f.store.db.iterdump()),snapshot)
    def test_absent_alias_source_initializes_at_revision_one(self):
        self.build(initial_aliases=None);preview=self.h.preview();self.assertEqual(preview['items'][0]['alias_change']['previous_revision'],0);self.h.apply(preview);self.assertEqual(self.aliases()['revision'],1)
    def test_description_tags_and_aliases_commit_three_independent_changes(self):
        self.build(tag_additions=['host'],initial_tags=['production'],mixed=True);preview=self.h.preview();result=self.h.apply(preview)
        self.assertTrue(result['knowledge_changed']);self.assertTrue(result['labels_changed']);self.assertTrue(result['aliases_changed']);self.assertEqual(result['items'][0]['revision'],3)
        self.assertEqual(result['items'][0]['tag_change']['revision'],2);self.assertEqual(result['items'][0]['alias_change']['revision'],2);self.assertEqual(self.aliases()['revision'],2)
    def test_alias_and_tag_only_combination_does_not_create_entity_revision(self):
        self.build(tag_additions=['host'],initial_tags=['production']);result=self.h.apply()
        self.assertFalse(result['knowledge_changed']);self.assertTrue(result['labels_changed']);self.assertTrue(result['aliases_changed']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entities[0])['current_revision'],2)
    def test_alias_failure_after_tag_write_rolls_back_whole_batch(self):
        self.build(tag_additions=['host'],initial_tags=['production'],mixed=True);preview=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append
        def interrupted(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic alias interruption')
        with patch.object(EntityAliases,'append',side_effect=interrupted,autospec=True),self.assertRaises(RuntimeError):self.h.apply(preview)
        self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertTrue(self.h.apply(preview)['aliases_changed'])
    def test_description_failure_after_alias_write_rolls_back_alias_index_and_receipts(self):
        self.build(mixed=True);preview=self.h.preview();before=list(self.f.store.db.iterdump());native=self.f.store.revise_entity
        def interrupted(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic description interruption')
        with patch.object(self.f.store,'revise_entity',side_effect=interrupted),self.assertRaises(RuntimeError):self.h.apply(preview)
        self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_second_entity_failure_rolls_back_all_first_entity_changes(self):
        self.build(count=2);preview=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append;calls=[]
        def interrupted(*a,**kw):
            result=native(*a,**kw);calls.append(kw['entity_id'])
            if len(calls)==2:raise RuntimeError('Synthetic second alias interruption')
            return result
        with patch.object(EntityAliases,'append',side_effect=interrupted,autospec=True),self.assertRaises(RuntimeError):self.h.apply(preview)
        self.assertEqual(len(calls),2);self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_capacity_holds_every_requested_action_and_no_partial_tag_summary(self):
        self.build(initial_aliases=['alias'+str(i) for i in range(128)],tag_additions=['host'],initial_tags=['production'],mixed=True)
        preview=self.h.preview();self.assertEqual(preview['items'][0]['reason'],'ALIAS_CAPACITY_OR_FORMAT');self.assertNotIn('tag_change',preview['items'][0]);self.assertNotIn('alias_change',preview['items'][0]);validate('adjustment_execution_preview',preview)
        result=self.h.apply(preview);self.assertFalse(result['knowledge_changed']);self.assertFalse(result['labels_changed']);self.assertFalse(result['aliases_changed']);self.assertEqual(self.aliases()['revision'],1)
    def test_disabled_alias_action_holds_other_requested_changes(self):
        self.build(aliases_enabled=False,tag_additions=['host'],mixed=True);preview=self.h.preview();self.assertEqual(preview['items'][0]['reason'],'ACTION_DISABLED');result=self.h.apply(preview);self.assertFalse(result['aliases_changed']);self.assertFalse(result['labels_changed']);self.assertFalse(result['knowledge_changed'])
    def test_disabled_description_prevents_alias_part(self):
        self.build(description_enabled=False,mixed=True);self.assertEqual(self.h.preview()['items'][0]['reason'],'ACTION_DISABLED');self.assertFalse(self.h.apply()['aliases_changed'])
    def test_equivalent_spelling_is_noop_preserving_original_alias_display(self):
        self.build(alias_additions=['ＯＲＩＧＩＮＡＬ  HOST']);preview=self.h.preview();self.assertEqual(preview['items'][0]['action'],'no_change');self.assertFalse(preview['items'][0]['alias_change']['changed'])
        result=self.h.apply(preview);self.assertFalse(result['aliases_changed']);self.assertEqual(self.aliases()['revision'],1);self.assertEqual(self.aliases()['aliases'][0]['display_alias'],'Original host')
    def test_semantic_change_and_unverified_identity_are_held(self):
        self.build(meaning='changed');self.assertEqual(self.h.preview()['items'][0]['reason'],'MEANING_EQUIVALENCE_REQUIRED');self.assertFalse(self.h.apply()['aliases_changed'])
    def test_unverified_identity_does_not_become_verified_by_adding_alias(self):
        self.build(identity=False,confidence=1);self.assertEqual(self.h.preview()['items'][0]['reason'],'NATIVE_ELIGIBILITY_REQUIRED');self.assertFalse(self.h.apply()['aliases_changed'])
    def test_invalid_alias_format_holds_whole_patch(self):
        self.build(alias_additions=['Invisible\u200bname'],tag_additions=['host'],mixed=True);preview=self.h.preview();self.assertEqual(preview['items'][0]['reason'],'ALIAS_CAPACITY_OR_FORMAT');self.assertNotIn('tag_change',preview['items'][0]);self.assertFalse(self.h.apply(preview)['aliases_changed'])
    def test_low_native_confidence_is_not_replaced_by_model_score(self):
        self.build(confidence=.8);self.assertEqual(self.h.preview()['items'][0]['reason'],'CONFIDENCE_BELOW_THRESHOLD');self.assertFalse(self.h.apply()['aliases_changed'])
    def test_alias_change_after_preview_rejects_old_execution(self):
        self.build();preview=self.h.preview();EntityAliases(self.f.store).append(self.f.agent,self.f.scope,entity_id=self.h.entities[0],aliases=['Human alias'],expected_revision=1,reason='Human edit',operation_id='human-alias-edit');before=list(self.f.store.db.iterdump())
        with self.assertRaises(PlatformError):self.h.apply(preview)
        self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_internal_alias_rewrite_during_description_causes_rollback(self):
        self.build(mixed=True);preview=self.h.preview();before=list(self.f.store.db.iterdump());native=self.f.store.revise_entity
        def unexpected(*a,**kw):
            result=native(*a,**kw);EntityAliases(self.f.store).set(self.f.agent,self.f.scope,entity_id=self.h.entities[0],aliases=['Unexpected alias'],expected_revision=2,reason='Synthetic unexpected rewrite',operation_id='alias-unexpected');return result
        with patch.object(self.f.store,'revise_entity',side_effect=unexpected),self.assertRaises(PlatformError):self.h.apply(preview)
        self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_manual_lock_blocks_alias_write(self):
        self.build();KnowledgeLocks(self.f.store).set(self.f.admin,self.f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Human lock',operation_id='alias-lock');self.assertEqual(self.h.preview()['items'][0]['reason'],'MANUAL_LOCK');self.assertFalse(self.h.apply()['aliases_changed'])
    def test_l3_alias_metadata_does_not_need_or_change_fact_acceptance(self):
        self.build(accepted=True);before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')];self.assertTrue(self.h.apply()['aliases_changed']);self.assertEqual([tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')],before)
    def test_l3_description_permission_failure_rolls_back_earlier_alias_write(self):
        self.build(accepted=True,mixed=True);preview=self.h.preview();before=list(self.f.store.db.iterdump())
        with self.assertRaises(PlatformError):self.h.apply(preview)
        self.assertEqual(list(self.f.store.db.iterdump()),before)
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','work','accept']);result=self.h.apply(preview);self.assertTrue(result['aliases_changed']);self.assertTrue(result['knowledge_changed'])
    def test_default_worker_commits_saved_alias_assessment_once_and_reads_native_completion(self):
        self.build();f=self.f
        class Transport:
            def language(self,*a,**kw):raise AssertionError('Reuse saved synthetic model outcomes')
            def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
        worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);first=worker.step(f.agent,f.scope)
        self.assertTrue(first['execution']['aliases_changed']);self.assertFalse(first['execution']['knowledge_changed']);self.assertEqual(self.aliases()['revision'],2)
        saved=AdjustmentExecutionTasks(f.store).get(f.agent,f.scope,first['execution']['job_id']);self.assertTrue(saved['result']['aliases_changed'])
        second=worker.step(f.agent,f.scope);self.assertFalse(second['execution'].get('aliases_changed',False));self.assertEqual(self.aliases()['revision'],2);self.assertEqual(len(self.h.calls),2)
    def test_old_execution_task3_is_not_adopted_with_new_alias_capability(self):
        self.build();f=self.f;tasks=AdjustmentExecutionTasks(f.store);current=tasks.enqueue(f.agent,f.scope,assessment_job_id=self.h.key)
        payload=dict(current['payload'],schema='seraph.adjustment-execution-task/3');payload['recipe_digest']=digest(dict(schema=payload['schema'],recipe='native-atomic-description-and-label-execution-v3'))
        old=tasks.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='adjust-execute:'+digest(payload),payload=payload,input_versions=current['input_versions']);self.assertEqual(old['state'],'superseded')
        self.assertTrue(tasks.run_one(f.agent,f.scope)['result']['aliases_changed'])
    def test_default_worker_fresh_planning_assessment_and_three_changes(self):
        from seraph_platform.trust import EvidenceTrust
        self.build(tag_additions=['host'],initial_tags=['production'],mixed=True);f=self.f;entity=self.h.entities[0]
        f.store.revise_entity(f.admin,f.scope,entity,name='Host 0',description='A host runs a service.',expected_revision=2,reason='New synthetic baseline',operation_id='triple-new-baseline')
        EvidenceTrust(f.store).identity_attest(f.admin,f.scope,entity,entity_revision=3,expected_attestation_revision=1,status='verified',namespace='execution-fixture',external_key='0',reason='Current independent identity',operation_id='triple-new-identity')
        base=self.h.transport
        class Transport:
            def language(self,*a,**kw):return base.language(*a,**kw)
            def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
        worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);result=worker.step(f.agent,f.scope)
        self.assertEqual(result['adjustment']['state'],'succeeded');self.assertEqual(result['assessment']['state'],'succeeded');self.assertTrue(result['execution']['aliases_changed']);self.assertTrue(result['execution']['labels_changed']);self.assertTrue(result['execution']['knowledge_changed']);self.assertEqual(len(self.h.calls),4)
        self.assertEqual(self.aliases()['revision'],2);self.assertEqual(f.store.get_entity(f.agent,f.scope,entity)['current_revision'],4)
    def test_closed_contract_rejects_mislabelled_alias_results(self):
        self.build();result=self.h.apply()
        for mutate in (lambda v:v.update(aliases_changed=False),lambda v:v.pop('aliases_changed'),lambda v:v.update(schema='seraph.adjustment-execution-result/3'),lambda v:v['items'][0].update(revision=3),lambda v:v['items'][0]['alias_change'].update(added_count=0)):
            value=copy.deepcopy(result);mutate(value)
            with self.assertRaises(PlatformError):validate('adjustment_execution_apply',value)
