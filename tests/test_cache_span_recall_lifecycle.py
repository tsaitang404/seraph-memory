"""Real L1 extraction provenance must govern live L3 recall after changes."""
import unittest
import test_cache_span_promotion as automatic
import test_reviewed_span_promotion as reviewed
from seraph_platform import PlatformStore
from seraph_platform.retrieval import Retrieval
from seraph_platform.trust import EvidenceTrust
from seraph_platform.evidence_withdrawals import EvidenceWithdrawals

class CacheSpanRecallLifecycleTests(unittest.TestCase):
 def fixture(self,manual=False):
  h=reviewed.ReviewedSpanPromotionTests() if manual else automatic.CacheSpanPromotionTests()
  self.addCleanup(h.doCleanups);h.setUp()
  if manual:h.link();h.h.assess(h.target)
  return h,h.f,h.target if manual else h.claim
 def readers(self,f):
  reader=f.store.open_reader();self.addCleanup(reader.close)
  return [Retrieval(f.store),Retrieval(reader,grouped_structural=True,l3_source_refresh=True),Retrieval(reader,l3_projection=True)]
 def ids(self,api,f,query):
  return {r['assertion_id'] for r in api.search(f.agent,f.scope,query=query,layer='L3')['items']}
 def test_source_dispute_invalidates_warmed_native_and_optimized_recall_without_rewriting_history(self):
  for manual in (False,True):
   with self.subTest(review_link=manual):
    h,f,key=self.fixture(manual);query='Fictional' if manual else 'Delta';apis=self.readers(f)
    for api in apis:self.assertIn(key,self.ids(api,f,query))
    accepted=tuple(f.store.db.execute('SELECT accepted_revision,status,revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(f.scope,key)).fetchone())
    EvidenceTrust(f.store).source_attest(f.admin,f.scope,h.archive,source_revision=1,expected_attestation_revision=1,status='disputed',origin_family='synthetic-disputed',origin_ref='synthetic://disputed',reason='Synthetic live source dispute',operation_id='recall-source-dispute')
    before=list(f.store.db.iterdump())
    for api in apis:self.assertNotIn(key,self.ids(api,f,query))
    self.assertEqual(list(f.store.db.iterdump()),before)
    self.assertEqual(tuple(f.store.db.execute('SELECT accepted_revision,status,revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(f.scope,key)).fetchone()),accepted)
 def test_withdrawn_exact_contribution_pauses_warm_recall_and_survives_database_reopen(self):
  for manual in (False,True):
   with self.subTest(review_link=manual):
    h,f,key=self.fixture(manual);query='Fictional' if manual else 'Delta';apis=self.readers(f)
    for api in apis:self.assertIn(key,self.ids(api,f,query))
    report=h.check() if manual else h.check(key)
    proof=next(r['span_proof'] for r in report['eligible_sources'] if r['source_id']==h.archive)
    withdrawals=EvidenceWithdrawals(f.store);plan=withdrawals.preview(f.admin,f.scope,contribution_id=proof['contribution_id']);self.assertTrue(plan['executable'])
    withdrawals.apply(f.admin,f.scope,contribution_id=proof['contribution_id'],preview_digest=plan['preview_digest'],reason='Synthetic exact contribution withdrawal',operation_id='recall-withdraw',confirm_withdraw=True)
    before=list(f.store.db.iterdump())
    for api in apis:self.assertNotIn(key,self.ids(api,f,query))
    reopened=PlatformStore(f.store.path,clock=f.store.clock);self.addCleanup(reopened.close)
    self.assertNotIn(key,self.ids(Retrieval(reopened),f,query))
    self.assertEqual(list(f.store.db.iterdump()),before)
 def test_history_report_remains_unchanged_when_live_recall_is_suspended(self):
  h,f,key=self.fixture(True);report=h.extraction.get(f.admin,f.scope,h.job['id'])['result']
  self.assertIn(key,self.ids(Retrieval(f.store),f,'Fictional'))
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,h.archive,source_revision=1,expected_attestation_revision=1,status='retracted',origin_family='synthetic-retracted',origin_ref='synthetic://retracted',reason='Synthetic source stop',operation_id='recall-source-stop')
  self.assertNotIn(key,self.ids(Retrieval(f.store),f,'Fictional'))
  self.assertEqual(h.extraction.get(f.admin,f.scope,h.job['id'])['result'],report)
 def test_read_only_agent_tool_rechecks_current_proof_without_reissuing_credentials(self):
  import hashlib
  from seraph_platform.service import Credential,ToolService
  h,f,key=self.fixture(True);token='synthetic-span-recall-lifecycle-token'
  credential=Credential(hashlib.sha256(token.encode()).hexdigest(),f.agent.principal_id,frozenset({f.scope}),f.store.clock()+600,frozenset({'read'}))
  service=ToolService(f.store,[credential]);caller=service.authenticate('Bearer '+token)
  args=dict(scope_id=f.scope,query='Fictional',layer='L3')
  self.assertIn(key,{r['assertion_id'] for r in service.call(caller,'memory_search',args)['items']})
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,h.archive,source_revision=1,expected_attestation_revision=1,status='disputed',origin_family='synthetic-tool-dispute',origin_ref='synthetic://tool-dispute',reason='Synthetic source recheck',operation_id='recall-tool-source-dispute')
  before=list(f.store.db.iterdump())
  self.assertNotIn(key,{r['assertion_id'] for r in service.call(caller,'memory_search',args)['items']})
  self.assertFalse(service.call(caller,'promotion_check',dict(scope_id=f.scope,assertion_id=key))['ready'])
  self.assertEqual(list(f.store.db.iterdump()),before)
