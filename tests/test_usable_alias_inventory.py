"""Stopped alias content is excluded from fresh work, not historical guards."""
import copy
import unittest
from unittest.mock import patch
import test_extraction_alias_binding as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.entity_aliases import EntityAliases, SYSTEM
from seraph_platform.extraction_aliases import PREVIOUS, historical_shape
from seraph_platform.source_alias_candidates import SourceAliasCandidates
from seraph_platform.tool_outputs import validate


class UsableAliasInventoryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ExtractionAliasBindingTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.entity=self.h.entity
    def stop(self,entity):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        f=self.f;sid=f.store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=? AND external_id=?',(f.scope,SYSTEM,entity)).fetchone()[0]
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=sid);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic alias stop',operation_id='usable-stop-record-'+entity,confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='usable-stop-'+entity,confirm_local_stop=True)
        return sid
    def discover(self):return SourceAliasCandidates(self.f.store).get(self.f.agent,self.f.scope,source_id=self.h.h.source['source_id'],source_revision=1)
    def test_stopped_hint_fences_old_job_and_new_empty_hint_job_still_extracts(self):
        old=self.h.enqueue();self.stop(self.entity);self.assertEqual(self.h.process(),dict(state='idle'));self.assertEqual(self.h.calls,[])
        fresh=self.h.enqueue();self.assertNotEqual(fresh['id'],old['id']);self.assertEqual(fresh['payload']['alias_context']['schema'],'seraph.extraction-alias-context/2');self.assertEqual(fresh['payload']['alias_context']['candidates']['items'],[])
        result=self.h.process();self.assertEqual(result['state'],'succeeded');self.assertEqual(len(result['result']['ingested']),1);self.assertEqual(self.h.calls[0]['weak_entity_candidates']['inventory_scope'],'usable_alias_sources')
        with self.assertRaises(PlatformError):self.h.api.get(self.f.agent,self.f.scope,old['id'])
        self.assertEqual(self.h.api.get(self.f.agent,self.f.scope,fresh['id'])['state'],'succeeded')
    def test_other_matching_alias_survives_and_blocked_content_is_never_read(self):
        other=self.f.entity(external_key='usable-other')['entity_id'];EntityAliases(self.f.store).set(self.f.agent,self.f.scope,entity_id=other,aliases=['Host A'],expected_revision=0,reason='Other valid alias',operation_id='usable-other-alias')
        blocked=self.stop(self.entity);native=self.f.store._source
        def guarded(scope,sid,version):
            if sid==blocked:raise AssertionError('Stopped alias content must not be read')
            return native(scope,sid,version)
        before=list(self.f.store.db.iterdump())
        with patch.object(self.f.store,'_source',side_effect=guarded):value=self.discover();fresh=self.h.enqueue()
        self.assertEqual({i['entity_id'] for i in value['items']},{other});self.assertEqual(value['matched_candidate_count'],1);self.assertEqual(value['examined_alias_count'],1);self.assertEqual(value['inventory_scope'],'usable_alias_sources')
        self.assertTrue(all(i['alias_source_id']!=blocked for i in fresh['payload']['alias_context']['candidates']['items']))
    def test_stop_of_nonmatching_source_also_invalidates_old_negative_baseline(self):
        self.h.aliases(['Unmentioned name']);old=self.h.enqueue();self.assertEqual(old['payload']['alias_context']['candidates']['items'],[]);self.stop(self.entity)
        self.assertEqual(self.h.process(),dict(state='idle'));fresh=self.h.enqueue();self.assertNotEqual(fresh['payload']['alias_context']['inventory_digest'],old['payload']['alias_context']['inventory_digest']);self.assertEqual(self.h.process()['state'],'succeeded')
    def test_empty_index_corrupt_source_is_not_silently_empty_in_either_path(self):
        other=self.f.entity(external_key='empty-corrupt')['entity_id'];self.f.store.record_source(self.f.agent,self.f.scope,system=SYSTEM,external_id=other,content='{}',operation_id='empty-corrupt-source');before=list(self.f.store.db.iterdump())
        for call in (self.discover,self.h.enqueue):
            with self.assertRaises(PlatformError) as error:call()
            self.assertEqual(error.exception.code,'IMPORT_INTEGRITY');self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_stopping_corrupt_source_unblocks_remaining_scope(self):
        other=self.f.entity(external_key='stopped-corrupt')['entity_id'];self.f.store.record_source(self.f.agent,self.f.scope,system=SYSTEM,external_id=other,content='{}',operation_id='stopped-corrupt-source');self.stop(other)
        self.assertEqual(self.discover()['items'][0]['entity_id'],self.entity);self.assertEqual(self.h.enqueue()['state'],'queued')
    def test_valid_cleared_source_is_still_validated_by_both_inventory_paths(self):
        other=self.f.entity(external_key='valid-cleared')['entity_id'];api=EntityAliases(self.f.store)
        api.set(self.f.agent,self.f.scope,entity_id=other,aliases=['Unmentioned name'],expected_revision=0,reason='Valid source',operation_id='valid-clear-create')
        api.set(self.f.agent,self.f.scope,entity_id=other,aliases=[],expected_revision=1,reason='Valid clear',operation_id='valid-clear-update')
        sid=self.f.store.db.execute('SELECT id FROM sources WHERE system=? AND external_id=?',(SYSTEM,other)).fetchone()[0];native=self.f.store._source;seen=[]
        def observed(scope,key,version):seen.append((key,version));return native(scope,key,version)
        with patch.object(self.f.store,'_source',side_effect=observed):self.discover()
        self.assertIn((sid,2),seen);seen.clear()
        with patch.object(self.f.store,'_source',side_effect=observed):self.h.enqueue()
        self.assertIn((sid,2),seen)
    def test_default_worker_extracts_new_l1_source_after_alias_stop(self):
        from seraph_platform.worker import PipelineWorker,L1_SYSTEM
        self.stop(self.entity);base=self.h.api.transport
        class Transport:
            def language(self,*args,**kw):return base.language(*args,**kw)
            def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
        self.f.store.record_source(self.f.agent,self.f.scope,system=L1_SYSTEM,external_id='new-source-after-alias-stop',content='Host A runs a service.',operation_id='new-source-after-alias-stop')
        result=PipelineWorker(self.f.store,transport=Transport(),refresh_resident_summary=False).step(self.f.agent,self.f.scope)
        self.assertEqual(result['extraction']['state'],'succeeded');self.assertEqual(result['extraction']['result']['created_entities'],0);self.assertEqual(self.h.calls[0]['weak_entity_candidates']['items'],[]);self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
    def test_current_contract_cannot_claim_stopped_sources_were_included(self):
        value=self.discover();self.assertEqual(value['schema'],'seraph.source-alias-candidates/2');validate('entity_source_alias_candidates',value)
        for mutation in (lambda v:v.pop('inventory_scope'),lambda v:v.update(inventory_scope='all_alias_sources'),lambda v:v.update(schema='seraph.source-alias-candidates/1')):
            bad=copy.deepcopy(value);mutation(bad)
            with self.assertRaises(PlatformError):validate('entity_source_alias_candidates',bad)
    def test_old_packet_and_recipe3_stay_readable_but_not_adopted_or_privacy_bypassed(self):
        current=self.h.enqueue();payload=copy.deepcopy(current['payload']);payload['recipe']=PREVIOUS;payload['alias_context']['schema']='seraph.extraction-alias-context/1';packet=payload['alias_context']['candidates'];packet['schema']='seraph.source-alias-candidates/1';packet.pop('inventory_scope')
        self.assertTrue(historical_shape(payload,self.f.scope,current['input_versions']))
        old=self.h.api.queue.enqueue(self.f.agent,self.f.scope,kind='knowledge.extract',dedupe_key='extract:'+digest([payload,current['input_versions']]),payload=payload,input_versions=current['input_versions']);self.assertEqual(old['state'],'superseded')
        self.assertEqual(self.h.api.get(self.f.agent,self.f.scope,old['id'])['payload'],payload);self.stop(self.entity)
        with self.assertRaises(PlatformError) as error:self.h.api.get(self.f.agent,self.f.scope,old['id'])
        self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED')
