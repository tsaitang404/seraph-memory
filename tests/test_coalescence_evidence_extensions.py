"""Repeated sources persist on one canonical ID without inflating trusted support."""
import sqlite3,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.coalescence_evidence_extensions import CoalescenceEvidenceExtensions
from seraph_platform.coalescence_routing import CoalescenceRouting
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
import test_coalescence_ingestion_plan as fixtures

class PendingExtensionsTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.IngestionPlanTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.api=CoalescenceEvidenceExtensions(self.store);self.body=self.h.args['body'];self.target=self.h.target;self.alias=next(m['assertion_id'] for m in self.h.adoption['members'] if m['assertion_id']!=self.target);self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write']);self.sources=[]
  for i in range(2):self.sources.append(self.store.record_source(self.admin,self.scope,system='synthetic.pending-evidence',external_id=str(i),content='Synthetic new support '+str(i),operation_id='pending-source-'+str(i))['source_id'])
 def args(self,i=0):return dict(body=self.body,source_id=self.sources[i],source_revision=1,reason='Synthetic pending evidence only',operation_id='pending-extension-'+str(i))
 def record(self,i=0,**changes):return self.api.record(self.agent,self.scope,**(self.args(i)|changes))
 def snapshot(self):return list(self.store.db.iterdump())
 def rows(self,table):return [tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)]
 def test_continuous_new_sources_share_existing_knowledge_and_leave_valid_route_and_scores(self):
  tables=('assertions','assertion_revisions','assertion_keys','assertion_evidence','evidence_contributions','acceptances','acceptance_history','review_revisions','review_heads','coalescence_adoptions','coalescence_adoption_members');before={t:self.rows(t) for t in tables}
  with request_authority([self.scope],['read','write']):first=self.record();second=self.record(1)
  self.assertNotEqual(first['extension_id'],second['extension_id']);self.assertEqual(first['assertion_id'],self.target);self.assertEqual(second['assertion_id'],self.target);self.assertTrue(first['review_required']);self.assertFalse(first['evidence_appended']);self.assertFalse(first['independent_support_created'])
  for table,rows in before.items():self.assertEqual(rows,self.rows(table))
  self.assertTrue(CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=self.alias)['routing_verified']);self.assertEqual(len(self.rows('coalescence_evidence_extensions')),2)
 def test_same_operation_and_new_operation_duplicates_reuse_one_pending_entry(self):
  first=self.record();before=self.snapshot();self.assertEqual(first,self.record());self.assertEqual(before,self.snapshot());self.assertEqual(first,self.record(operation_id='same-source-new-operation'));self.assertEqual(len(self.rows('coalescence_evidence_extensions')),1)
 def test_other_reviewed_text_variant_of_same_source_reuses_original_entry(self):
  first=self.record();old=self.store.get_assertion(self.agent,self.scope,self.alias)['body'];value=self.record(body=old,operation_id='pending-known-alias-variant');self.assertEqual(value,first);self.assertEqual(len(self.rows('coalescence_evidence_extensions')),1)
 def test_pending_record_and_original_receipt_survive_reopen_without_acceptance(self):
  first=self.record();before=self.snapshot()
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:
   value=CoalescenceEvidenceExtensions(other).get(self.agent,self.scope,extension_id=first['extension_id']);self.assertEqual(value['extension'],first);self.assertFalse(value['accepted_support']);self.assertFalse(value['routing_inputs_rechecked'])
  self.assertEqual(before,self.snapshot())
 def test_failure_after_insert_rolls_back_entry_receipt_and_tracking(self):
  before=self.snapshot()
  with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic pending extension final event failure')),self.assertRaises(RuntimeError):self.record()
  self.assertEqual(before,self.snapshot());self.assertEqual(self.record()['state'],'pending')
 def test_pending_entries_are_immutable_including_replace(self):
  self.record()
  for sql in ('UPDATE coalescence_evidence_extensions SET reason=reason','DELETE FROM coalescence_evidence_extensions','INSERT OR REPLACE INTO coalescence_evidence_extensions SELECT * FROM coalescence_evidence_extensions'):
   before=self.snapshot()
   with self.store.transaction(),self.assertRaises(sqlite3.IntegrityError):self.store.db.execute(sql)
   self.assertEqual(before,self.snapshot())
 def test_unreviewed_meaning_or_paused_adoption_cannot_record_new_pending_entry(self):
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.record(body=dict(self.body,text='Synthetic unseen contradiction'))
  self.assertEqual(before,self.snapshot());CoalescenceAdoptionStates(self.store).set(self.admin,self.scope,adoption_id=self.h.adoption['id'],expected_revision=0,state='paused',reason='Synthetic hold',operation_id='pending-adoption-pause',confirm_state=True);before=self.snapshot()
  with self.assertRaises(PlatformError):self.record()
  self.assertEqual(before,self.snapshot())
 def test_read_only_caller_cannot_record_and_replay_checks_current_write_authority(self):
  before=self.snapshot()
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.record()
  self.assertEqual(before,self.snapshot());self.record();before=self.snapshot()
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.record()
  self.assertEqual(before,self.snapshot())

 def test_two_agents_reuse_one_pending_source_and_preserve_original_creator(self):
  from seraph_platform import Session
  first=self.record();other=Session(self.store.provision_principal(self.admin,'Synthetic second extension producer'));self.store.set_grants(self.admin,other.principal_id,self.scope,['read','write']);value=self.api.record(other,self.scope,**(self.args()|dict(operation_id='other-agent-same-extension')));self.assertEqual(value,first);self.assertEqual(value['creation_principal_id'],self.agent.principal_id);self.assertEqual(len(self.rows('coalescence_evidence_extensions')),1)
 def test_local_source_stop_redacts_pending_request_and_blocks_new_proposals(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  first=self.record();requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=self.sources[0]);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic extension source stop intent',operation_id='extension-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic local extension source stop',operation_id='extension-source-local-stop',confirm_local_stop=True)
  before=self.snapshot();value=self.api.get(self.agent,self.scope,extension_id=first['extension_id']);self.assertTrue(value['content_suppressed']);self.assertEqual(value['extension']['original_request']['body']['text'],'[来源已停止使用]');self.assertEqual(before,self.snapshot())
  with self.assertRaises(PlatformError) as caught:self.record(operation_id='stopped-source-new-proposal')
  self.assertEqual(caught.exception.code,'SOURCE_USE_BLOCKED');self.assertEqual(before,self.snapshot())
 def test_pending_source_version_remains_auditable_when_head_changes(self):
  first=self.record();self.store.record_source(self.admin,self.scope,system='synthetic.pending-evidence',external_id='0',content='Synthetic revised source',expected_revision=1,operation_id='pending-source-new-version');before=self.snapshot();value=self.api.get(self.agent,self.scope,extension_id=first['extension_id']);self.assertFalse(value['source_current']);self.assertFalse(value['accepted_support']);self.assertEqual(value['extension']['source_revision'],1);self.assertEqual(before,self.snapshot())

 def test_bounded_pending_list_reads_each_native_entry_without_exposing_request_bodies(self):
  expected={self.record()['extension_id'],self.record(1)['extension_id']};before=self.snapshot();first=self.api.list(self.agent,self.scope,limit=1);self.assertTrue(first['has_more']);second=self.api.list(self.agent,self.scope,limit=1,after_id=first['next_after']);self.assertFalse(second['has_more']);self.assertIsNone(second['next_after']);self.assertEqual({r['extension_id'] for r in first['items']+second['items']},expected)
  for row in first['items']+second['items']:self.assertFalse(row['accepted_support']);self.assertNotIn('original_request',row)
  self.assertEqual(before,self.snapshot())
 def test_listing_rejects_unbounded_or_inexact_pagination_without_mutation(self):
  self.record();before=self.snapshot()
  for args in (dict(limit=True),dict(limit=101),dict(after_id=' malformed-cursor')):
   with self.assertRaises(PlatformError):self.api.list(self.agent,self.scope,**args)
  self.assertEqual(before,self.snapshot())

 def test_stopped_declared_ancestor_is_not_a_backdoor_to_pending_request_content(self):
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  EvidenceTrust(self.store).source_attest(self.admin,self.scope,self.sources[0],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.pending-derived',origin_ref='fixture://pending-child',parents=[dict(source_id=self.sources[1],source_revision=1)],reason='Synthetic declared pending source parent',operation_id='pending-source-parent-attestation');first=self.record();requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=self.sources[1]);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic parent source stop',operation_id='pending-parent-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic local parent stop',operation_id='pending-parent-source-stop',confirm_local_stop=True)
  before=self.snapshot();value=self.api.get(self.agent,self.scope,extension_id=first['extension_id']);self.assertTrue(value['content_suppressed']);self.assertFalse(value['source_lineage_usable']);self.assertEqual(value['extension']['original_request']['body']['text'],'[来源已停止使用]');self.assertEqual(before,self.snapshot())
  with self.assertRaises(PlatformError):self.record(operation_id='stopped-parent-new-proposal')
  self.assertEqual(before,self.snapshot())
