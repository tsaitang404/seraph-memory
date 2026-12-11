"""Append outbox events reach L2 without duplicating identity or origin roots."""
import json,unittest
import test_memory_cache as fixtures
from seraph_platform.extraction import Extraction
from seraph_platform.worker import PipelineWorker
from seraph_platform.trust import EvidenceTrust


class SegmentFacts:
 def language(self,values,*,instructions,content):
  request=json.loads(content)
  facts=[{'body':{'text':segment['text'].strip()},'evidence':{'segment_id':segment['id'],'quote':segment['text'].strip()}}
   for segment in request['segments'] if segment['text'].strip()]
  return json.dumps({'schema':'seraph.extraction/1','facts':facts})


class CacheAppendPipelineTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.key=self.f.create(content='Alpha fact.',auto_compress=False)['cache_id']
  self.worker=PipelineWorker(self.f.store,transport=SegmentFacts());self.extraction=Extraction(self.f.store,transport=SegmentFacts())
 def dispatch(self):
  result=self.worker.dispatch(self.f.agent,self.f.scope,limit=1000);self.assertEqual(result['state'],'dispatched');return result
 def extract(self):
  result=self.extraction.run_one(self.f.agent,self.f.scope);self.assertEqual(result['state'],'succeeded');return result
 def append(self,**kw):
  args=dict(fragment='\nBeta fact.',expected_revision=1,reason='Synthetic append pipeline',operation_id='append-pipeline-write');args.update(kw)
  return self.f.cache.append(self.f.agent,self.f.scope,self.key,**args)
 def test_new_suffix_is_extracted_existing_fact_reuses_identity_and_origin_root(self):
  self.dispatch();first=self.extract();alpha=first['result']['ingested'][0]['assertion_id']
  receipt=self.append();self.assertEqual(receipt['revision'],2);self.dispatch();second=self.extract()
  self.assertEqual(second['result']['ingested'][0]['assertion_id'],alpha)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],2)
  evidence=self.f.store.get_assertion(self.f.agent,self.f.scope,alpha)['evidence'];self.assertEqual(len(evidence),2)
  trust=EvidenceTrust(self.f.store)
  roots=[trust.source_get(self.f.agent,self.f.scope,ref['source_id'])['lineage']['roots'] for ref in evidence]
  self.assertEqual(roots[0],roots[1]);self.assertEqual(len(roots[0]),1)
  before=list(self.f.store.db.iterdump());self.assertEqual(self.append(),receipt);self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.dispatch();self.assertEqual(self.extraction.run_one(self.f.agent,self.f.scope)['state'],'idle')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM extraction_claims').fetchone()[0],3)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_multiple_appends_before_dispatch_preserve_each_archived_input(self):
  self.append();self.append(fragment='\nGamma fact.',expected_revision=2,operation_id='append-pipeline-third')
  self.dispatch();results=[self.extract() for _ in range(3)]
  self.assertEqual(sum(len(result['result']['ingested']) for result in results),6)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],3)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM l1_archives').fetchone()[0],3)
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['content'],'Alpha fact.\nBeta fact.\nGamma fact.')
  self.assertEqual(self.extraction.run_one(self.f.agent,self.f.scope)['state'],'idle')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_append_to_model_summary_keeps_derived_prefix_and_still_extracts_new_text(self):
  key=self.f.create(name='memory/summary.md',operation_id='append-summary-create')['cache_id']
  self.f.extract_pending();self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  head=self.f.cache.get(self.f.agent,self.f.scope,key);trust=EvidenceTrust(self.f.store)
  self.assertTrue(trust.source_get(self.f.agent,self.f.scope,head['source_id'])['lineage']['model_derived'])
  self.f.cache.append(self.f.agent,self.f.scope,key,fragment='\nDelta fact.',expected_revision=2,reason='Synthetic mixed cache',operation_id='append-mixed')
  mixed=self.f.cache.get(self.f.agent,self.f.scope,key)
  self.assertTrue(trust.source_get(self.f.agent,self.f.scope,head['source_id'])['lineage']['model_derived'])
  self.assertEqual(mixed['content_origin'],'restored_summary');self.assertEqual(mixed['derived_from']['kind'],'append')
  self.dispatch();found=False
  for _ in range(10):
   outcome=self.extraction.run_one(self.f.agent,self.f.scope)
   if outcome['state']=='idle':break
   self.assertEqual(outcome['state'],'succeeded')
   job=self.extraction.queue.get(self.f.agent,self.f.scope,outcome['id'])
   source=self.f.store.get_source(self.f.agent,self.f.scope,job['payload']['source_id'],1)
   if source['content']==mixed['content']:
    found=True;self.assertEqual(len(outcome['result']['ingested'])+len(outcome['result']['review']),2)
    self.assertTrue(trust.source_get(self.f.agent,self.f.scope,source['source_id'])['lineage']['model_derived'])
    trust.source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,
     status='verified',origin_family='synthetic-review',origin_ref='mixed-cache',reason='Synthetic source review',operation_id='append-mixed-attest')
    from seraph_platform.promotion import Promotion
    with self.f.store.transaction():
     reason,_=Promotion(self.f.store)._source_candidate(self.f.scope,source['source_id'],1)
    self.assertEqual(reason,'MODEL_DERIVED_SOURCE')
  self.assertTrue(found);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  from seraph_platform.source_lineage import SourceLineage
  graph=SourceLineage(self.f.store).descendants(self.f.admin,self.f.scope,source_id=head['source_id'])
  self.assertIn('l1_append',{edge['kind'] for edge in graph['edges']});self.assertFalse(graph['truncated'])
  for index in range(3):
   self.f.cache.append(self.f.agent,self.f.scope,key,fragment='.',expected_revision=3+index,reason='Synthetic repeated append',operation_id='append-mixed-repeat-'+str(index))
  latest=self.f.cache.get(self.f.agent,self.f.scope,key)
  self.assertEqual(latest['derived_from']['parent_source_revision'],5)
  self.assertTrue(trust.source_get(self.f.agent,self.f.scope,head['source_id'])['lineage']['model_derived'])
  ancestors=trust.lineage(self.f.scope,head['source_id'],latest['source_revision'])
  self.assertTrue(ancestors['derived']);self.assertFalse(ancestors['invalid_ancestor'])
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  from seraph_platform import PlatformError
  requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.admin,self.f.scope,source_id=head['source_id'])
  record=requests.record(self.f.admin,self.f.scope,review=review,reason='Synthetic mixed source stop',operation_id='append-mixed-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,
   reason='Synthetic mixed source stop',operation_id='append-mixed-stop',confirm_local_stop=True)
  with self.assertRaises(PlatformError):self.f.cache.get(self.f.agent,self.f.scope,key)
