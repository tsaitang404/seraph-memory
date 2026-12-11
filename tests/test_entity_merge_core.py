"""Unregistered core transaction only, with synthetic manual identity evidence."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.trust import EvidenceTrust
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.entity_merge_core import CoreEntityMerge
from seraph_platform.entity_redirects import EntityRedirects
import test_retrieval as fixtures

class CoreMergeTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups);self.ids=[];trust=EvidenceTrust(f.store)
  for key in ('source','target'):
   entity=f.store.create_entity(f.admin,f.scope,namespace='core-merge',external_key=key,type_key='host',name=key,operation_id='core-entity-'+key)['entity_id'];self.ids.append(entity)
   trust.identity_attest(f.admin,f.scope,entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='core-merge',external_key=key,reason='Synthetic identity review',operation_id='identity-'+key)
  self.claim,self.evidence=f.add('memory original claim',subject_id=self.ids[0],predicate='state',object_value={'type':'string','value':'ready'})
  self.second=f.store.record_source(f.admin,f.scope,system='independent',external_id='second',content='Synthetic supporting evidence',operation_id='second-source')
  body=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])['body']
  f.store.create_assertion(f.admin,f.scope,body=body,source_id=self.second['source_id'],source_revision=1,operation_id='second-support')
  from seraph_platform.review import KnowledgeReview
  KnowledgeReview(f.store).assess(f.admin,f.scope,self.claim['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.95,evidence=[{'source_id':self.evidence['source_id'],'source_revision':1},{'source_id':self.second['source_id'],'source_revision':1}],reason='Synthetic old-version review',operation_id='old-version-review')
  f.store.accept(f.admin,f.scope,self.claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic original acceptance',operation_id='core-accept')
  self.proof=f.store.record_source(f.admin,f.scope,system='manual.identity',external_id='decision',content='Synthetic decision: both records identify the same real host.',operation_id='identity-decision')
  trust.source_attest(f.admin,f.scope,self.proof['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='record://synthetic-decision',reason='Synthetic review',operation_id='decision-reviewed')
  from seraph_platform.promotion import Promotion
  worker=Promotion(f.store)
  for _ in range(20):
   if worker.run_one(f.admin,f.scope)['state']=='idle':break
  else:self.fail('Synthetic promotion jobs did not drain')
  self.api=CoreEntityMerge(f.store);self.plan=self.preview()
 def preview(self):
  return EntityMergePreview(self.f.store).preview(self.f.admin,self.f.scope,source_entity_id=self.ids[0],target_entity_id=self.ids[1],expected_source_revision=1,expected_target_revision=1)
 def apply(self,**kw):
  args=dict(source_id=self.ids[0],target_id=self.ids[1],expected_source_revision=1,expected_target_revision=1,plan_digest=self.plan['plan_digest'],decision_source_id=self.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic reviewed identity correction',operation_id='core-merge')
  args.update(kw);return self.api._apply_local(self.f.admin,self.f.scope,**args)
 def test_atomic_current_references_and_complete_evidence_with_original_l3_retained(self):
  f=self.f;result=self.apply();self.assertFalse(result['full_merge_complete']);self.assertFalse(result['accepted_revisions_transferred'])
  original=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'],1);current=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])
  self.assertEqual(original['body']['subject_id'],self.ids[0]);self.assertEqual(current['body']['subject_id'],self.ids[1]);self.assertEqual(current['revision'],2)
  self.assertEqual(original['evidence'],current['evidence']);self.assertEqual(len(current['evidence']),2)
  self.assertEqual(f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.claim['assertion_id'],)).fetchone()[0],1)
  self.assertEqual(EntityRedirects(f.store).resolve(f.admin,f.scope,entity_id=self.ids[0])['canonical_id'],self.ids[1])
  self.assertEqual(f.store.get_entity(f.admin,f.scope,self.ids[0])['name'],'source')
  item=next(item for item in f.search()['items'] if item['assertion_id']==self.claim['assertion_id'])
  self.assertIsNone(item['confidence']);self.assertEqual(item['review_status'],'unassessed')
 def test_completed_outer_receipt_replays_without_revisions_or_events(self):
  first=self.apply();before=self.f.store.db.total_changes;self.assertEqual(first,self.apply());self.assertEqual(before,self.f.store.db.total_changes)
 def test_failure_after_reference_updates_rolls_back_revisions_evidence_events_and_receipts(self):
  f=self.f
  def snapshot():
   return {table:[tuple(r) for r in f.store.db.execute('SELECT * FROM '+table)] for table in ('assertions','assertion_revisions','assertion_keys','assertion_evidence','evidence_contributions','operations','outbox','entity_redirect_heads','entity_redirect_revisions')}
  before=snapshot()
  with patch.object(EntityRedirects,'_append_in_transaction',side_effect=PlatformError('TEST_ABORT','Synthetic rollback')) as append:
   with self.assertRaises(PlatformError) as error:self.apply()
   self.assertEqual(error.exception.code,'TEST_ABORT');self.assertEqual(append.call_count,1)
  self.assertEqual(before,snapshot());self.assertFalse(f.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_stale_preview_cannot_authorize_reference_migration(self):
  f=self.f;f.store.revise_entity(f.admin,f.scope,self.ids[1],name='Changed',description='',expected_revision=1,reason='Synthetic',operation_id='change-target')
  before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,f.store.db.total_changes)

 def test_active_jobs_require_explicit_processing_before_migration(self):
  f=self.f
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,self.proof['source_id'],source_revision=1,expected_attestation_revision=1,status='verified',origin_family='manual-review',origin_ref='record://synthetic-decision',reason='Synthetic recheck',operation_id='queued-proof-recheck')
  before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,f.store.db.total_changes)
 def test_unknown_reference_table_is_not_silently_ignored(self):
  f=self.f;f.store.db.execute('CREATE TABLE unknown_entity_refs(id TEXT PRIMARY KEY,entity_id TEXT REFERENCES entities(id),scope_id TEXT)')
  f.store.db.execute('INSERT INTO unknown_entity_refs VALUES (?,?,?)',('synthetic',self.ids[0],f.scope));self.plan=self.preview();before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,f.store.db.total_changes)
 def test_canonical_assertion_collision_aborts_before_any_revision(self):
  f=self.f;f.add('memory other object claim',subject_id=self.ids[1],predicate='state',object_value={'type':'string','value':'ready'});self.plan=self.preview();before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,f.store.db.total_changes)
 def test_stale_decision_evidence_does_not_authorize_migration(self):
  f=self.f;f.store.record_source(f.admin,f.scope,system='manual.identity',external_id='decision',content='Changed identity decision',expected_revision=1,operation_id='decision-changed')
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED')
 def test_command_is_not_exposed_and_delegated_read_cannot_migrate(self):
  from seraph_platform.service import ToolService
  from seraph_platform.core import request_authority
  self.assertTrue(all(method.__name__!='_apply_local' for method,_ in ToolService(self.f.store,[]).tools.values()))
  with request_authority([self.f.scope],['read']),self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

 def test_existing_alias_component_cannot_escape_complete_reference_census(self):
  f=self.f;other=f.store.create_entity(f.admin,f.scope,namespace='core-merge',external_key='earlier-alias',type_key='host',name='Earlier alias',operation_id='earlier-alias')['entity_id']
  with f.store.transaction():
   EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=other,target_id=self.ids[0],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic prior identity',operation_id='earlier-redirect')
  self.plan=self.preview();before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,f.store.db.total_changes)

 def test_subject_and_object_references_migrate_together_with_original_evidence(self):
  f=self.f;third=f.store.create_entity(f.admin,f.scope,namespace='core-merge',external_key='third',type_key='host',name='Third',operation_id='third-entity')['entity_id']
  other,_=f.add('memory incoming relation',subject_id=third,predicate='uses',object_entity_id=self.ids[0]);self.plan=self.preview()
  result=self.apply();self.assertEqual(len(result['migrated_assertions']),2)
  record=f.store.get_assertion(f.admin,f.scope,other['assertion_id']);self.assertEqual(record['revision'],2);self.assertEqual(record['body']['object_entity_id'],self.ids[1])
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,other['assertion_id'],1)['body']['object_entity_id'],self.ids[0])

 def test_opaque_scoped_data_is_rejected_even_without_a_foreign_key(self):
  f=self.f;f.store.db.execute('CREATE TABLE opaque_entity_payloads(id TEXT PRIMARY KEY,scope_id TEXT,payload_json TEXT)')
  f.store.db.execute('INSERT INTO opaque_entity_payloads VALUES (?,?,?)',('opaque',f.scope,'{}'));self.plan=self.preview();before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,f.store.db.total_changes)

 def component_fixture(self):
  f=self.f;leaves=[];claims=[]
  for index,root in enumerate(self.ids):
   key='leaf-'+str(index)
   leaf=f.store.create_entity(f.admin,f.scope,namespace='core-merge',external_key=key,type_key='host',name=key,operation_id=key)['entity_id']
   EvidenceTrust(f.store).identity_attest(f.admin,f.scope,leaf,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='core-merge',external_key=key,reason='Synthetic alias identity',operation_id='verify-'+key)
   claim,_=f.add('memory '+key,subject_id=leaf,predicate='alias-state',object_value={'type':'string','value':key})
   with f.store.transaction():
    EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=leaf,target_id=root,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic existing alias',operation_id='redirect-'+key)
   leaves.append(leaf);claims.append(claim['assertion_id'])
  from seraph_platform.promotion import Promotion
  worker=Promotion(f.store)
  for _ in range(30):
   if worker.run_one(f.admin,f.scope)['state']=='idle':break
  else:self.fail('Alias tasks did not drain')
  self.plan=self.preview();return leaves,claims

 def test_complete_components_apply_and_compensate_to_original_roots(self):
  f=self.f;leaves,claims=self.component_fixture();result=self.apply()
  self.assertEqual(set(result['member_guards']),set(self.ids+leaves))
  self.assertEqual(len(result['migrated_assertions']),3)
  for claim in claims:self.assertEqual(f.store.get_assertion(f.admin,f.scope,claim)['body']['subject_id'],self.ids[1])
  # Finish only jobs created by this migration before attempting compensation.
  from seraph_platform.promotion import Promotion
  worker=Promotion(f.store)
  for _ in range(30):
   if worker.run_one(f.admin,f.scope)['state']=='idle':break
  undone=self.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic undo',operation_id='undo-components')
  for index,claim in enumerate(claims):
   self.assertEqual(f.store.get_assertion(f.admin,f.scope,claim)['body']['subject_id'],self.ids[index])
   self.assertEqual(f.store.get_assertion(f.admin,f.scope,claim,1)['body']['subject_id'],leaves[index])
   self.assertEqual(EntityRedirects(f.store).resolve(f.admin,f.scope,entity_id=leaves[index])['canonical_id'],self.ids[index])
   item=next(item for item in undone['restored_assertions'] if item['assertion_id']==claim)
   self.assertTrue(item['canonical_projection'])
  before=f.store.db.total_changes
  self.assertEqual(undone,self.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic undo',operation_id='undo-components'))
  self.assertEqual(before,f.store.db.total_changes)
  self.assertFalse(f.store.db.execute('PRAGMA foreign_key_check').fetchall())

 def test_component_member_revision_change_blocks_compensation(self):
  f=self.f;leaves,_=self.component_fixture();self.apply()
  f.store.revise_entity(f.admin,f.scope,leaves[0],name='Later alias edit',description='',expected_revision=1,reason='Synthetic later correction',operation_id='later-leaf')
  before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:
   self.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic undo',operation_id='undo-components')
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,f.store.db.total_changes)

 def test_component_migration_rolls_back_as_one_unit_and_replays_once(self):
  f=self.f;leaves,claims=self.component_fixture()
  tables=('assertions','assertion_revisions','assertion_keys','assertion_evidence','evidence_contributions','operations','outbox','entity_redirect_heads','entity_redirect_revisions')
  def snapshot():return {table:[tuple(row) for row in f.store.db.execute('SELECT * FROM '+table)] for table in tables}
  before=snapshot()
  with patch.object(EntityRedirects,'_append_in_transaction',side_effect=PlatformError('TEST_ABORT','Synthetic component fault')):
   with self.assertRaises(PlatformError) as error:self.apply()
   self.assertEqual(error.exception.code,'TEST_ABORT')
  self.assertEqual(before,snapshot())
  result=self.apply();before=snapshot();self.assertEqual(result,self.apply());self.assertEqual(before,snapshot())

 def test_component_compensation_failure_restores_merged_state_atomically(self):
  f=self.f;self.component_fixture();self.apply()
  tables=('assertions','assertion_revisions','operations','outbox','entity_redirect_heads','entity_redirect_revisions')
  def snapshot():return {table:[tuple(row) for row in f.store.db.execute('SELECT * FROM '+table)] for table in tables}
  before=snapshot()
  with patch.object(f.store,'revise_assertion',side_effect=PlatformError('TEST_ABORT','Synthetic compensation fault')):
   with self.assertRaises(PlatformError) as error:
    self.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic undo',operation_id='undo-components')
   self.assertEqual(error.exception.code,'TEST_ABORT')
  self.assertEqual(before,snapshot())

 def test_component_key_inventory_change_blocks_compensation(self):
  f=self.f;leaves,_=self.component_fixture();self.apply()
  f.store.db.execute('INSERT INTO entity_keys VALUES (?,?,?,?)',(f.scope,'extra-alias-key','Synthetic key',leaves[1]))
  before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:
   self.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic undo',operation_id='undo-components')
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,f.store.db.total_changes)

 def test_new_component_member_blocks_compensation(self):
  f=self.f;self.component_fixture();self.apply()
  other=f.store.create_entity(f.admin,f.scope,namespace='core-merge',external_key='later-member',type_key='host',name='Later member',operation_id='later-member')['entity_id']
  with f.store.transaction():
   EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=other,target_id=self.ids[1],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic later membership',operation_id='later-member-link')
  before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:
   self.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic undo',operation_id='undo-components')
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,f.store.db.total_changes)

 def test_target_root_current_version_is_not_rewritten(self):
  f=self.f;claim,_=f.add('Synthetic unchanged target',subject_id=self.ids[1],predicate='target-state',object_value={'type':'string','value':'original'})
  self.component_fixture();result=self.apply()
  self.assertNotIn(claim['assertion_id'],{item['assertion_id'] for item in result['migrated_assertions']})
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,claim['assertion_id'])['revision'],1)
