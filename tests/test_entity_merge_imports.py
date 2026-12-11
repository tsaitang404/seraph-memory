"""Native imported-reference retention, with exact old IDs and compensating undo."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode,digest
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.entity_merge_imports import import_reference_guard,IMPORT_TABLES
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.entity_merge_core import CoreEntityMerge
from seraph_platform.trust import EvidenceTrust
import test_platform_core as fixtures

class ImportedMergeTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.PlatformCase();f.setUp();self.addCleanup(f.doCleanups);self.store=f.store
  self.batch=OfflineImporter(f.store).import_data(f.admin,f.scope,instance_id='merge-import',data={
   'entities':[{'entity_id':1,'name':'Source host','entity_type':'host'},{'entity_id':2,'name':'Target host','entity_type':'host'},{'entity_id':3,'name':'Service','entity_type':'service'}],
   'facts':[{'fact_id':7,'content':'Synthetic imported evidence'}],
   'relations':[{'relation_id':8,'source_entity':1,'target_entity':3,'relation':'uses'}],
   'fact_entities':[{'fact_id':7,'entity_id':1}],
   'notes':[{'noteId':getattr(self,'source_note_id','host-note'),'title':'Synthetic host note','type':'text','content':'Synthetic retained note','attributes':[{'type':'label','name':'entityId','value':'1'}]},
            {'noteId':'zz-target-note','title':'Synthetic target note','type':'text','content':'Synthetic target manual content','attributes':[{'type':'label','name':'entityId','value':'2'}]}]})['batch_id']
  self.access=LegacyAccess(f.store);self.ids=[self.resolve('entity',n)['targets'][0]['id'] for n in (1,2)]
  trust=EvidenceTrust(f.store)
  for n,key in enumerate(self.ids):
   row=f.store.db.execute('SELECT namespace,external_key FROM entity_keys WHERE entity_id=?',(key,)).fetchone()
   trust.identity_attest(f.admin,f.scope,key,entity_revision=1,expected_attestation_revision=0,status='verified',namespace=row[0],external_key=row[1],reason='Synthetic imported identity review',operation_id='identity-'+str(n))
  self.proof=f.store.record_source(f.admin,f.scope,system='manual.identity',external_id='import-merge',content='Synthetic manual same-host identity decision',operation_id='proof')
  trust.source_attest(f.admin,f.scope,self.proof['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://import-merge',reason='Synthetic proof',operation_id='proof-reviewed')
  from seraph_platform.promotion import Promotion
  worker=Promotion(f.store)
  for _ in range(50):
   if worker.run_one(f.admin,f.scope)['state']=='idle':break
  else:self.fail('Import fixture jobs did not drain')
  self.api=CoreEntityMerge(f.store);self.plan=self.preview()
 def resolve(self,kind,key):return self.access.resolve(self.f.admin,self.f.scope,instance_id='merge-import',kind=kind,legacy_id=str(key))
 def preview(self):return EntityMergePreview(self.store).preview(self.f.admin,self.f.scope,source_entity_id=self.ids[0],target_entity_id=self.ids[1],expected_source_revision=1,expected_target_revision=1)
 def apply(self):return self.api._apply_local(self.f.admin,self.f.scope,source_id=self.ids[0],target_id=self.ids[1],expected_source_revision=1,expected_target_revision=1,plan_digest=self.plan['plan_digest'],decision_source_id=self.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic identity decision',operation_id='merge-import')
 def undo(self):return self.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='merge-import',reason='Synthetic undo',operation_id='undo-import')
 def snapshot(self):return {table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)] for table in IMPORT_TABLES}
 def test_imported_ids_ledger_fact_links_and_note_bindings_survive_merge_and_undo(self):
  before=self.snapshot();relation=self.resolve('relation',8)['targets'][0]['id'];result=self.apply()
  self.assertEqual(before,self.snapshot());self.assertEqual(result['import_reference_guard'],self.plan['import_reference_guard'])
  old=self.resolve('entity',1)['targets'][0];self.assertEqual(old['id'],self.ids[0]);self.assertEqual(old['canonical_id'],self.ids[1])
  note=self.access.note_targets(self.f.admin,self.f.scope,instance_id='merge-import',note_id='host-note')
  self.assertEqual(note['entity_ids'],[self.ids[0]]);self.assertTrue(note['requires_identity_review'])
  from seraph_platform.legacy_fact_tools import LegacyFactTools
  facts=LegacyFactTools(self.store).read(self.f.admin,self.f.scope,instance_id='merge-import',action='probe',entity='Target host')
  self.assertEqual([item['fact_id'] for item in facts['results']],[7]);self.assertTrue(facts['results'][0]['requires_identity_review'])
  self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,relation)['body']['subject_id'],self.ids[1])
  self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,relation,1)['body']['subject_id'],self.ids[0])
  self.undo();self.assertEqual(before,self.snapshot());self.assertNotIn('canonical_id',self.resolve('entity',1)['targets'][0])
  self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,relation)['body']['subject_id'],self.ids[0])
 def test_import_metadata_change_invalidates_preview_and_compensation(self):
  self.store.db.execute('UPDATE trilium_notes SET metadata_json=? WHERE note_id=?',(encode({'exported':True,'synthetic_changed':True}),'host-note'))
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
  self.plan=self.preview();self.apply()
  self.store.db.execute('UPDATE trilium_notes SET metadata_json=? WHERE note_id=?',(encode({'exported':True,'synthetic_changed':False}),'host-note'))
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
 def test_import_retention_never_returns_partial_or_raw_content(self):
  f=self.f
  with self.store.transaction():
   for limit in ({'max_rows':1},{'max_bytes':1}):
    with self.assertRaises(PlatformError) as error:import_reference_guard(self.store,f.scope,**limit)
    self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')
  self.assertNotIn('Synthetic retained note',str(self.plan['import_reference_guard']))
 def test_native_failure_rolls_back_redirect_and_imports_remain_exact(self):
  from seraph_platform.entity_redirects import EntityRedirects
  before=self.snapshot()
  with patch.object(EntityRedirects,'_append_in_transaction',side_effect=PlatformError('TEST_ABORT','Synthetic failure')):
   with self.assertRaises(PlatformError) as error:self.apply()
   self.assertEqual(error.exception.code,'TEST_ABORT')
  self.assertEqual(before,self.snapshot());self.assertNotIn('canonical_id',self.resolve('entity',1)['targets'][0])

 def test_corrupt_ledger_cannot_authorize_a_fresh_plan(self):
  self.store.db.execute("UPDATE import_items SET record_json='{}' WHERE batch_id=? AND ordinal=0",(self.batch,))
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

 def test_import_schema_extensions_require_new_reviewed_contract(self):
  self.store.db.execute('ALTER TABLE trilium_notes ADD COLUMN unknown_entity_id TEXT')
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED')

 def test_import_migration_completed_receipt_replays_without_touching_ledger(self):
  result=self.apply();before=self.snapshot();changes=self.store.db.total_changes
  self.assertEqual(result,self.apply());self.assertEqual(before,self.snapshot());self.assertEqual(changes,self.store.db.total_changes)

 def test_source_sync_mapping_is_retained_and_fenced_until_merge_undo(self):
  from seraph_platform.trilium_mapping import TriliumMapping
  f=self.f;sync=TriliumMapping(self.store);document=sync.snapshot(f.admin,f.scope,self.ids[0])['document']
  mapped=sync.bind(f.admin,f.scope,instance_id='merge-import',entity_id=self.ids[0],note_id='host-note',note_document=document,manual_html='<p>Synthetic manual section</p>',remote_revision='synthetic-v1',operation_id='bind-import')
  prepared=sync.prepare(f.admin,f.scope,mapping_id=mapped['mapping_id'],expected_revision=1,note_document=document,manual_html='<p>Synthetic manual section</p>',remote_revision='synthetic-v1',operation_id='prepare-import')
  self.plan=self.preview();before=self.snapshot();self.apply();self.assertEqual(before,self.snapshot())
  current=sync.get(f.admin,f.scope,mapping_id=mapped['mapping_id']);self.assertTrue(current['sync_write_blocked']);self.assertEqual(current['baseline'],document)
  with self.assertRaises(PlatformError) as error:sync.acknowledge(f.admin,f.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='ack-after-merge')
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
  self.undo();self.assertEqual(before,self.snapshot());self.assertNotIn('sync_write_blocked',sync.get(f.admin,f.scope,mapping_id=mapped['mapping_id']))
  with self.assertRaises(PlatformError) as error:sync.acknowledge(f.admin,f.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='ack-after-undo')
  self.assertEqual(error.exception.code,'TRILIUM_PLAN_STALE')

 def note_review(self):
  from seraph_platform.migration_decisions import template
  ledger=self.store.db.execute("SELECT ordinal,record_digest FROM import_items WHERE batch_id=? AND kind='note' AND legacy_id='host-note'",(self.batch,)).fetchone()
  report={'audit':{'instance':'merge-import'},'invalid_references':[],'identity_candidates':[{'review_id':'note:host-note','note_id':'host-note','source':{'ledger_ordinal':ledger[0],'note_record_sha256':ledger[1]}}]}
  document=template(report);document['decisions'][0].update(action='bind_entity',target={'legacy_entity_id':'1'},reviewer='Synthetic reviewer',reason='Synthetic note decision',evidence_refs=['synthetic://inventory'])
  return report,document

 def test_existing_note_decisions_retain_original_target_and_stale_new_decisions_are_blocked(self):
  from seraph_platform.decision_executor import DecisionExecutor
  report,document=self.note_review();f=self.f;executor=DecisionExecutor(self.store)
  saved=executor.apply(f.admin,self.batch,report,document,expected_heads={'note:host-note':None},operation_id='note-decision')
  self.plan=self.preview();before=self.snapshot();self.apply();self.assertEqual(before,self.snapshot())
  note=self.access.note_targets(f.admin,f.scope,instance_id='merge-import',note_id='host-note')
  self.assertEqual(note['entity_ids'],[self.ids[0]]);self.assertTrue(note['requires_identity_review'])
  with self.assertRaises(PlatformError) as error:
   executor.apply(f.admin,self.batch,report,document,expected_heads={'note:host-note':saved['events']['note:host-note']},operation_id='stale-note-decision')
  self.assertEqual(error.exception.code,'CANONICAL_IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
  self.assertEqual(saved,executor.apply(f.admin,self.batch,report,document,expected_heads={'note:host-note':None},operation_id='note-decision'))
  self.undo();self.assertEqual(before,self.snapshot())

 def test_unrelated_note_quarantine_remains_closed_through_merge_and_undo(self):
  from seraph_platform.migration_quarantine import MigrationQuarantine,source_held
  report,_=self.note_review();f=self.f
  MigrationQuarantine(self.store).apply(f.admin,self.batch,report,reviewer='Synthetic reviewer',reason='Synthetic unresolved note',evidence_ref='synthetic://review',operation_id='hold-note')
  self.plan=self.preview();before=self.snapshot();self.apply()
  note=self.access.note_targets(f.admin,f.scope,instance_id='merge-import',note_id='host-note')
  self.assertEqual(note['disposition'],'quarantined');self.assertEqual(note['entity_ids'],[])
  source=self.store.db.execute('SELECT source_id FROM trilium_notes WHERE note_id=?',('host-note',)).fetchone()[0]
  self.assertTrue(source_held(self.store,f.scope,source));self.assertEqual(before,self.snapshot())
  self.undo();self.assertTrue(source_held(self.store,f.scope,source));self.assertEqual(before,self.snapshot())

 def test_new_review_decision_prevents_overwriting_it_during_merge_compensation(self):
  from seraph_platform.decision_executor import DecisionExecutor
  report,document=self.note_review();f=self.f;self.apply()
  document['decisions'][0].update(action='historical',target=None)
  DecisionExecutor(self.store).apply(f.admin,self.batch,report,document,expected_heads={'note:host-note':None},operation_id='later-historical-decision')
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())

 def test_held_knowledge_cannot_be_migrated_to_escape_quarantine(self):
  from seraph_platform.migration_quarantine import MigrationQuarantine
  report,_=self.note_review();f=self.f
  source=self.store.db.execute('SELECT source_id FROM trilium_notes WHERE note_id=?',('host-note',)).fetchone()[0]
  claim=self.store.create_assertion(f.admin,f.scope,body={'text':'Synthetic quarantined identity fact','subject_id':self.ids[0],'predicate':'held-state','object_value':{'type':'string','value':'unverified'}},source_id=source,source_revision=1,operation_id='held-identity-fact')
  MigrationQuarantine(self.store).apply(f.admin,self.batch,report,reviewer='Synthetic reviewer',reason='Synthetic unresolved source',evidence_ref='synthetic://review',operation_id='hold-fact-note')
  self.plan=self.preview();before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'MIGRATION_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
  self.assertEqual(self.store.get_assertion(f.admin,f.scope,claim['assertion_id'])['revision'],1)
  self.assertNotIn('canonical_id',self.resolve('entity',1)['targets'][0])

 def test_quarantined_ancestor_cannot_authorize_migrated_derived_knowledge(self):
  from seraph_platform.migration_quarantine import MigrationQuarantine
  from seraph_platform.promotion import Promotion
  report,_=self.note_review();f=self.f
  note_source=self.store.db.execute('SELECT source_id FROM trilium_notes WHERE note_id=?',('host-note',)).fetchone()[0]
  derived=self.store.record_source(f.admin,f.scope,system='synthetic.derived',external_id='held-parent',content='Synthetic derived observation',operation_id='derived-observation')
  EvidenceTrust(self.store).source_attest(f.admin,f.scope,derived['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic',origin_ref='synthetic://derived',parents=[{'source_id':note_source,'source_revision':1}],reason='Synthetic provenance',operation_id='derived-parents')
  self.store.create_assertion(f.admin,f.scope,body={'text':'Synthetic derived identity fact','subject_id':self.ids[0],'predicate':'derived-state','object_value':{'type':'string','value':'unverified'}},source_id=derived['source_id'],source_revision=1,operation_id='derived-identity-fact')
  worker=Promotion(self.store)
  for _ in range(50):
   if worker.run_one(f.admin,f.scope)['state']=='idle':break
  MigrationQuarantine(self.store).apply(f.admin,self.batch,report,reviewer='Synthetic reviewer',reason='Synthetic unresolved ancestor',evidence_ref='synthetic://review',operation_id='hold-derived-parent')
  self.plan=self.preview();before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED');self.assertEqual(before,self.snapshot())

 def legacy_fact(self):
  from seraph_platform.legacy_fact_tools import LegacyFactTools
  tools=LegacyFactTools(self.store)
  item=next(item for item in tools.read(self.f.admin,self.f.scope,instance_id='merge-import',action='list')['facts'] if item['fact_id']==7)
  return tools,item

 def test_prior_legacy_fact_edit_and_new_fact_remain_exact_through_merge_and_undo(self):
  f=self.f;tools,item=self.legacy_fact()
  tools.update(f.admin,f.scope,instance_id='merge-import',fact_id=7,expected_revisions=item['native_revisions'],expected_fact_revision=1,content='Synthetic corrected imported fact',operation_id='correct-before-merge')
  added=tools.add(f.admin,f.scope,instance_id='merge-import',content='Synthetic new legacy fact',operation_id='add-before-merge')
  self.plan=self.preview();before=self.snapshot();self.apply();self.assertEqual(before,self.snapshot())
  read=tools.read(f.admin,f.scope,instance_id='merge-import',action='list')['facts']
  edited=next(item for item in read if item['fact_id']==7);self.assertEqual(edited['fact_revision'],2);self.assertEqual(edited['content'],'Synthetic corrected imported fact')
  self.assertIn(added['fact_id'],[item['fact_id'] for item in read]);self.undo();self.assertEqual(before,self.snapshot())

 def test_withdrawn_legacy_fact_stays_withdrawn_after_merge_and_undo(self):
  f=self.f;tools,item=self.legacy_fact()
  tools.remove(f.admin,f.scope,instance_id='merge-import',fact_id=7,expected_revisions=item['native_revisions'],expected_fact_revision=1,reason='Synthetic withdrawal',operation_id='withdraw-before-merge')
  self.plan=self.preview();before=self.snapshot();self.apply()
  self.assertTrue(self.resolve('fact',7)['withdrawn']);self.assertEqual(tools.read(f.admin,f.scope,instance_id='merge-import',action='list')['count'],0)
  self.undo();self.assertEqual(before,self.snapshot());self.assertTrue(self.resolve('fact',7)['withdrawn'])

 def test_revision_bound_feedback_is_not_transferred_to_migrated_assertion(self):
  from seraph_platform.review import KnowledgeReview
  f=self.f;relation=self.resolve('relation',8)['targets'][0]['id']
  KnowledgeReview(self.store).feedback(f.admin,f.scope,relation,assertion_revision=1,kind='helpful',reason='Synthetic old-version feedback',operation_id='old-relation-feedback')
  self.plan=self.preview();before=self.snapshot();self.apply()
  self.assertEqual(before,self.snapshot())
  self.assertEqual(self.store.db.execute('SELECT assertion_revision FROM knowledge_feedback WHERE assertion_id=?',(relation,)).fetchone()[0],1)
  self.assertEqual(self.store.get_assertion(f.admin,f.scope,relation)['revision'],2)
  self.assertIsNone(KnowledgeReview(self.store).get(f.admin,f.scope,relation)['confidence'])
  self.undo();self.assertEqual(before,self.snapshot())

 def test_later_fact_feedback_prevents_compensation_overwrite(self):
  f=self.f;self.apply();tools,item=self.legacy_fact()
  tools.feedback(f.admin,f.scope,instance_id='merge-import',fact_id=7,action='helpful',expected_revisions=item['native_revisions'],expected_fact_revision=item['fact_revision'],operation_id='later-fact-feedback')
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())

 def notification_bridge(self):
  from seraph_platform.legacy_http import LegacyHTTP
  from seraph_platform.service import Credential
  credential=Credential(digest('synthetic-notification-digest'),self.f.admin.principal_id,frozenset({self.f.scope}),self.store.clock()+1000)
  bridge=LegacyHTTP(self.store,[credential],[{'credential_sha256':credential.digest,'scope_id':self.f.scope,'instance_id':'merge-import'}])
  return bridge,credential

 def test_legacy_notification_history_survives_merge_and_undo_without_entity_binding(self):
  bridge,credential=self.notification_bridge();payload={'note_id':'host-note','title':'Synthetic title','content':'Synthetic note notification','tags':'synthetic'}
  received=bridge.ingest(credential,payload,idempotency_key='before-merge-notification');self.assertFalse(received['processed'])
  self.plan=self.preview();before=self.snapshot();self.apply();self.assertEqual(before,self.snapshot())
  self.assertEqual(received,bridge.ingest(credential,payload,idempotency_key='before-merge-notification'));self.assertEqual(before,self.snapshot())
  self.assertEqual(self.access.note_targets(self.f.admin,self.f.scope,instance_id='merge-import',note_id='host-note')['entity_ids'],[self.ids[0]])
  self.undo();self.assertEqual(before,self.snapshot())

 def test_new_legacy_notification_does_not_change_graph_and_fences_old_compensation(self):
  bridge,credential=self.notification_bridge();self.apply()
  before={table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)] for table in ('entities','assertions','assertion_revisions','trilium_bindings')}
  result=bridge.ingest(credential,{'note_id':'unseen-note','content':'Synthetic incoming note after identity correction'})
  self.assertTrue(result['accepted']);self.assertFalse(result['processed'])
  for table,rows in before.items():self.assertEqual(rows,[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)])
  snapshot=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(snapshot,self.snapshot())

 def test_legacy_notification_retains_quarantined_parent_after_merge(self):
  from seraph_platform.migration_quarantine import MigrationQuarantine
  report,_=self.note_review();f=self.f
  MigrationQuarantine(self.store).apply(f.admin,self.batch,report,reviewer='Synthetic reviewer',reason='Synthetic unresolved parent',evidence_ref='synthetic://review',operation_id='hold-notification-parent')
  bridge,credential=self.notification_bridge();bridge.ingest(credential,{'note_id':'host-note','content':'Synthetic inherited quarantine'})
  self.plan=self.preview();before=self.snapshot();self.apply();self.assertEqual(before,self.snapshot())
  state=bridge.status(credential)
  self.assertEqual(state['blocked'],{'SOURCE_REVIEW_REQUIRED':1});self.assertEqual(state['queue'],{'pending':1})
  self.undo();self.assertEqual(before,self.snapshot());self.assertEqual(bridge.status(credential)['blocked'],{'SOURCE_REVIEW_REQUIRED':1})

 def bind_sync_note(self,index,*,note_id=None):
  from seraph_platform.trilium_mapping import TriliumMapping
  f=self.f;sync=TriliumMapping(self.store);document=sync.snapshot(f.admin,f.scope,self.ids[index])['document']
  mapped=sync.bind(f.admin,f.scope,instance_id='merge-import',entity_id=self.ids[index],note_id=note_id or ('host-note' if index==0 else 'zz-target-note'),note_document=document,manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='bind-note-'+str(index))
  return sync,document,mapped['mapping_id']

 def test_target_only_note_is_fenced_even_though_its_own_id_did_not_redirect(self):
  f=self.f;sync,document,mapping=self.bind_sync_note(1)
  prepared=sync.prepare(f.admin,f.scope,mapping_id=mapping,expected_revision=1,note_document=document,manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='prepare-target')
  self.plan=self.preview();before=self.snapshot();self.apply();self.assertEqual(before,self.snapshot())
  current=sync.get(f.admin,f.scope,mapping_id=mapping)
  self.assertFalse(current['entity_resolution']['redirected']);self.assertTrue(current['sync_write_blocked']);self.assertEqual(current['identity_component_size'],2)
  self.assertTrue(sync.snapshot(f.admin,f.scope,self.ids[1])['sync_write_blocked'])
  with self.assertRaises(PlatformError) as error:sync.prepare(f.admin,f.scope,mapping_id=mapping,expected_revision=1,note_document=document,manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='prepare-target-after-merge')
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
  self.undo();self.assertNotIn('sync_write_blocked',sync.get(f.admin,f.scope,mapping_id=mapping))
  with self.assertRaises(PlatformError) as error:sync.acknowledge(f.admin,f.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='ack-target-after-undo')
  self.assertEqual(error.exception.code,'TRILIUM_PLAN_STALE')

 def test_two_notes_in_one_instance_require_explicit_reconciliation(self):
  self.bind_sync_note(0);self.bind_sync_note(1);self.plan=self.preview()
  self.assertIn('TRILIUM_MAPPING_CONFLICT',self.plan['blockers']);before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.apply()
  self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())

 def test_private_reference_hashing_uses_internal_budget_not_public_command_limit(self):
  large='{"synthetic_large_metadata":"'+'x'*1100000+'"}'
  self.store.db.execute('UPDATE trilium_notes SET metadata_json=? WHERE note_id=?',(large,'host-note'))
  with self.store.transaction():
   result=import_reference_guard(self.store,self.f.scope)
   self.assertLess(len(str(result)),10000)
   with self.assertRaises(PlatformError) as error:import_reference_guard(self.store,self.f.scope,max_bytes=1000000)
   self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')
