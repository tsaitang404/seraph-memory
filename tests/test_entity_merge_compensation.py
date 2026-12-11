"""Compensating immutable revisions with CAS, no past-database restoration."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_redirects import EntityRedirects
import test_entity_merge_core as fixtures

class CoreCompensationTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.CoreMergeTests();h.setUp();self.addCleanup(h.doCleanups);self.f=h.f;self.merged=h.apply()
 def compensate(self,**kw):
  args=dict(original_operation_id='core-merge',reason='Synthetic correction of the identity decision',operation_id='compensate-core')
  args.update(kw);return self.h.api._compensate_local(self.f.admin,self.f.scope,**args)
 def rejected(self,code,call):
  before=self.f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:call()
  self.assertEqual(error.exception.code,code);self.assertEqual(before,self.f.store.db.total_changes)
 def test_append_restore_preserves_all_versions_evidence_and_old_acceptance(self):
  f=self.f;result=self.compensate();self.assertFalse(result['full_split_complete'])
  current=f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])
  self.assertEqual(current['revision'],3);self.assertEqual(current['body']['subject_id'],self.h.ids[0]);self.assertEqual(len(current['evidence']),2)
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'],2)['body']['subject_id'],self.h.ids[1])
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'],1)['body'],current['body'])
  self.assertEqual(EntityRedirects(f.store).resolve(f.admin,f.scope,entity_id=self.h.ids[0])['canonical_id'],self.h.ids[0])
  self.assertEqual(f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.h.claim['assertion_id'],)).fetchone()[0],1)
  self.assertFalse(f.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_replay_is_exact_and_does_not_append_another_compensation(self):
  first=self.compensate();before=self.f.store.db.total_changes;self.assertEqual(first,self.compensate());self.assertEqual(before,self.f.store.db.total_changes)
  self.rejected('REVISION_CONFLICT',lambda:self.compensate(operation_id='second-compensation'))
 def test_later_body_correction_is_never_overwritten(self):
  f=self.f;body=f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])['body'];body['text']='Later human correction'
  f.store.revise_assertion(f.admin,f.scope,self.h.claim['assertion_id'],body=body,source_id=self.h.evidence['source_id'],source_revision=1,expected_revision=2,reason='Later correction',operation_id='later-correction')
  self.rejected('REVISION_CONFLICT',self.compensate);self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])['body']['text'],'Later human correction')
 def test_later_evidence_on_same_version_is_not_lost(self):
  f=self.f;record=f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])
  source=f.store.record_source(f.admin,f.scope,system='new-support',external_id='third',content='Later support',operation_id='later-support-source')
  f.store.create_assertion(f.admin,f.scope,body=record['body'],source_id=source['source_id'],source_revision=1,operation_id='later-support')
  self.rejected('REVISION_CONFLICT',self.compensate);self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])['evidence']),3)
 def test_new_related_knowledge_requires_reconciliation(self):
  f=self.f;new,_=f.add('memory new related claim',subject_id=self.h.ids[1],predicate='other',object_value={'type':'number','value':2})
  self.rejected('REVISION_CONFLICT',self.compensate);self.assertEqual(f.store.get_assertion(f.admin,f.scope,new['assertion_id'])['body']['subject_id'],self.h.ids[1])
 def test_unrelated_new_knowledge_is_preserved_and_does_not_block(self):
  f=self.f;new,_=f.add('memory unrelated new knowledge');self.compensate()
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,new['assertion_id'])['body']['text'],'memory unrelated new knowledge')
 def test_new_l3_acceptance_is_not_replaced(self):
  f=self.f;f.store.accept(f.admin,f.scope,self.h.claim['assertion_id'],assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=1,reason='Explicit later L3 decision',operation_id='later-accept')
  self.rejected('REVISION_CONFLICT',self.compensate);self.assertEqual(f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.h.claim['assertion_id'],)).fetchone()[0],2)
 def test_failure_after_release_rolls_back_release_and_events(self):
  f=self.f
  def snapshot():return {table:[tuple(row) for row in f.store.db.execute('SELECT * FROM '+table)] for table in ('entity_redirect_heads','entity_redirect_revisions','assertions','assertion_revisions','assertion_evidence','outbox','operations')}
  before=snapshot()
  def fail_after_release(*args,**kwargs):
   self.assertEqual(f.store.db.execute('SELECT revision FROM entity_redirect_heads WHERE source_id=?',(self.h.ids[0],)).fetchone()[0],2)
   raise PlatformError('TEST_ABORT','Synthetic compensation rollback')
  with patch.object(f.store,'revise_assertion',side_effect=fail_after_release) as write:
   with self.assertRaises(PlatformError) as error:self.compensate()
   self.assertEqual(error.exception.code,'TEST_ABORT');self.assertEqual(write.call_count,1)
  self.assertEqual(before,snapshot())
 def test_other_operation_receipt_cannot_be_used_as_a_migration(self):
  self.rejected('COMPENSATION_UNSUPPORTED',lambda:self.compensate(original_operation_id='identity-decision'))

 def test_new_unscoped_foreign_reference_is_not_missed(self):
  f=self.f;f.store.db.execute('CREATE TABLE global_entity_refs(id TEXT PRIMARY KEY,entity_id TEXT REFERENCES entities(id))')
  f.store.db.execute('INSERT INTO global_entity_refs VALUES (?,?)',('later-reference',self.h.ids[0]))
  self.rejected('MERGE_SCOPE_UNSUPPORTED',self.compensate)
 def test_later_identity_review_is_not_overwritten_after_jobs_complete(self):
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.promotion import Promotion
  f=self.f;EvidenceTrust(f.store).identity_attest(f.admin,f.scope,self.h.ids[0],entity_revision=1,expected_attestation_revision=1,status='disputed',namespace='core-merge',external_key='source',reason='Later identity dispute',operation_id='later-identity-review')
  worker=Promotion(f.store)
  for _ in range(20):
   if worker.run_one(f.admin,f.scope)['state']=='idle':break
  else:self.fail('Synthetic identity-review tasks did not finish')
  self.rejected('REVISION_CONFLICT',self.compensate)

 def test_concurrent_same_operation_has_one_compensating_version(self):
  from concurrent.futures import ThreadPoolExecutor
  from seraph_platform import PlatformStore
  from seraph_platform.entity_merge_core import CoreEntityMerge
  f=self.f
  def run(_):
   store=PlatformStore(f.store.path)
   try:return CoreEntityMerge(store)._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Concurrent exact retry',operation_id='concurrent-compensation')
   finally:store.close()
  with ThreadPoolExecutor(max_workers=2) as executor:results=list(executor.map(run,range(2)))
  self.assertEqual(results[0],results[1]);self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])['revision'],3)
  self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM entity_redirect_revisions WHERE source_id=?',(self.h.ids[0],)).fetchone()[0],2)
 def test_authorized_second_admin_uses_original_actor_receipt_without_impersonation(self):
  from seraph_platform import Session
  f=self.f;other=Session(f.store.provision_principal(f.admin,'Second native administrator',admin=True))
  result=self.h.api._compensate_local(other,f.scope,original_operation_id='core-merge',original_principal_id=f.admin.principal_id,reason='Explicit second-admin reconciliation',operation_id='other-admin-compensation')
  self.assertEqual(result['original_principal_id'],f.admin.principal_id)
  self.assertEqual(f.store.db.execute('SELECT principal_id FROM operations WHERE operation_id=?',('other-admin-compensation',)).fetchone()[0],other.principal_id)
 def test_read_delegation_cannot_compensate_and_no_public_tool_is_registered(self):
  from seraph_platform.core import request_authority
  from seraph_platform.service import ToolService
  f=self.f
  with request_authority([f.scope],['read']):self.rejected('INSUFFICIENT_SCOPE',self.compensate)
  self.assertTrue(all(method.__name__!='_compensate_local' for method,_ in ToolService(f.store,[]).tools.values()))

 def test_later_confidence_review_on_same_version_is_not_overwritten(self):
  from seraph_platform.review import KnowledgeReview
  f=self.f;record=f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])
  KnowledgeReview(f.store).assess(f.admin,f.scope,self.h.claim['assertion_id'],assertion_revision=2,expected_review_revision=1,status='verified',confidence=.96,evidence=record['evidence'],reason='Later explicit confidence review',operation_id='later-confidence-review')
  self.rejected('REVISION_CONFLICT',self.compensate)
  review=KnowledgeReview(f.store).get(f.admin,f.scope,self.h.claim['assertion_id']);self.assertEqual(review['confidence'],.96)
