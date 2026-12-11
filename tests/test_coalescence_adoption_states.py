"""One adoption identity has durable pause/refresh history without replacing it."""
import sqlite3,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
from seraph_platform.coalescence_adoptions import CoalescenceAdoptions
from seraph_platform.coalescence_routing import CoalescenceRouting
from seraph_platform.review import KnowledgeReview
import test_coalescence_adoptions as fixtures

class AdoptionLifecycleTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescenceAdoptionTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.adoption=self.h.adopt();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.api=CoalescenceAdoptionStates(self.store);self.agent=self.h.h.h.h.h.h.f.f.agent;self.alias=next(m['assertion_id'] for m in self.adoption['members'] if m['assertion_id']!=self.adoption['canonical_id'])
 def snapshot(self):return list(self.store.db.iterdump())
 def change(self,**changes):
  args=dict(adoption_id=self.adoption['id'],expected_revision=0,state='paused',reason='Synthetic explicit adoption pause',operation_id='native-adoption-pause',confirm_state=True);args.update(changes);return self.api.set(self.admin,self.scope,**args)
 def route(self):return CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=self.alias)
 def test_pause_and_resume_same_id_preserve_anchor_members_and_historical_l3(self):
  tables=('coalescence_adoptions','coalescence_adoption_members','acceptances','acceptance_history','assertion_keys');before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in tables};self.assertTrue(self.route()['routing_verified']);paused=self.change();self.assertEqual(paused['revision'],1);self.assertFalse(self.route()['routing_verified']);self.assertIn('COALESCENCE_ADOPTION_PAUSED',self.route()['reason_codes'])
  status=CoalescenceAdoptions(self.store).inspect(self.admin,self.scope,adoption_id=self.adoption['id']);self.assertFalse(status['routing_consumers_enabled']);self.assertIsNone(status['inputs_current'])
  current=self.h.h.preview();active=self.change(expected_revision=1,state='active',semantic_digest=current['semantic_digest'],operation_id='native-adoption-resume');self.assertEqual(active['revision'],2);self.assertTrue(self.route()['routing_verified'])
  for table,rows in before.items():self.assertEqual(rows,[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)])
  self.assertEqual(self.api.get(self.admin,self.scope,adoption_id=self.adoption['id'])['history_count'],2)
 def test_restart_preserves_pause_and_does_not_implicitly_reactivate(self):
  self.change();before=self.snapshot()
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:
   state=CoalescenceAdoptionStates(other).get(self.admin,self.scope,adoption_id=self.adoption['id']);self.assertEqual(state['state'],'paused');self.assertFalse(CoalescenceRouting(other).resolve(self.agent,self.scope,assertion_id=self.alias)['routing_verified'])
  self.assertEqual(before,self.snapshot())
 def test_same_id_refresh_after_confidence_review_change_revalidates_everything(self):
  target=self.adoption['canonical_id'];record=self.store.get_assertion(self.admin,self.scope,target)
  KnowledgeReview(self.store).assess(self.admin,self.scope,target,assertion_revision=record['revision'],expected_review_revision=0,status='verified',confidence=.8,evidence=record['evidence'],reason='Synthetic fresh L2 assessment',operation_id='adoption-new-l2-assessment')
  self.assertFalse(self.route()['routing_verified']);fresh=self.h.h.preview();self.assertNotEqual(fresh['semantic_digest'],self.h.semantic['semantic_digest']);value=self.change(state='active',semantic_digest=fresh['semantic_digest'],operation_id='native-adoption-refresh');self.assertEqual(value['adoption_id'],self.adoption['id']);self.assertTrue(self.route()['routing_verified']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM coalescence_adoptions').fetchone()[0],1)
 def test_pause_does_not_require_work_or_a_current_valid_review_but_resume_does(self):
  self.h.h.h.attest(status='retracted')
  with request_authority([self.scope],['admin','read','write','accept']):self.change()
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.change(expected_revision=1,state='active',semantic_digest=self.h.semantic['semantic_digest'],operation_id='bad-adoption-resume')
  self.assertEqual(before,self.snapshot());self.assertEqual(self.api.get(self.admin,self.scope,adoption_id=self.adoption['id'])['state'],'paused')
 def test_exact_retry_is_idempotent_and_stale_baselines_fail_without_writes(self):
  value=self.change();before=self.snapshot();self.assertEqual(value,self.change());self.assertEqual(before,self.snapshot())
  with self.assertRaises(PlatformError) as caught:self.change(operation_id='other-pause')
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())
 def test_late_failure_rolls_back_revision_head_receipt_and_tracking(self):
  before=self.snapshot()
  with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic lifecycle final event failure')),self.assertRaises(RuntimeError):self.change()
  self.assertEqual(before,self.snapshot());self.assertEqual(self.change()['revision'],1)
 def test_immutable_history_and_monotonic_head_reject_replacement_or_erasure(self):
  self.change()
  for sql in ('UPDATE coalescence_adoption_states SET reason=reason','DELETE FROM coalescence_adoption_states','INSERT OR REPLACE INTO coalescence_adoption_states SELECT * FROM coalescence_adoption_states','DELETE FROM coalescence_adoption_state_heads','INSERT OR REPLACE INTO coalescence_adoption_state_heads SELECT * FROM coalescence_adoption_state_heads','UPDATE coalescence_adoption_state_heads SET revision=revision+2'):
   before=self.snapshot()
   with self.store.transaction(),self.assertRaises(sqlite3.IntegrityError):self.store.db.execute(sql)
   self.assertEqual(before,self.snapshot())
 def test_confirmation_current_authority_and_history_budget_are_required(self):
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.change(confirm_state=False)
  with request_authority([self.scope],['admin','read','write']),self.assertRaises(PlatformError):self.change()
  self.assertEqual(before,self.snapshot());self.change();before=self.snapshot()
  with patch('seraph_platform.coalescence_adoption_states.MAX_HISTORY',0),self.assertRaises(PlatformError):self.api.get(self.admin,self.scope,adoption_id=self.adoption['id'])
  self.assertEqual(before,self.snapshot())
