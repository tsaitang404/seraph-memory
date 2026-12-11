"""Only exact active original append claims can qualify a mixed source per fact."""
import json,unittest
from unittest.mock import patch
import test_extraction_cache_origins as fixtures
from seraph_platform.promotion import Promotion,DEFAULTS
from seraph_platform.review import KnowledgeReview
from seraph_platform.trust import EvidenceTrust
from seraph_platform.tool_outputs import validate


class CacheSpanPromotionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtractionCacheOriginsTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.done=self.h.run_job();self.assertEqual(self.done['state'],'succeeded')
  self.prefix,self.claim=[item['assertion_id'] for item in self.done['result']['ingested']]
  self.archive=self.h.archive;self.trust=EvidenceTrust(self.f.store);self.api=Promotion(self.f.store);self.review=KnowledgeReview(self.f.store)
  self.body=self.f.store.get_assertion(self.f.admin,self.f.scope,self.claim)['body']
  self.other=self.f.store.record_source(self.f.admin,self.f.scope,system='synthetic-independent',external_id='span-independent',content='Delta fact.',operation_id='span-independent-source')['source_id']
  self.f.store.create_assertion(self.f.admin,self.f.scope,body=self.body,source_id=self.other,source_revision=1,operation_id='span-independent-claim')
  for sid,family in ((self.archive,'cache-observation'),(self.other,'independent-record')):
   self.trust.source_attest(self.f.admin,self.f.scope,sid,source_revision=1,expected_attestation_revision=0,status='verified',origin_family=family,origin_ref='synthetic://'+family,reason='Synthetic reviewed origin',operation_id='span-promotion-attest-'+sid)
  self.api.policy_configure(self.f.admin,self.f.scope,values=dict(DEFAULTS,require_structured=False),expected_revision=0,reason='Synthetic text promotion policy',operation_id='span-promotion-policy')
  self.assess(self.claim)
 def assess(self,key):
  record=self.f.store.get_assertion(self.f.admin,self.f.scope,key);head=self.review.get(self.f.admin,self.f.scope,key)
  self.review.assess(self.f.admin,self.f.scope,key,assertion_revision=record['revision'],expected_review_revision=head['review_revision'],status='verified',confidence=.99,
   evidence=record['evidence'],reason='Synthetic explicit evidence review',operation_id='span-review-'+key+'-'+str(head['review_revision']))
 def check(self,key=None,**kw):
  value=self.api.check(self.f.admin,self.f.scope,key or self.claim,**kw)
  validate('promotion_check',value,arguments=dict(assertion_id=key or self.claim,**({'assertion_revision':kw['assertion_revision']} if 'assertion_revision' in kw else {})))
  return value
 def test_reviewed_raw_suffix_can_promote_while_shared_source_prefix_cannot(self):
  memo={};value=self.check(_source_provenance=memo);self.assertTrue(value['ready'],value);self.assertEqual(value['independent_sources'],2)
  source=next(row for row in value['eligible_sources'] if row['source_id']==self.archive);proof=source['span_proof']
  self.assertEqual(proof['job_id'],self.done['id']);self.assertEqual(proof['ordinal'],1)
  self.assertEqual(memo[(self.f.scope,self.archive,1)],('MODEL_DERIVED_SOURCE',None))
  self.assess(self.prefix);prefix=self.check(self.prefix,_source_provenance=memo)
  self.assertEqual(prefix['independent_sources'],0);self.assertIn('MODEL_DERIVED_SOURCE',[r['reason'] for r in prefix['excluded_sources']])
  accepted=self.f.store.db.execute('SELECT accepted_revision,status,revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,self.claim)).fetchone()
  self.assertEqual((accepted['accepted_revision'],accepted['status']),(1,'accepted'))
  applied=self.api._apply(self.f.admin,self.f.scope,self.claim);self.assertEqual(applied['action'],'unchanged')
  self.assertEqual(self.f.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,self.claim)).fetchone()[0],accepted['revision'])
  self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,self.claim)['revision'],1)
 def test_withdrawn_auto_proof_is_not_replaced_by_a_manual_shared_edge(self):
  self.f.store.create_assertion(self.f.admin,self.f.scope,body=self.body,source_id=self.archive,source_revision=1,operation_id='span-shared-manual')
  proof=next(row for row in self.check()['eligible_sources'] if row['source_id']==self.archive)['span_proof']
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  api=EvidenceWithdrawals(self.f.store);preview=api.preview(self.f.admin,self.f.scope,contribution_id=proof['contribution_id']);self.assertTrue(preview['executable'],preview)
  api.apply(self.f.admin,self.f.scope,contribution_id=proof['contribution_id'],preview_digest=preview['preview_digest'],reason='Synthetic original withdrawal',operation_id='span-withdraw-proof',confirm_withdraw=True)
  self.assess(self.claim);value=self.check();self.assertEqual(value['independent_sources'],1);self.assertFalse(value['ready'])
  self.assertIn(self.archive,{r['source_id'] for r in self.f.store.get_assertion(self.f.admin,self.f.scope,self.claim)['evidence']})
 def test_changed_fact_version_does_not_borrow_old_quote_authority(self):
  self.f.store.revise_assertion(self.f.admin,self.f.scope,self.claim,body=dict(self.body,text='A different claim.'),source_id=self.archive,source_revision=1,expected_revision=1,reason='Synthetic later correction',operation_id='span-changed-fact')
  self.assess(self.claim);current=self.check();self.assertFalse(current['ready']);self.assertFalse(any('span_proof' in r for r in current['eligible_sources']))
  old=self.check(assertion_revision=1);self.assertEqual(old['independent_sources'],2)
 def test_old_report_origin_labels_do_not_override_current_quote_classification(self):
  report=json.loads(self.f.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(self.done['id'],)).fetchone()[0])
  report['evidence_origins']['items'][0]['origin'].update(span_origin='agent_append',span_model_derived=False)
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(report),self.done['id']))
  self.assess(self.prefix);prefix=self.check(self.prefix);self.assertEqual(prefix['independent_sources'],0)
 def test_wrong_native_ingested_binding_is_unproven_even_with_high_review_score(self):
  report=json.loads(self.f.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(self.done['id'],)).fetchone()[0]);report['ingested'][1]['assertion_id']=self.prefix
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(report),self.done['id']))
  value=self.check();self.assertEqual(value['independent_sources'],1);self.assertIn('CACHE_SPAN_PROOF_UNPROVEN',[r['reason'] for r in value['excluded_sources']])
 def test_bounded_proof_scan_never_turns_unknown_coverage_into_eligibility(self):
  for name,limit in (('MAX_ROWS',0),('MAX_BYTES',1)):
   with patch('seraph_platform.cache_span_eligibility.'+name,limit):value=self.check()
   self.assertEqual(value['independent_sources'],1);self.assertIn('CACHE_SPAN_PROOF_LIMIT',[r['reason'] for r in value['excluded_sources']])
 def test_authenticated_read_service_preserves_the_exact_optional_span_proof(self):
  import hashlib
  from seraph_platform.service import ToolService,Credential
  token='synthetic-local-span-proof-token';credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.agent.principal_id,frozenset({self.f.scope}),self.f.store.clock()+600,frozenset({'read'}))
  service=ToolService(self.f.store,[credential]);caller=service.authenticate('Bearer '+token);before=list(self.f.store.db.iterdump())
  value=service.call(caller,'promotion_check',dict(scope_id=self.f.scope,assertion_id=self.claim))
  self.assertTrue(value['ready']);self.assertIn('span_proof',next(r for r in value['eligible_sources'] if r['source_id']==self.archive))
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_structured_append_uses_verified_endpoints_and_default_structural_policy(self):
  from seraph_platform.extraction import Extraction
  entities=[]
  for name in ('service','host'):
   key=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='span-resource',external_key=name,type_key=name,name=name,operation_id='span-structured-'+name)['entity_id'];entities.append(key)
   self.trust.identity_attest(self.f.admin,self.f.scope,key,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='span-resource',external_key=name,reason='Synthetic stable endpoint',operation_id='span-endpoint-'+name)
  self.f.cache.append(self.f.agent,self.f.scope,self.h.key,fragment='\nService uses host.',expected_revision=3,reason='Synthetic structured observation',operation_id='span-structured-append')
  archive=self.f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_id=? AND source_revision=4',(self.h.head['source_id'],)).fetchone()[0]
  body=dict(text='Service uses host.',subject_id=entities[0],predicate='uses',object_entity_id=entities[1])
  class Structured:
   def language(inner,values,*,instructions,content):
    request=json.loads(content);segment=request['segments'][-1]
    return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=body,evidence=dict(segment_id=segment['id'],quote=body['text']))]))
  extraction=Extraction(self.f.store,transport=Structured());job=extraction.enqueue(self.f.agent,self.f.scope,source_id=archive,source_revision=1,model_revision=1,entity_ids=entities)
  done=extraction.run_one(self.f.agent,self.f.scope);self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded')
  key=done['result']['ingested'][0]['assertion_id']
  witness=self.f.store.record_source(self.f.admin,self.f.scope,system='synthetic-inventory',external_id='structured-witness',content=body['text'],operation_id='span-structured-witness')['source_id']
  self.f.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=witness,source_revision=1,operation_id='span-structured-support')
  for sid,family in ((archive,'cache-observation'),(witness,'independent-inventory')):
   self.trust.source_attest(self.f.admin,self.f.scope,sid,source_revision=1,expected_attestation_revision=0,status='verified',origin_family=family,origin_ref='synthetic://'+family,reason='Synthetic reviewed structured evidence',operation_id='span-structured-attest-'+sid)
  self.api.policy_configure(self.f.admin,self.f.scope,values=dict(DEFAULTS),expected_revision=1,reason='Synthetic default structural gate',operation_id='span-default-structure')
  self.assess(key);value=self.check(key);self.assertTrue(value['ready'],value);self.assertTrue(value['policy_values']['require_structured'])
  self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,key)).fetchone()[0],'accepted')
 def test_two_archives_of_one_cache_do_not_become_two_independent_sources(self):
  self.f.cache.append(self.f.agent,self.f.scope,self.h.key,fragment='\nDelta fact.',expected_revision=3,reason='Synthetic repeated observation',operation_id='span-repeat-observation')
  archive=self.f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_id=? AND source_revision=4',(self.h.head['source_id'],)).fetchone()[0]
  job=self.h.extraction.enqueue(self.f.agent,self.f.scope,source_id=archive,source_revision=1,model_revision=1)
  self.assertEqual(self.h.extraction.run_one(self.f.agent,self.f.scope)['id'],job['id'])
  self.trust.source_attest(self.f.admin,self.f.scope,archive,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='different-claimed-family',origin_ref='synthetic://repeat',reason='Synthetic second snapshot',operation_id='span-repeat-attest')
  head=self.review.get(self.f.admin,self.f.scope,self.claim)
  self.review.assess(self.f.admin,self.f.scope,self.claim,assertion_revision=1,expected_review_revision=head['review_revision'],status='verified',confidence=.99,
   evidence=[dict(source_id=sid,source_revision=1) for sid in (self.archive,archive)],reason='Synthetic same-cache review',operation_id='span-repeat-review')
  value=self.check();self.assertEqual(value['independent_sources'],1);self.assertFalse(value['ready'])
  self.assertEqual(len(value['eligible_sources']),2)
 def test_later_source_dispute_blocks_reusing_an_old_successful_span_proof(self):
  old=self.check();self.assertTrue(old['ready'])
  self.trust.source_attest(self.f.admin,self.f.scope,self.archive,source_revision=1,expected_attestation_revision=1,status='disputed',origin_family='cache-observation',origin_ref='synthetic://cache-observation',reason='Synthetic later source dispute',operation_id='span-source-dispute')
  value=self.check();self.assertFalse(value['ready']);self.assertEqual(value['independent_sources'],1)
  self.assertIn('SOURCE_UNVERIFIED',[r['reason'] for r in value['excluded_sources']])
 def test_optional_proof_contract_is_bound_to_its_source_and_nonempty_interval(self):
  import copy
  from seraph_platform import PlatformError
  value=self.check()
  for changes in (dict(source_id='other-source'),dict(source_revision=2),dict(start=26,end=26)):
   bad=copy.deepcopy(value);row=next(r for r in bad['eligible_sources'] if r['source_id']==self.archive);row['span_proof'].update(changes)
   with self.assertRaises(PlatformError):validate('promotion_check',bad,arguments=dict(assertion_id=self.claim))
