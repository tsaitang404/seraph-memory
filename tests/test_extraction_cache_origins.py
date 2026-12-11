"""Native extraction saves interval provenance beside exact producer ordinals."""
import hashlib,json,sqlite3,unittest
from unittest.mock import patch
import test_memory_cache as fixtures
from test_cache_append_pipeline import SegmentFacts
from seraph_platform import PlatformStore
from seraph_platform.extraction import Extraction
from seraph_platform.cache_append_spans import SYSTEM,CacheAppendSpans
from seraph_platform.trust import EvidenceTrust


class ExtractionCacheOriginsTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.key=self.f.create()['cache_id'];self.assertEqual(self.f.compress()['state'],'succeeded')
  self.f.cache.append(self.f.agent,self.f.scope,self.key,fragment='\nDelta fact.',expected_revision=2,reason='Synthetic origin extraction',operation_id='extraction-origin-append')
  self.head=self.f.cache.get(self.f.agent,self.f.scope,self.key)
  self.archive=self.f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_id=? AND source_revision=3',(self.head['source_id'],)).fetchone()[0]
  self.model=SegmentFacts();self.extraction=Extraction(self.f.store,transport=self.model)
  self.job=self.extraction.enqueue(self.f.agent,self.f.scope,source_id=self.archive,source_revision=1,model_revision=1)
 def run_job(self):
  value=self.extraction.run_one(self.f.agent,self.f.scope);self.assertEqual(value['id'],self.job['id']);return value
 def counts(self):return [self.f.store.db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in ('assertions','extraction_claims','evidence_contributions','evidence_producer_bindings')]
 def test_saved_snapshot_matches_native_claims_and_producer_bindings_after_reopen(self):
  done=self.run_job();self.assertEqual(done['state'],'succeeded');origins=done['result']['evidence_origins']
  self.assertEqual([r['origin']['span_origin'] for r in origins['items']],['model_derived','agent_append'])
  self.assertFalse(origins['current_truth_assessed']);self.assertFalse(origins['verification_performed']);self.assertFalse(origins['promotion_performed'])
  claims=self.f.store.db.execute('''SELECT x.ordinal,x.span_start AS start,x.span_end AS end,x.source_id,x.source_revision,b.kind FROM extraction_claims x
    JOIN evidence_producer_bindings b ON b.job_id=x.job_id AND b.ordinal=x.ordinal AND b.scope_id=x.scope_id
    WHERE x.job_id=? ORDER BY x.ordinal''',(self.job['id'],)).fetchall();self.assertEqual(len(claims),2)
  for row,item in zip(claims,origins['items']):
   origin=item['origin'];self.assertEqual(row['ordinal'],item['ordinal']);self.assertEqual(row['kind'],'extraction.auto')
   self.assertEqual((origin['start'],origin['end'],origin['source_id'],origin['source_revision']),(row['start'],row['end'],row['source_id'],row['source_revision']))
   quote=self.head['content'][row['start']:row['end']];self.assertEqual(origin['quote_sha256'],hashlib.sha256(quote.encode()).hexdigest())
  from seraph_platform.extraction_identity_retention import extraction_reference_contract
  with self.f.store.transaction(read_only=True):retention=extraction_reference_contract(self.f.store,self.f.scope)
  self.assertTrue(retention['supported'],retention);self.assertEqual(retention['validated_jobs'],2)
  other=PlatformStore(self.f.store.path,clock=self.f.store.clock)
  try:self.assertEqual(Extraction(other).get(self.f.agent,self.f.scope,self.job['id'])['result'],done['result'])
  finally:other.close()
  before=self.counts();self.assertEqual(self.extraction.run_one(self.f.agent,self.f.scope)['state'],'idle');self.assertEqual(self.counts(),before)
  EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,self.archive,source_revision=1,expected_attestation_revision=0,status='disputed',origin_family='synthetic',origin_ref='archive',reason='Synthetic later dispute',operation_id='origin-later-dispute')
  current=CacheAppendSpans(self.f.store).classify(self.f.agent,self.f.scope,source_id=self.archive,source_revision=1,start=15,end=26)
  self.assertEqual(current['span_origin'],'unresolved');self.assertEqual(self.extraction.get(self.f.agent,self.f.scope,self.job['id'])['result'],done['result'])
 def test_held_unknown_entity_proposals_keep_the_same_complete_ordinal_snapshot(self):
  class UnknownEntities(SegmentFacts):
   def language(self,*a,**kw):
    document=json.loads(super().language(*a,**kw))
    for proposal in document['facts']:proposal['body']['subject_id']='unknown-entity'
    return json.dumps(document)
  self.extraction.transport=UnknownEntities();done=self.run_job();self.assertEqual(done['state'],'succeeded')
  self.assertEqual(done['result']['ingested'],[]);self.assertEqual([r['ordinal'] for r in done['result']['review']],[0,1])
  self.assertEqual([r['ordinal'] for r in done['result']['evidence_origins']['items']],[0,1])
  self.assertFalse(self.f.store.db.execute('SELECT 1 FROM extraction_claims WHERE job_id=?',(self.job['id'],)).fetchone())
 def test_corrupt_boundary_during_model_call_does_not_commit_any_claim(self):
  store=self.f.store;model=self.model;row=store.db.execute('SELECT external_id FROM sources WHERE scope_id=? AND system=?',(self.f.scope,SYSTEM)).fetchone()
  class CorruptAfterModel:
   def language(inner,*a,**kw):
    output=model.language(*a,**kw)
    store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id=row['external_id'],content='{}',expected_revision=1,operation_id='origin-corrupt-after-model')
    return output
  self.extraction.transport=CorruptAfterModel();before=self.counts();done=self.run_job()
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'IMPORT_INTEGRITY');self.assertIsNone(done['result']);self.assertEqual(self.counts(),before)
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['content'],self.head['content'])
 def test_report_commit_failure_rolls_back_claims_then_expired_lease_recovers(self):
  self.f.store.db.execute("CREATE TRIGGER reject_origin_report BEFORE UPDATE OF state ON jobs WHEN NEW.kind='knowledge.extract' AND NEW.state='succeeded' AND json_type(NEW.result_json,'$.evidence_origins') IS NOT NULL BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
  before=self.counts()
  with self.assertRaises(sqlite3.IntegrityError):self.run_job()
  self.assertEqual(self.counts(),before);self.assertIsNone(self.extraction.get(self.f.agent,self.f.scope,self.job['id'])['result'])
  self.f.store.db.execute('DROP TRIGGER reject_origin_report');self.f.store.clock=lambda:1800000700
  done=self.run_job();self.assertEqual(done['state'],'succeeded');self.assertEqual(len(done['result']['evidence_origins']['items']),2)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM extraction_claims WHERE job_id=?',(self.job['id'],)).fetchone()[0],2)
 def test_noncache_extraction_keeps_its_existing_report_without_cache_guesses(self):
  self.assertEqual(self.run_job()['state'],'succeeded')
  source=self.f.store.record_source(self.f.agent,self.f.scope,system='synthetic-other-input',external_id='general-source',content='Other fact.',operation_id='origin-general-source')
  job=self.extraction.enqueue(self.f.agent,self.f.scope,source_id=source['source_id'],source_revision=1,model_revision=1)
  done=self.extraction.run_one(self.f.agent,self.f.scope);self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded')
  self.assertNotIn('evidence_origins',done['result'])
 def test_validly_shaped_but_wrong_origin_hash_cannot_be_saved_as_quote_proof(self):
  classify=CacheAppendSpans.classify
  def wrong(api,*a,**kw):return dict(classify(api,*a,**kw),quote_sha256='0'*64)
  before=self.counts()
  with patch.object(CacheAppendSpans,'classify',wrong):done=self.run_job()
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'IMPORT_INTEGRITY');self.assertIsNone(done['result'])
  self.assertEqual(self.counts(),before)
