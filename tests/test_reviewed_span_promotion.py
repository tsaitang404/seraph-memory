"""Current reviewed links need frozen quotes and native receipts, not old labels."""
import json,unittest
from unittest.mock import patch
import test_cache_span_promotion as fixtures
from seraph_platform.extraction import Extraction
from seraph_platform.reviewed_evidence_spans import ReviewedEvidenceSpans
from seraph_platform.evidence_producers import EvidenceProducers


class ReviewedSpanPromotionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CacheSpanPromotionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.quote='Fictional service uses storage on the primary hosts.'
  self.f.store.create_assertion(self.f.admin,self.f.scope,body={'text':self.quote.replace('hosts.','host.')},source_id=self.h.other,source_revision=1,operation_id='reviewed-span-near-seed')
  self.f.cache.append(self.f.agent,self.f.scope,self.h.h.key,fragment='\n'+self.quote,expected_revision=3,reason='Synthetic reviewed observation',operation_id='reviewed-span-observation')
  source=self.h.h.head['source_id'];self.archive=self.f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_id=? AND source_revision=4',(source,)).fetchone()[0]
  quote=self.quote
  class LastQuote:
   def language(self,values,*,instructions,content):
    segment=json.loads(content)['segments'][-1]
    return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=dict(text=quote),evidence=dict(segment_id=segment['id'],quote=quote))]))
  self.extraction=Extraction(self.f.store,transport=LastQuote());self.job=self.extraction.enqueue(self.f.agent,self.f.scope,source_id=self.archive,source_revision=1,model_revision=1)
  done=self.extraction.run_one(self.f.agent,self.f.scope);self.assertEqual(done['id'],self.job['id']);self.assertEqual(done['state'],'succeeded')
  self.assertEqual(done['result']['review'][0]['reason'],'NEAR_DUPLICATE')
  witness=self.f.store.record_source(self.f.admin,self.f.scope,system='synthetic-reviewed-witness',external_id='witness',content=quote,operation_id='reviewed-span-witness')['source_id']
  self.target=self.f.store.create_assertion(self.f.admin,self.f.scope,body=dict(text=quote),source_id=witness,source_revision=1,operation_id='reviewed-span-existing-target')['assertion_id']
  for sid,family in ((self.archive,'reviewed-cache'),(witness,'reviewed-independent')):
   self.h.trust.source_attest(self.f.admin,self.f.scope,sid,source_revision=1,expected_attestation_revision=0,status='verified',origin_family=family,origin_ref='synthetic://'+family,reason='Synthetic reviewed source',operation_id='reviewed-span-attest-'+sid)
  self.h.assess(self.target)
  plan=self.extraction.review_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target);self.assertEqual(plan['blockers'],[])
  self.args=dict(job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target,preview_digest=plan['preview_digest'],reason='Synthetic exact reviewed link',operation_id='reviewed-span-link')
 def link(self):return self.extraction.review_resolve(self.f.admin,self.f.scope,**self.args)
 def check(self):return self.h.check(self.target)
 def proof(self):return next(row['span_proof'] for row in self.check()['eligible_sources'] if row['source_id']==self.archive)
 def test_link_does_not_verify_fact_and_later_full_assessment_can_promote(self):
  self.assertEqual(self.check()['independent_sources'],1);linked=self.link();self.assertFalse(linked['assessment_applied']);self.assertFalse(linked['promoted'])
  self.assertEqual(self.check()['independent_sources'],1);self.assertFalse(self.check()['ready'])
  self.h.assess(self.target);value=self.check();self.assertTrue(value['ready'],value)
  proof=self.proof();self.assertEqual(proof['producer_kind'],'extraction.review_link');self.assertEqual(proof['decision_revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,self.target)).fetchone()[0],'accepted')
 def test_missing_legacy_frozen_quote_does_not_gain_eligibility_from_high_score(self):
  with patch.object(ReviewedEvidenceSpans,'_record',return_value=None):self.link()
  self.h.assess(self.target);value=self.check();self.assertEqual(value['independent_sources'],1);self.assertFalse(value['ready'])
  self.assertIn('CACHE_SPAN_PROOF_UNPROVEN',[row['reason'] for row in value['excluded_sources']])
 def test_withdrawn_and_reopened_link_cannot_reuse_its_historical_snapshot(self):
  self.link();self.h.assess(self.target);proof=self.proof()
  self.f.store.create_assertion(self.f.admin,self.f.scope,body=self.f.store.get_assertion(self.f.admin,self.f.scope,self.target)['body'],source_id=self.archive,source_revision=1,operation_id='reviewed-span-shared-manual')
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  api=EvidenceWithdrawals(self.f.store);plan=api.preview(self.f.admin,self.f.scope,contribution_id=proof['contribution_id']);self.assertTrue(plan['executable'],plan)
  api.apply(self.f.admin,self.f.scope,contribution_id=proof['contribution_id'],preview_digest=plan['preview_digest'],reason='Synthetic reviewed withdrawal',operation_id='reviewed-span-withdraw',confirm_withdraw=True)
  reopen=self.extraction.review_reopen_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0);self.assertEqual(reopen['blockers'],[])
  self.extraction.review_reopen(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,preview_digest=reopen['preview_digest'],reason='Synthetic reviewed reopen',operation_id='reviewed-span-reopen',confirm_reopen=True)
  self.h.assess(self.target);value=self.check();self.assertEqual(value['independent_sources'],1);self.assertFalse(value['ready'])
  self.assertIsNotNone(ReviewedEvidenceSpans(self.f.store).get(self.f.admin,self.f.scope,contribution_id=proof['contribution_id']))
 def test_current_decision_is_checked_again_instead_of_accepting_the_old_receipt(self):
  self.link();self.h.assess(self.target);original=Extraction._decision
  def changed(instance,scope,job,ordinal):
   value=original(instance,scope,job,ordinal)
   return dict(value,revision=2,action='reopen') if job==self.job['id'] and value is not None else value
  with patch.object(Extraction,'_decision',changed):value=self.check()
  self.assertEqual(value['independent_sources'],1);self.assertIn('CACHE_SPAN_PROOF_UNPROVEN',[row['reason'] for row in value['excluded_sources']])
 def test_native_outer_receipt_digest_is_required_without_disabling_immutability(self):
  self.link();self.h.assess(self.target);connection=self.f.store.db;operation=self.args['operation_id'];before=list(connection.iterdump())
  class One:
   def __init__(self,row):self.row=row
   def fetchone(self):return self.row
  class Reader:
   def __getattr__(self,name):return getattr(connection,name)
   def execute(self,sql,args=()):
    cursor=connection.execute(sql,args)
    if 'FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?' in sql and args[-1]==operation:
     return One(dict(cursor.fetchone(),input_digest='0'*64))
    return cursor
  with patch.object(self.f.store,'db',Reader()):value=self.check()
  self.assertEqual(value['independent_sources'],1);self.assertFalse(value['ready']);self.assertEqual(list(connection.iterdump()),before)
 def test_changed_target_revision_cannot_adopt_the_link_for_the_previous_version(self):
  self.link();self.h.assess(self.target)
  record=self.f.store.get_assertion(self.f.admin,self.f.scope,self.target)
  self.f.store.revise_assertion(self.f.admin,self.f.scope,self.target,body=dict(record['body'],text='Changed reviewed claim.'),source_id=self.archive,source_revision=1,expected_revision=1,reason='Synthetic target correction',operation_id='reviewed-span-change-target')
  self.h.assess(self.target);value=self.check();self.assertFalse(value['ready']);self.assertFalse(any('span_proof' in row for row in value['eligible_sources']))
  self.assertTrue(self.h.check(self.target,assertion_revision=1)['ready'])
 def test_relink_uses_a_new_decision_and_preserves_manual_l3_hold(self):
  self.link();self.h.assess(self.target);old=self.proof()
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  api=EvidenceWithdrawals(self.f.store);plan=api.preview(self.f.admin,self.f.scope,contribution_id=old['contribution_id'])
  api.apply(self.f.admin,self.f.scope,contribution_id=old['contribution_id'],preview_digest=plan['preview_digest'],reason='Synthetic relink withdrawal',operation_id='reviewed-relink-withdraw',confirm_withdraw=True)
  reopen=self.extraction.review_reopen_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0)
  self.extraction.review_reopen(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,preview_digest=reopen['preview_digest'],reason='Synthetic relink reopen',operation_id='reviewed-relink-reopen',confirm_reopen=True)
  fresh=self.extraction.review_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target);self.assertEqual(fresh['blockers'],[])
  self.extraction.review_resolve(self.f.admin,self.f.scope,**dict(self.args,preview_digest=fresh['preview_digest'],operation_id='reviewed-span-relink'))
  self.h.assess(self.target);new=self.proof();self.assertEqual(new['decision_revision'],3);self.assertNotEqual(new['contribution_id'],old['contribution_id'])
  self.assertEqual(self.h.api.apply(self.f.admin,self.f.scope,self.target)['action'],'manual_hold')
  self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,self.target)).fetchone()[0],'disputed')
 def test_old_proof_shape_remains_readable_and_new_producer_pair_is_consistent(self):
  import copy
  from seraph_platform import PlatformError
  from seraph_platform.tool_outputs import validate
  self.link();self.h.assess(self.target);value=self.check()
  legacy=copy.deepcopy(value);proof=next(row['span_proof'] for row in legacy['eligible_sources'] if row['source_id']==self.archive)
  proof.pop('producer_kind');proof.pop('decision_revision');validate('promotion_check',legacy,arguments=dict(assertion_id=self.target))
  for changes in (dict(decision_revision=0),dict(producer_kind='extraction.auto')):
   bad=copy.deepcopy(value);proof=next(row['span_proof'] for row in bad['eligible_sources'] if row['source_id']==self.archive);proof.update(changes)
   with self.assertRaises(PlatformError):validate('promotion_check',bad,arguments=dict(assertion_id=self.target))
 def test_explicit_link_can_support_a_natively_matching_normalized_target(self):
  record=self.f.store.get_assertion(self.f.admin,self.f.scope,self.target)
  body=dict(record['body'],text=self.quote.replace('service uses','service  uses'))
  self.f.store.revise_assertion(self.f.admin,self.f.scope,self.target,body=body,source_id=record['source_id'],source_revision=record['source_revision'],expected_revision=1,reason='Synthetic equivalent display normalization',operation_id='reviewed-normalized-target')
  plan=self.extraction.review_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target);self.assertEqual(plan['blockers'],[])
  self.extraction.review_resolve(self.f.admin,self.f.scope,**dict(self.args,preview_digest=plan['preview_digest']))
  self.h.assess(self.target);value=self.check();self.assertTrue(value['ready'],value);self.assertEqual(value['assertion_revision'],2)
  self.assertEqual(self.proof()['producer_kind'],'extraction.review_link')
  self.assertEqual(self.f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,self.target)).fetchone()[0],2)
