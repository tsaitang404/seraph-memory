"""Retained multi-note singleton mappings need a decision before any sync."""
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_identity import identity_status,writable_identity
from seraph_platform.trilium_identity_review import TriliumIdentityReview
from seraph_platform.trilium_note_selection_storage import NoteSelections
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
from seraph_platform.trust import EvidenceTrust
from seraph_platform.plugins import PluginRegistry
from seraph_platform.config_sync import ConfigDocuments
import test_platform_core as fixtures


class MappingIdentityFenceTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.PlatformCase();f.setUp();self.addCleanup(f.doCleanups)
  self.store=f.store;self.session=f.admin;self.scope=f.scope
  self.batch=OfflineImporter(self.store).import_data(self.session,self.scope,instance_id='singleton',data={
   'facts':[],
   'entities':[{'entity_id':1,'name':'Synthetic singleton host','entity_type':'host'}],
   'notes':[{'noteId':note,'title':note,'type':'text','content':'Synthetic retained manual text',
     'attributes':[{'type':'label','name':'entityId','value':'1'}]} for note in ('first-note','second-note')]})['batch_id']
  self.entity=LegacyAccess(self.store).resolve(self.session,self.scope,instance_id='singleton',kind='entity',legacy_id='1')['targets'][0]['id']
  key=self.store.db.execute('SELECT namespace,external_key FROM entity_keys WHERE entity_id=?',(self.entity,)).fetchone()
  EvidenceTrust(self.store).identity_attest(self.session,self.scope,self.entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace=key[0],external_key=key[1],reason='Synthetic exact identity',operation_id='identity')
  self.sync=TriliumMapping(self.store);self.document=self.sync.snapshot(self.session,self.scope,self.entity)['document']
  self.mapping=self.sync.bind(self.session,self.scope,instance_id='singleton',entity_id=self.entity,note_id='first-note',note_document=self.document,manual_html='<p>Retained</p>',remote_revision='blob-1',operation_id='bind')['mapping_id']
  self.old=self.sync.prepare(self.session,self.scope,mapping_id=self.mapping,expected_revision=1,note_document=self.document,manual_html='<p>Retained</p>',remote_revision='blob-1',operation_id='old-plan')
  self.peer='synthetic-retained-second-mapping'
 def retain_second(self):
  # Construct the schema-supported post-reconciliation state directly. Ordinary
  # bind must continue refusing a second mapping; this is not an import API.
  with self.store.transaction():
   self.store.db.execute('INSERT INTO trilium_sync_maps VALUES (?,?,?,?,?,?,1)',(self.peer,self.scope,self.batch,'singleton',self.entity,'second-note'))
   baseline=list(self.store.db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=?',(self.mapping,)).fetchone());baseline[0]=self.peer;baseline[-2]='synthetic-retained-baseline'
   self.store.db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',baseline)
 def blocked(self,call):
  with self.assertRaises(PlatformError) as error:call()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED')
 def test_knowledge_and_profile_note_roles_cannot_cross_bind(self):
  # A knowledge mapping cannot be claimed by an instance-private profile file.
  home=self.f.path.parent/'hermes-profile';home.mkdir(mode=0o700)
  PluginRegistry(self.store).configure(self.session,self.scope,plugin_id='hermes',enabled=True,
   grants=['files.read'],config={'home':str(home),'profile_id':'fixture'},expected_revision=0,
   reason='Synthetic profile',operation_id='profile-plugin')
  PluginRegistry(self.store).configure(self.session,self.scope,plugin_id='trilium',enabled=True,
   grants=['notes.read'],config={'instance_id':'singleton','endpoint':'http://127.0.0.1:9/custom/seraph-memory','credential_ref':'secret://synthetic'},
   expected_revision=0,reason='Synthetic note access',operation_id='trilium-plugin')
  with self.store.transaction():
   self.store.db.execute('INSERT INTO trilium_notes VALUES (?,?,?,NULL,?)',(self.batch,'firstnote',self.scope,'{}'))
   self.store.db.execute('INSERT INTO trilium_sync_maps VALUES (?,?,?,?,?,?,1)',('synthetic-profile-role',self.scope,self.batch,'other',self.entity,'firstnote'))
  with self.assertRaises(PlatformError) as error:
   ConfigDocuments(self.store).bind(self.session,self.scope,profile_id='fixture',relative_path='SOUL.md',
    note_id='firstnote',local_content='profile',remote_content='profile',remote_blob_id='blob',
    reason='Synthetic role conflict',operation_id='profile-note-conflict')
  self.assertEqual(error.exception.code,'TRILIUM_NOTE_ROLE_CONFLICT')

  # The reverse direction is fenced as well, even if the row was created by
  # an older profile binding path.
  source=self.store.record_source(self.session,self.scope,system='agent.config/1',external_id='synthetic-profile-note',
   content='profile',operation_id='synthetic-profile-source')
  with self.store.transaction():
   self.store.db.execute('INSERT INTO plugin_documents (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id) VALUES (?,?,?,?,?,?,?,?,?,?)',
    ('synthetic-profile-document',self.scope,'hermes','fixture','SOUL.md','second-note',source['source_id'],1,None,'hermes-a'))
  with self.assertRaises(PlatformError) as error:
   self.sync.bind(self.session,self.scope,instance_id='singleton',entity_id=self.entity,note_id='second-note',
    note_document=self.document,manual_html='<p>Retained</p>',remote_revision='blob-1',operation_id='knowledge-note-conflict')
  self.assertEqual(error.exception.code,'TRILIUM_NOTE_ROLE_CONFLICT')

 def test_singleton_competition_is_visible_and_blocks_both_notes_after_reopen(self):
  self.retain_second();before=self.store.db.total_changes
  for mapping in (self.mapping,self.peer):
   status=TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=mapping)
   self.assertEqual(status['component_size'],1);self.assertFalse(status['resume_eligible'])
   self.assertIn('MULTIPLE_NOTES_REQUIRE_SELECTION',status['reasons'])
   self.assertTrue(self.sync.get(self.session,self.scope,mapping_id=mapping)['sync_write_blocked'])
  self.assertTrue(self.sync.snapshot(self.session,self.scope,self.entity)['sync_write_blocked'])
  self.assertEqual(before,self.store.db.total_changes)
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as reopened:
   self.assertFalse(TriliumSyncIdentity(reopened).get(self.session,self.scope,mapping_id=self.peer)['resume_eligible'])
  self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_preexisting_plan_and_all_local_sync_mutators_are_fenced(self):
  self.retain_second();before=self.store.db.total_changes
  self.blocked(lambda:self.sync.acknowledge(self.session,self.scope,plan_id=self.old['plan_id'],expected_revision=1,operation_id='old-ack'))
  self.blocked(lambda:self.sync.apply_pull(self.session,self.scope,plan_id=self.old['plan_id'],expected_revision=1,expected_remote_revision='blob-1',reason='Synthetic stale pull',operation_id='old-pull'))
  for mapping in (self.mapping,self.peer):
   self.blocked(lambda:self.sync.prepare(self.session,self.scope,mapping_id=mapping,expected_revision=1,note_document=self.document,manual_html='',remote_revision='blob-1',operation_id='blocked-plan-'+mapping))
  self.assertEqual(self.store.db.total_changes,before)
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM trilium_sync_plans').fetchone()[0],1)
 def test_unknown_or_wrong_mapping_identity_is_not_replaced_by_entity_approval(self):
  with self.store.transaction(read_only=True):
   for scope,key,entity,instance,code in ((self.f.private,self.mapping,self.entity,'singleton','NOT_FOUND'),(self.scope,'missing-mapping',self.entity,'singleton','NOT_FOUND'),(self.scope,self.mapping,self.entity,'other-instance','MAPPING_INTEGRITY'),(self.scope,self.mapping,'other-entity','singleton','MAPPING_INTEGRITY')):
    with self.assertRaises(PlatformError) as error:writable_identity(self.store,scope,entity,instance,session=self.session,mapping_id=key)
    self.assertEqual(error.exception.code,code)
   self.assertFalse(identity_status(self.store,self.scope,self.entity,session=self.session,instance='singleton',mapping_id=self.mapping)['blocked'])
 def test_old_push_intent_cannot_observe_or_send_after_a_second_note_is_retained(self):
  from seraph_platform.trilium_connections import TriliumConnections
  from seraph_platform.trilium_intents import TriliumWriteIntents
  from seraph_platform.trilium_delivery import TriliumPushDelivery
  from seraph_platform.trilium_html import compose
  TriliumConnections(self.store).configure(self.session,self.scope,instance_id='singleton',endpoint='http://127.0.0.1:9/custom/seraph-memory',credential_ref='secret://synthetic-singleton',enabled=True,mode='read_write',expected_revision=0,reason='Synthetic loopback configuration',operation_id='configure')
  self.store.revise_entity(self.session,self.scope,self.entity,name='Synthetic corrected host',description='',expected_revision=1,reason='Synthetic edit',operation_id='edit')
  prepared=self.sync.prepare_html(self.session,self.scope,mapping_id=self.mapping,expected_revision=1,raw_content=compose(self.document,manual_html='<p>Retained</p>'),remote_revision='blob-1',operation_id='push-plan')
  intents=TriliumWriteIntents(self.store)
  intent=intents.stage(self.session,self.scope,plan_id=prepared['plan_id'],configuration_revision=1,reason='Synthetic reviewed push',operation_id='stage')
  self.retain_second()
  with patch('seraph_platform.trilium_intents.TriliumConnector',side_effect=AssertionError('Must stop before network')) as connector:
   self.blocked(lambda:intents.confirm(self.session,self.scope,intent_id=intent['intent_id'],operation_id='confirm',resolver=lambda _:self.fail('No credential resolution')))
   delivery=TriliumPushDelivery(self.store,resolver=lambda _:self.fail('No credential resolution'),enabled=True)
   self.blocked(lambda:delivery.send(self.session,self.scope,intent_id=intent['intent_id'],operation_id='send'))
   self.assertEqual(connector.call_count,0)
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM trilium_push_attempts').fetchone()[0],0)
  self.assertEqual(self.store.db.execute('SELECT revision FROM trilium_sync_maps WHERE id=?',(self.mapping,)).fetchone()[0],1)
 def test_complete_mapping_budget_rejects_without_a_partial_admission(self):
  with self.store.transaction():
   for index in range(128):
    note='synthetic-extra-note-'+str(index)
    self.store.db.execute('INSERT INTO trilium_notes VALUES (?,?,?,NULL,?)',(self.batch,note,self.scope,'{}'))
    self.store.db.execute('INSERT INTO trilium_sync_maps VALUES (?,?,?,?,?,?,1)',('synthetic-extra-'+str(index),self.scope,self.batch,'singleton',self.entity,note))
  before=self.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.sync.snapshot(self.session,self.scope,self.entity)
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_LIMIT');self.assertEqual(before,self.store.db.total_changes)
 def test_singleton_competition_can_be_reviewed_without_automatic_selection(self):
  self.retain_second();plan=TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=1,preferred_mapping_id=self.peer)
  self.assertEqual(plan['blockers'],['MULTIPLE_NOTES_REQUIRE_SELECTION']);self.assertFalse(plan['execution_available'])
  source=self.store.record_source(self.session,self.scope,system='manual',external_id='choice-evidence',content='Synthetic explicit primary selection',operation_id='choice-evidence')
  EvidenceTrust(self.store).source_attest(self.session,self.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://singleton',reason='Synthetic decision evidence',operation_id='choice-evidence-reviewed')
  # Recording evidence changes the preview watermark; require the fresh plan.
  plan=TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=1,preferred_mapping_id=self.peer)
  receipt=NoteSelections(self.store)._record_local(self.session,self.scope,mapping_id=self.mapping,expected_revision=1,preferred_mapping_id=self.peer,preview_digest=plan['plan_digest'],expected_selection_revision=0,decision_source_id=source['source_id'],decision_source_revision=1,reason='Synthetic primary decision',operation_id='select',confirm_selection=True)
  self.assertTrue(receipt['choice_saved']);self.assertFalse(receipt['synchronization_resumed'])
  for mapping in (self.mapping,self.peer):self.assertFalse(TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=mapping)['resume_eligible'])
