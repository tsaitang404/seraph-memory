"""Frozen extraction hints remain weak, versioned and private after stop."""
import copy
import json
import unittest
from unittest.mock import patch
import test_extraction_alias_candidate_boundary as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.entity_aliases import EntityAliases, SYSTEM
from seraph_platform.extraction import Extraction
from seraph_platform.extraction_aliases import current, historical_shape, LEGACY


class ExtractionAliasBindingTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ExtractionAliasBoundaryTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.entity=self.h.entity;self.calls=[];self.hook=None;outer=self
        class Transport:
            def language(self,config,*,instructions,content):
                request=json.loads(content);outer.calls.append(request)
                if outer.hook:outer.hook()
                segment=request['segments'][0];quote=segment['text']
                return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=dict(text=quote),evidence=dict(segment_id=segment['id'],quote=quote))]))
        self.api=Extraction(self.f.store,transport=Transport())
    def enqueue(self,**kw):
        args=dict(source_id=self.h.source['source_id'],source_revision=1,model_revision=1);args.update(kw);return self.api.enqueue(self.f.agent,self.f.scope,**args)
    def process(self):return self.api.run_one(self.f.agent,self.f.scope)
    def aliases(self,values,version=1):
        return EntityAliases(self.f.store).set(self.f.agent,self.f.scope,entity_id=self.entity,aliases=values,expected_revision=version,reason='Synthetic extraction hint change',operation_id='extraction-alias-change-'+str(version))
    def test_frozen_context_refs_and_model_request_keep_hints_separate(self):
        job=self.enqueue();payload=job['payload'];hint=payload['alias_context']['candidates']['items'][0]
        self.assertEqual(payload['entity_ids'],[]);self.assertEqual(hint['entity_id'],self.entity);self.assertIn(dict(type='entity',id=self.entity,revision=1),job['input_versions']);self.assertIn(dict(type='source',id=hint['alias_source_id'],revision=1),job['input_versions'])
        self.assertEqual(self.process()['state'],'succeeded');request=self.calls[0];self.assertEqual(request['entities'],[]);self.assertEqual(request['weak_entity_candidates'],payload['alias_context']['candidates']);self.assertFalse(request['weak_entity_candidates']['identity_proven'])
    def test_current_alias_change_supersedes_before_model(self):
        job=self.enqueue();self.aliases(['Host B']);self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.calls,[])
    def test_entity_change_supersedes_selected_hint(self):
        job=self.enqueue();self.f.store.revise_entity(self.f.admin,self.f.scope,self.entity,name='Changed host',description='',expected_revision=1,reason='Changed selected endpoint',operation_id='changed-hint-entity');self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.calls,[])
    def test_alias_change_during_model_call_saves_no_claim(self):
        job=self.enqueue();self.hook=lambda:self.aliases(['Host B']);result=self.process();self.assertEqual(result['state'],'superseded');self.assertIsNone(result['result']);self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)
    def test_empty_baseline_then_creation_and_clear_is_not_original_absence(self):
        self.aliases([]);job=self.enqueue();self.assertEqual(job['payload']['alias_context']['candidates']['items'],[]);self.aliases(['Host A'],2);self.aliases([],3)
        self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.calls,[])
    def test_completely_new_alias_source_invalidates_empty_inventory_match(self):
        self.aliases([]);job=self.enqueue();other=self.f.entity(external_key='new-alias-entity')['entity_id'];EntityAliases(self.f.store).set(self.f.agent,self.f.scope,entity_id=other,aliases=['Host A'],expected_revision=0,reason='New source alias',operation_id='new-hint-source')
        self.assertFalse(current(self.f.store,self.f.scope,job['payload'],job['input_versions']));self.assertEqual(self.process(),{'state':'idle'})
    def test_exact_enqueue_retry_and_successful_historical_get_retain_frozen_hint(self):
        job=self.enqueue();self.assertEqual(job,self.enqueue());done=self.process();self.aliases(['Host B']);before=list(self.f.store.db.iterdump());saved=self.api.get(self.f.agent,self.f.scope,done['id'])
        self.assertEqual(saved['payload'],job['payload']);self.assertEqual(saved['state'],'succeeded');self.assertEqual(saved['payload']['alias_context']['candidates']['items'][0]['display_alias'],'Host A');self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_forged_quote_alias_digest_or_inventory_cannot_enter_current_queue(self):
        job=self.enqueue()
        for mutate in (lambda p:p['alias_context'].update(inventory_digest='0'*64),lambda p:p['alias_context']['candidates']['items'][0].update(aliases_digest='0'*64),lambda p:p['alias_context']['candidates']['items'][0].update(start=1,end=7),lambda p:p['alias_context']['candidates'].update(identity_proven=True)):
            payload=copy.deepcopy(job['payload']);mutate(payload);self.assertFalse(current(self.f.store,self.f.scope,payload,job['input_versions']))
    def test_explicit_entity_overlap_does_not_duplicate_native_version_refs(self):
        job=self.enqueue(entity_ids=[self.entity]);refs=job['input_versions'];self.assertEqual(sum(r['type']=='entity' and r['id']==self.entity for r in refs),1);self.assertEqual(self.process()['state'],'succeeded');self.assertEqual(self.calls[0]['entities'][0]['id'],self.entity)
    def test_old_recipe_jobs_are_not_silently_run_with_new_prompt(self):
        job=self.enqueue();payload={k:v for k,v in job['payload'].items() if k!='alias_context'};payload['recipe']=LEGACY;refs=job['input_versions'][:2]
        self.assertTrue(historical_shape(payload,self.f.scope,refs))
        old=self.api.queue.enqueue(self.f.agent,self.f.scope,kind='knowledge.extract',dedupe_key='extract:'+digest([payload,refs]),payload=payload,input_versions=refs);self.assertEqual(old['state'],'superseded')
    def test_stopped_alias_blocks_saved_payload_and_queued_model_use(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        job=self.enqueue();self.process();self.f.store.revise_entity(self.f.admin,self.f.scope,self.entity,name='Host A',description='',expected_revision=1,reason='New generation',operation_id='alias-stop-generation');pending=self.enqueue()
        f=self.f;sid=f.store.db.execute('SELECT id FROM sources WHERE system=? AND external_id=?',(SYSTEM,self.entity)).fetchone()[0]
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=sid);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic alias stop',operation_id='extract-alias-stop-record',confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='extract-alias-stop',confirm_local_stop=True)
        with self.assertRaises(PlatformError) as error:self.api.get(f.agent,f.scope,job['id'])
        self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED');self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(len(self.calls),1)
    def test_negative_alias_inventory_budget_fails_without_queue_or_receipt(self):
        before=list(self.f.store.db.iterdump())
        with patch('seraph_platform.extraction_aliases.MAX_HEADS',0),self.assertRaises(PlatformError):self.enqueue()
        self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_hint_truncation_preserves_one_hundred_ref_budget_for_zero_or_eighty_explicit_entities(self):
        for index in range(50):
            entity=self.f.entity(external_key='hint-many-'+str(index))['entity_id']
            EntityAliases(self.f.store).set(self.f.agent,self.f.scope,entity_id=entity,aliases=['Host A'],expected_revision=0,reason='Synthetic bounded hints',operation_id='hint-many-'+str(index))
        first=self.enqueue();hints=first['payload']['alias_context']['candidates'];self.assertEqual(len(hints['items']),49);self.assertEqual(hints['matched_candidate_count'],51);self.assertTrue(hints['truncated']);self.assertEqual(len(first['input_versions']),100)
        explicit=[self.f.entity(external_key='explicit-many-'+str(index))['entity_id'] for index in range(80)]
        second=self.enqueue(entity_ids=explicit);hints=second['payload']['alias_context']['candidates'];self.assertEqual(len(hints['items']),9);self.assertTrue(hints['truncated']);self.assertEqual(len(second['input_versions']),100)
