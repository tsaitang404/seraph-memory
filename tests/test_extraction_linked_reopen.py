"""Explicitly reopen only after exact producer withdrawal; never revive evidence."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
from seraph_platform.evidence_propagation import EvidencePropagation
from seraph_platform.evidence_producers import EvidenceProducers
import test_extraction_inherited_correction as fixtures

class LinkedReopenTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.InheritedLinkCorrectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def withdraw(self,inherited=False):
  if inherited:self.h.inherit()
  f=self.f;api=EvidencePropagation(f.store) if inherited else EvidenceWithdrawals(f.store);cid=self.h.binding['contribution_id']
  plan=api.preview(f.admin,f.scope,contribution_id=cid)
  return api.apply(f.admin,f.scope,contribution_id=cid,preview_digest=plan['preview_digest'],reason='Synthetic erroneous linked contribution',operation_id='withdraw-before-reopen',confirm_withdraw=True)
 def plan(self):return self.f.extraction.review_reopen_preview(self.f.admin,self.f.scope,job_id=self.h.job['id'],ordinal=0)
 def reopen(self,plan=None,actor=None,**kwargs):
  f=self.f;args=dict(job_id=self.h.job['id'],ordinal=0,preview_digest=(plan or self.plan())['preview_digest'],reason='Synthetic explicit re-review',operation_id='reopen-linked',confirm_reopen=True);args.update(kwargs)
  return f.extraction.review_reopen(actor or f.admin,f.scope,**args)
 def test_unwithdrawn_link_stays_blocked(self):
  plan=self.plan();self.assertEqual(plan['blockers'],['LINKED_EVIDENCE_REQUIRES_SEPARATE_REVIEW'])
  self.assertEqual(plan['linked_withdrawal']['reason_code'],'CONTRIBUTION_NOT_WITHDRAWN')
 def test_single_version_withdrawal_allows_explicit_reopen_without_reactivating_support(self):
  self.withdraw();f=self.f;key=self.h.target['assertion_id'];before=f.store.get_assertion(f.admin,f.scope,key)['evidence']
  plan=self.plan();self.assertEqual(plan['blockers'],[]);self.assertEqual(plan['linked_withdrawal']['withdrawal_kind'],'single_version')
  self.reopen(plan);self.assertEqual(f.store.get_assertion(f.admin,f.scope,key)['evidence'],before)
  self.assertEqual(f.extraction._decision(f.scope,self.h.job['id'],0)['action'],'reopen')
 def test_inherited_withdrawal_reopen_and_new_link_keep_old_generations_void(self):
  self.withdraw(True);f=self.f;job=self.h.job['id'];original=f.extraction.get(f.admin,f.scope,job)
  plan=self.plan();self.assertEqual(plan['linked_withdrawal']['status'],'verified');self.assertFalse(plan['linked_withdrawal']['permission_granted'])
  receipt=self.reopen(plan);self.assertEqual(receipt['decision_revision'],2)
  self.assertEqual(f.extraction.list(f.admin,f.scope,pending_review=True)['items'][0]['pending_review_count'],1)
  decision=f.extraction.review_preview(f.admin,f.scope,job_id=job,ordinal=0,action='link_existing',assertion_id=self.h.target['assertion_id'])
  self.assertEqual(decision['blockers'],[])
  f.extraction.review_resolve(f.admin,f.scope,job_id=job,ordinal=0,action='link_existing',assertion_id=self.h.target['assertion_id'],preview_digest=decision['preview_digest'],reason='Synthetic fresh reviewed link',operation_id='new-linked-decision')
  new=EvidenceProducers(f.store).link(f.scope,job,0,3);self.assertNotEqual(new['contribution_id'],self.h.binding['contribution_id'])
  self.assertIsNotNone(f.store.db.execute('SELECT 1 FROM evidence_contribution_withdrawals WHERE contribution_id=?',(self.h.binding['contribution_id'],)).fetchone())
  state=f.extraction.review_resolutions(f.admin,f.scope,job_id=job)
  self.assertEqual([r['action'] for r in state['history']],['link_existing','reopen','link_existing'])
  self.assertEqual(self.reopen(plan),receipt);self.assertEqual(f.extraction._decision(f.scope,job,0)['revision'],3)
  self.assertEqual(f.extraction.get(f.admin,f.scope,job),original)
  fresh=self.plan();self.assertIn('LINKED_EVIDENCE_REQUIRES_SEPARATE_REVIEW',fresh['blockers'])
  self.assertEqual(fresh['linked_withdrawal']['contribution_id'],new['contribution_id'])
  self.assertEqual(fresh['linked_withdrawal']['reason_code'],'CONTRIBUTION_NOT_WITHDRAWN')
 def test_unproven_storage_withdrawal_cannot_authorize_reopening(self):
  f=self.f;cid=self.h.binding['contribution_id'];p=f.store._principal(f.admin)
  def effect():
   f.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',(cid,p['workspace_id'],f.scope,f.admin.principal_id,'synthetic-fake-withdrawal','a'*64,'Synthetic row',f.store.clock()))
   return {'withdrawn':True}
  with f.store.transaction():f.store._command(f.admin,f.scope,'accept','synthetic-fake-withdrawal','synthetic.storage_input',{},effect)
  plan=self.plan();self.assertIn('LINKED_EVIDENCE_REQUIRES_SEPARATE_REVIEW',plan['blockers'])
  self.assertEqual(plan['linked_withdrawal']['reason_code'],'WITHDRAWAL_RECEIPT_UNPROVEN')
  import sqlite3
  with self.assertRaises(sqlite3.IntegrityError),f.store.transaction():f.extraction._append_review(f.admin,f.scope,plan,'reopen',{},'Synthetic raw attempt','fake-proof-reopen')
 def test_confirmation_permission_and_late_event_failure_are_atomic(self):
  self.withdraw(True);plan=self.plan();f=self.f
  for args in (dict(confirm_reopen=False),dict(actor=f.agent)):
   with self.assertRaises(PlatformError):self.reopen(plan,**args)
  before=[tuple(r) for r in f.store.db.execute('SELECT * FROM extraction_review_events')]
  with patch.object(f.store,'_event',side_effect=RuntimeError('Synthetic event failure')),self.assertRaises(RuntimeError):self.reopen(plan)
  self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM extraction_review_events')],before)
  self.assertEqual(f.extraction._decision(f.scope,self.h.job['id'],0)['action'],'link_existing')
  self.assertIsNone(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='reopen-linked'").fetchone())
