"""Writer inputs preserve source cohorts, actual roots and complete member coverage."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest,encode,request_authority
from seraph_platform.assertion_coalescence_registration_plan import CoalescenceRegistrationPlan
import test_assertion_coalescence as fixtures

class CoalescenceRegistrationPlanTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AssertionCoalescenceTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.f=self.h.f;self.f.link();self.store=self.f.store;self.api=CoalescenceRegistrationPlan(self.store);self.admin=self.f.f.admin;self.scope=self.f.f.scope
 def preview(self,aid=None):return self.api.preview(self.admin,self.scope,assertion_id=aid or self.f.a)
 def withdraw(self,key):
  workspace=self.store._admin(self.admin)['workspace_id']
  operation='registration-stop-'+key
  def effect():
   self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',(key,workspace,self.scope,self.admin.principal_id,operation,'0'*64,'Synthetic registration-plan withdrawal',float(self.store.clock())))
   return dict(root_id=key,fixture_only=True)
  self.store._command(self.admin,self.scope,'accept',operation,'synthetic.registration-root-stop',{},effect)
 def test_complete_plan_is_identical_from_either_member_without_writes(self):
  before=self.f.snapshot();value=self.preview();self.assertEqual(value,self.preview(self.f.b));self.assertEqual(before,self.f.snapshot());self.assertEqual(len(value['members']),2);self.assertEqual(len(value['registrations']),3);self.assertEqual(value['to_revision'],value['from_revision']+1);self.assertFalse(value['executable']);self.assertFalse(value['knowledge_accepted']);self.assertFalse(value['independent_support_created'])
  for member in value['members']:self.assertEqual(member['body_digest'],digest(self.store.get_assertion(self.admin,self.scope,member['assertion_id'],member['assertion_revision'])['body']))
  for group in value['registrations']:self.assertEqual(group['roots_digest'],digest(group['root_ids']));self.assertEqual(group['root_count'],len(group['root_ids']))
 def test_withdrawn_cohort_is_omitted_without_erasing_history(self):
  old=self.preview();target=next(g for g in old['registrations'] if any(self.store.db.execute('SELECT assertion_id FROM evidence_contributions WHERE id=?',(key,)).fetchone()[0]==self.f.a for key in g['parent_ids']));self.withdraw(target['root_ids'][0]);before=self.f.snapshot();new=self.preview();self.assertEqual(len(new['registrations']),2);self.assertNotEqual(old['input_digest'],new['input_digest']);self.assertEqual(before,self.f.snapshot());self.assertFalse(any(target['root_ids'][0] in g['root_ids'] for g in new['registrations']))
 def test_member_without_active_support_is_not_silently_dropped(self):
  old=self.preview()
  for group in old['registrations']:
   for key in group['root_ids']:
    if self.store.db.execute('SELECT assertion_id FROM evidence_contributions WHERE id=?',(key,)).fetchone()[0]==self.f.a:self.withdraw(key)
  before=self.f.snapshot()
  with self.assertRaises(PlatformError):self.preview()
  self.assertEqual(before,self.f.snapshot())
 def test_complete_budgets_fail_without_partial_plan_or_mutation(self):
  before=self.f.snapshot()
  for field in ('MAX_BYTES','MAX_MEMBERS','MAX_REGISTRATIONS'):
   with self.subTest(field=field),patch('seraph_platform.assertion_coalescence_registration_plan.'+field,0),self.assertRaises(PlatformError) as caught:self.preview()
   self.assertEqual(caught.exception.code,'COALESCENCE_REGISTRATION_LIMIT')
  self.assertEqual(before,self.f.snapshot())
 def test_read_and_commit_contexts_and_current_authority_are_required(self):
  value=self.preview();args=dict(assertion_id=self.f.a,expected_digest=value['input_digest']);before=self.f.snapshot()
  with self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction():self.assertEqual(value,self.api.recheck(self.admin,self.scope,**args))
  with self.store.transaction(),request_authority([self.scope],['admin','read','write']),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction(),self.assertRaises(PlatformError):self.preview()
  with self.assertRaises(PlatformError):self.api.preview(self.f.f.agent,self.scope,assertion_id=self.f.a)
  with self.assertRaises(PlatformError):self.preview(' '+self.f.a)
  self.assertEqual(before,self.f.snapshot())
 def test_old_digest_is_rejected_after_original_root_withdrawal(self):
  value=self.preview();self.withdraw(value['registrations'][0]['root_ids'][0]);before=self.f.snapshot()
  with self.store.transaction(),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,assertion_id=self.f.a,expected_digest=value['input_digest'])
  self.assertEqual(before,self.f.snapshot())
 def test_shared_source_is_one_registration_with_both_original_contributions(self):
  from seraph_platform.evidence_contributions import EvidenceContributions
  source=self.f.h.proof['source_id']
  def effect():
   self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(self.f.a,1,self.scope,source,1))
   EvidenceContributions(self.store)._record(self.admin,self.scope,self.f.a,1,source,1,operation_id='registration-shared-source',kind='assertion.create',edge_added=True)
   return dict(assertion_id=self.f.a,revision=1)
  self.store._command(self.admin,self.scope,'write','registration-shared-source','assertion.create',{},effect)
  before=self.f.snapshot();value=self.preview();group=next(g for g in value['registrations'] if g['source_id']==source);self.assertEqual(len(value['registrations']),3);self.assertEqual(len(group['parent_ids']),2);self.assertEqual(group['root_count'],2);self.assertFalse(value['independent_support_created']);self.assertEqual(before,self.f.snapshot())
 def test_complete_plan_can_materialize_sealed_reader_compatible_synthetic_registration(self):
  from seraph_platform.evidence_contributions import EvidenceContributions
  from seraph_platform.evidence_coalescence import KIND,SCHEMA
  from seraph_platform.evidence_inheritance import EvidenceInheritance
  value=self.preview();target=value['target_assertion_id'];body=self.store.get_assertion(self.admin,self.scope,target)['body'];children=[]
  for i,group in enumerate(value['registrations']):
   operation='registration-child-'+str(i)
   if i==0:
    before=self.f.snapshot()
    with self.assertRaises(PlatformError) as caught:self.store.revise_assertion(self.admin,self.scope,target,body=body,source_id=group['source_id'],source_revision=group['source_revision'],expected_revision=value['from_revision'],reason='Synthetic planned candidate',operation_id=operation)
    self.assertEqual(caught.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.f.snapshot())
   # Private synthetic storage only: the ordinary revision API deliberately
   # remains blocked for this component until the reviewed writer is complete.
   def effect():
    if i==0:
     self.store.db.execute('INSERT INTO assertion_revisions VALUES (?,?,?,?,?,?,?,?,?)',(target,self.scope,value['to_revision'],encode(body),group['source_id'],group['source_revision'],'Synthetic fixture only',operation,self.store.clock()))
     self.store.db.execute('UPDATE assertions SET current_revision=? WHERE id=?',(value['to_revision'],target))
    self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(target,value['to_revision'],self.scope,group['source_id'],group['source_revision']))
    EvidenceContributions(self.store)._record(self.admin,self.scope,target,value['to_revision'],group['source_id'],group['source_revision'],operation_id=operation,kind='assertion.revise',edge_added=True)
    return dict(assertion_id=target,revision=value['to_revision'])
   self.store._command(self.admin,self.scope,'write',operation,'assertion.revise',{},effect)
   children.append(self.store.db.execute('SELECT id FROM evidence_contributions WHERE operation_id=?',(operation,)).fetchone()[0])
  request={key:value[key] for key in ('scope_id','target_assertion_id','from_revision','to_revision','child_body_digest','members')};request.update(preparation_digest='0'*64,decision_digest='1'*64,assessment_digest='2'*64,reason='Synthetic reader compatibility fixture',registrations=[dict(group,contribution_id=child) for group,child in zip(value['registrations'],children)])
  workspace=self.store._admin(self.admin)['workspace_id'];operation='registration-materialized'
  def register():
   for group in request['registrations']:
    child=group['contribution_id'];self.store.db.execute('INSERT INTO evidence_coalescence_derivations VALUES (?,?,?,?,?,?,?,?)',(child,self.scope,workspace,self.admin.principal_id,operation,value['from_revision'],request['reason'],float(self.store.clock())))
    for root in group['root_ids']:self.store.db.execute('INSERT INTO evidence_coalescence_roots VALUES (?,?,?)',(child,self.scope,root))
    self.store.db.execute('INSERT INTO evidence_coalescence_seals VALUES (?,?,?,?,?,?,?)',(child,self.scope,group['root_count'],group['roots_digest'],self.admin.principal_id,operation,float(self.store.clock())))
   return dict(schema=SCHEMA,scope_id=self.scope,request=request,history_retained=True,knowledge_accepted=False,independent_support_created=False)
  self.store._command(self.admin,self.scope,'accept',operation,KIND,request,register)
  before=self.f.snapshot()
  for group,child in zip(value['registrations'],children):
   state=EvidenceInheritance(self.store).inspect(self.admin,self.scope,contribution_id=child);self.assertEqual(state['roots'],group['root_ids']);self.assertEqual(state['active_roots'],group['root_ids']);self.assertEqual(state['derivation_kind'],'coalescence')
  self.assertEqual(before,self.f.snapshot());self.assertEqual(len(self.store.get_assertion(self.admin,self.scope,target,value['to_revision'])['evidence']),3)
