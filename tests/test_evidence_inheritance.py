"""Private inheritance contracts; runtime evidence reads remain unchanged."""
import copy,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_inheritance import EvidenceInheritance
import test_retrieval as fixtures

class EvidenceInheritanceTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups)
  self.api=EvidenceInheritance(f.store);self.entities=[]
  for n in range(3):self.entities.append(f.store.create_entity(f.admin,f.scope,namespace='inheritance',external_key=str(n),type_key='host',name='Synthetic',operation_id='entity-'+str(n))['entity_id'])
  self.claim,self.source=f.add('Synthetic evidence',subject_id=self.entities[0],predicate='state',object_value={'type':'string','value':'ready'})
  self.body=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])['body']
  f.store.create_assertion(f.admin,f.scope,body=self.body,source_id=self.source['source_id'],source_revision=1,operation_id='second-root')
  self.roots=sorted(r[0] for r in f.store.db.execute('SELECT id FROM evidence_contributions'))
 def plan(self,rev=1):return self.api.plan(self.f.admin,self.f.scope,assertion_id=self.claim['assertion_id'],from_revision=rev)
 def revise(self,rev=1,operation='child',body=None):
  f=self.f;body=body or {**self.body,'subject_id':self.entities[rev]}
  f.store.revise_assertion(f.admin,f.scope,self.claim['assertion_id'],body=body,source_id=self.source['source_id'],source_revision=1,expected_revision=rev,reason='Synthetic endpoint adjustment',operation_id=operation)
  return f.store.db.execute('SELECT id FROM evidence_contributions WHERE operation_id=?',(operation,)).fetchone()[0]
 def capture(self,op='inherit'):return self.api.capture(self.f.admin,self.f.scope,operation_id=op,reason='Synthetic endpoint lineage')
 def inspect(self,child):return self.api.inspect(self.f.admin,self.f.scope,contribution_id=child)
 def test_recursive_raw_row_reuse_preserves_budgets_and_cleans_up_on_failure(self):
  from seraph_platform.evidence_inheritance import _Reader
  plan=self.plan()
  with self.f.store.transaction(),self.capture() as frame:
   child=self.revise();frame.register(plan,contribution_id=child)
  class Uncached(_Reader):
   def row(reader,key):
    cache=getattr(reader,'_validation_rows',None);reader._validation_rows=None
    try:return super().row(key)
    finally:reader._validation_rows=cache
   def body(reader,assertion,version):
    cache=getattr(reader,'_validation_bodies',None);reader._validation_bodies=None
    try:return super().body(assertion,version)
    finally:reader._validation_bodies=cache
  counts=[];states=[];budgets=[]
  before=self.f.store.db.total_changes
  for cls in (_Reader,Uncached):
   reader=cls(self.f.store,self.f.scope);queries=[]
   self.f.store.db.set_trace_callback(queries.append)
   try:states.append(reader.state(child))
   finally:self.f.store.db.set_trace_callback(None)
   counts.append(len(queries));budgets.append((reader.used,reader.bytes))
   self.assertIsNone(reader._validation_rows);self.assertIsNone(reader._validation_bodies)
  # This simple identity-only fixture need not repeat a raw row; reduction is
  # measured separately with genuine multigeneration coalescence descendants.
  self.assertEqual(states[0],states[1]);self.assertEqual(budgets[0],budgets[1]);self.assertLessEqual(counts[0],counts[1])
  self.assertEqual(before,self.f.store.db.total_changes)
  reader=_Reader(self.f.store,self.f.scope)
  with patch('seraph_platform.evidence_inheritance.MAX_ROWS',1),self.assertRaises(PlatformError):reader.state(child)
  self.assertIsNone(reader._validation_rows);self.assertIsNone(reader._validation_bodies)
 def test_roundtrip_and_flattened_second_generation(self):
  f=self.f
  for rev in (1,2):
   plan=self.plan(rev)
   with f.store.transaction(),self.capture('inherit-'+str(rev)) as frame:
    child=self.revise(rev,'child-'+str(rev));result=frame.register(plan,contribution_id=child)
    self.assertEqual(result['root_count'],2)
   state=self.inspect(child);self.assertEqual(state['roots'],self.roots);self.assertTrue(state['derived']);self.assertTrue(state['attribution_known']);self.assertTrue(state['runtime_reads_activated'])
   self.assertFalse(frame.result['knowledge_accepted']);self.assertFalse(frame.result['independent_support_created'])
  with closing(PlatformStore(f.store.path)) as reopened:
   self.assertEqual(EvidenceInheritance(reopened).inspect(f.admin,f.scope,contribution_id=child),state)
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'],1)['body'],self.body)
 def test_unregistered_child_rolls_back_capture_but_outer_work_can_commit(self):
  f=self.f
  with f.store.transaction():
   with self.assertRaises(PlatformError) as error:
    with self.capture():self.revise()
   self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_INCOMPLETE')
   f.store.create_entity(f.admin,f.scope,namespace='inheritance',external_key='outer',type_key='host',name='Outer survives',operation_id='outer')
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])['revision'],1)
  self.assertIsNotNone(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='outer'").fetchone())
  self.assertIsNone(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='child'").fetchone())
 def test_fact_change_rejected_atomically(self):
  plan=self.plan()
  with self.assertRaises(PlatformError) as error,self.f.store.transaction(),self.capture() as frame:
   child=self.revise(body={**self.body,'subject_id':self.entities[1],'text':'Different factual wording'})
   frame.register(plan,contribution_id=child)
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM evidence_identity_derivations').fetchone()[0],0)
 def test_identical_canonical_projection_retains_roots_without_independent_support(self):
  plan=self.plan()
  with self.f.store.transaction(),self.capture() as frame:
   child=self.revise(body=self.body);frame.register(plan,contribution_id=child)
  self.assertEqual(self.inspect(child)['roots'],self.roots);self.assertTrue(self.inspect(child)['derived'])
  self.assertFalse(frame.result['independent_support_created'])
 def test_preexisting_contribution_cannot_be_adopted(self):
  plan=self.plan();child=self.revise()
  with self.assertRaises(PlatformError) as error,self.f.store.transaction(),self.capture() as frame:frame.register(plan,contribution_id=child)
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_CONTEXT');self.assertFalse(self.inspect(child)['derived'])
 def test_tampered_and_stale_plans_rejected(self):
  plan=self.plan();tampered=copy.deepcopy(plan);tampered['edges'][0]['roots']=[]
  for changed in (tampered,plan):
   if changed is plan:self.f.store.create_assertion(self.f.admin,self.f.scope,body=self.body,source_id=self.source['source_id'],source_revision=1,operation_id='later-root')
   with self.assertRaises(PlatformError) as error,self.f.store.transaction(),self.capture() as frame:
    child=self.revise();frame.register(changed,contribution_id=child)
   self.assertEqual(error.exception.code,'REVISION_CONFLICT')
 def test_expired_frame_is_inert_and_reader_requires_admin(self):
  plan=self.plan()
  with self.f.store.transaction(),self.capture() as frame:frame.register(plan,contribution_id=self.revise())
  with self.assertRaises(PlatformError) as error:frame.register(plan,contribution_id=self.roots[0])
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_CONTEXT')
  with self.assertRaises(PlatformError):self.api.plan(self.f.agent,self.f.scope,assertion_id=self.claim['assertion_id'],from_revision=1)
 def test_budget_exhaustion_creates_nothing(self):
  before=self.f.store.db.total_changes
  with patch('seraph_platform.evidence_inheritance.MAX_ROWS',2),self.assertRaises(PlatformError) as error:self.plan()
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_LIMIT');self.assertEqual(before,self.f.store.db.total_changes)
 def test_capture_requires_managed_writer(self):
  with self.assertRaises(PlatformError) as error:
   with self.capture():pass
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_CONTEXT')
 def test_empty_capture_cannot_leave_unreadable_registration_receipt(self):
  with self.assertRaises(PlatformError) as error,self.f.store.transaction(),self.capture():pass
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_INCOMPLETE')
  self.assertIsNone(self.f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='inherit'").fetchone())
 def test_storage_header_or_seal_alone_cannot_prove_inheritance(self):
  from seraph_platform.core import digest
  f=self.f;child=self.revise()
  with f.store.transaction():
   f.store.db.execute('INSERT INTO evidence_identity_derivations VALUES (?,?,?,?,?,?,?)',(child,f.scope,1,f.admin.principal_id,'unproven','Synthetic',f.store.clock()))
  with self.assertRaises(PlatformError) as error:self.inspect(child)
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_INCOMPLETE')
  with f.store.transaction():
   f.store.db.executemany('INSERT INTO evidence_identity_roots VALUES (?,?,?)',[(child,f.scope,r) for r in self.roots])
   f.store.db.execute('INSERT INTO evidence_identity_seals VALUES (?,?,?,?,?,?,?)',(child,f.scope,2,digest(self.roots),f.admin.principal_id,'unproven',f.store.clock()))
  with self.assertRaises(PlatformError) as error:self.inspect(child)
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_UNPROVEN')
 def test_changed_transaction_token_invalidates_capture(self):
  plan=self.plan()
  with self.assertRaises(PlatformError) as error,self.f.store.transaction(),self.capture() as frame:
   try:
    with self.f.store.transaction():raise RuntimeError('Synthetic nested abort')
   except RuntimeError:pass
   frame.register(plan,contribution_id=self.roots[0])
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_CONTEXT')
 def test_other_scope_cannot_read_contribution_or_register_plan(self):
  other=self.f.store.create_scope(self.f.admin,'Other synthetic scope')
  with self.assertRaises(PlatformError) as error:self.api.inspect(self.f.admin,other,contribution_id=self.roots[0])
  self.assertEqual(error.exception.code,'NOT_FOUND')
 def inherit(self,rev=1):
  plan=self.plan(rev)
  with self.f.store.transaction(),self.capture('inherit-'+str(rev)) as frame:
   child=self.revise(rev,'child-'+str(rev));frame.register(plan,contribution_id=child)
  return child
 def impact(self,root=None):return self.api.withdrawal_impact(self.f.admin,self.f.scope,contribution_id=root or self.roots[0])
 def test_impact_tracks_all_generations_without_counting_intermediate_support(self):
  self.inherit();self.inherit(2);before=self.f.store.db.total_changes
  impact=self.impact();self.assertEqual(impact,self.impact());self.assertEqual(before,self.f.store.db.total_changes)
  self.assertEqual(impact['derived_contributions'],2);self.assertEqual([e['assertion_revision'] for e in impact['edges']],[1,2,3])
  for edge in impact['edges']:
   self.assertEqual(edge['active_original_roots_before'],2);self.assertEqual(edge['active_original_roots_after'],1);self.assertTrue(edge['edge_active_after'])
  self.assertTrue(impact['runtime_reads_activated']);self.assertFalse(impact['source_eligibility_checked'])
 def test_last_root_loss_does_not_remove_independent_later_manual_support(self):
  f=self.f
  self.claim,self.source=f.add('Synthetic single original',subject_id=self.entities[0],predicate='single_state',object_value={'type':'string','value':'ready'})
  self.body=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])['body']
  self.roots=[f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=?',(self.claim['assertion_id'],)).fetchone()[0]]
  self.inherit();self.inherit(2)
  lost=self.impact();self.assertTrue(all(not edge['edge_active_after'] for edge in lost['edges']))
  f.store.create_assertion(f.admin,f.scope,body={**self.body,'subject_id':self.entities[2]},source_id=self.source['source_id'],source_revision=1,operation_id='independent-manual')
  independent=self.impact();self.assertNotEqual(independent['impact_digest'],lost['impact_digest'])
  self.assertEqual([e['edge_active_after'] for e in independent['edges']],[False,False,True])
  self.assertEqual(independent['edges'][-1]['active_original_roots_after'],1)
 def test_impact_budget_fails_without_partial_counts(self):
  self.inherit();self.inherit(2)
  with patch('seraph_platform.evidence_inheritance.MAX_ROOTS',1),self.assertRaises(PlatformError) as error:self.impact()
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_LIMIT')
 def test_missing_root_links_do_not_hide_incomplete_descendant(self):
  f=self.f;child=self.revise()
  with f.store.transaction():f.store.db.execute('INSERT INTO evidence_identity_derivations VALUES (?,?,?,?,?,?,?)',(child,f.scope,1,f.admin.principal_id,'incomplete','Synthetic',f.store.clock()))
  with self.assertRaises(PlatformError) as error:self.impact()
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_INCOMPLETE')
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  with self.assertRaises(PlatformError) as error:EvidenceWithdrawals(f.store).preview(f.admin,f.scope,contribution_id=self.roots[0])
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_INCOMPLETE')
 def test_impact_requires_current_managed_snapshot_and_scope(self):
  with self.assertRaises(PlatformError) as error:self.api._withdrawal_impact(self.f.scope,self.roots[0])
  self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_CONTEXT')
  other=self.f.store.create_scope(self.f.admin,'Impact other scope')
  with self.assertRaises(PlatformError) as error:self.api.withdrawal_impact(self.f.admin,other,contribution_id=self.roots[0])
  self.assertEqual(error.exception.code,'NOT_FOUND')
 def test_public_withdrawal_preview_blocks_pending_cross_version_runtime(self):
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  self.inherit();api=EvidenceWithdrawals(self.f.store);before=self.f.store.db.total_changes
  plan=api.preview(self.f.admin,self.f.scope,contribution_id=self.roots[0])
  self.assertIn('INHERITED_EVIDENCE_RUNTIME_REQUIRED',plan['blockers']);self.assertFalse(plan['executable'])
  self.assertEqual(plan['inheritance_impact']['derived_contributions'],1)
  self.assertEqual(self.f.store.db.total_changes,before)
  with self.assertRaises(PlatformError) as error:api.apply(self.f.admin,self.f.scope,contribution_id=self.roots[0],preview_digest=plan['preview_digest'],reason='Synthetic',operation_id='blocked-inherited-withdrawal',confirm_withdraw=True)
  self.assertEqual(error.exception.code,'REVIEW_REQUIRED')
  self.assertIsNone(self.f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='blocked-inherited-withdrawal'").fetchone())
