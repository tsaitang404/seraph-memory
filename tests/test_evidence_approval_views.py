"""Native approval recovery is indexed, read-only and cannot refresh stale authority."""
import unittest,sqlite3
from contextlib import closing
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_approval_views import EvidenceApprovalViews,LOOKUP_SQL
from seraph_platform.tool_outputs import validate
from test_schema_fixture import without_evidence_approval_lookup
import test_evidence_review_commands as fixtures
class ApprovalViewsTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ReviewCommandsTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.approve();self.store=self.h.store;self.api=EvidenceApprovalViews(self.store);self.args=dict(extension_id=self.h.key,approval_principal_id=self.h.admin.principal_id,approval_operation_id=self.h.approve()['approval_operation_id'])
 def get(self):return self.api.get(self.h.admin,self.h.scope,**self.args)
 def test_reopen_discovers_original_approval_and_read_only_current_continuation(self):
  before=list(self.store.db.iterdump());page=self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key);self.assertEqual(len(page['items']),1);self.assertEqual(page['items'][0]['approval_operation_id'],self.args['approval_operation_id']);validate('evidence_review_approval_list',page,arguments=dict(scope_id=self.h.scope,extension_id=self.h.key));v=self.get();validate('evidence_review_approval_get',v,arguments=dict(scope_id=self.h.scope,**self.args));self.assertTrue(v['eligible_for_apply']);self.assertEqual(before,list(self.store.db.iterdump()))
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(v,EvidenceApprovalViews(other).get(self.h.admin,self.h.scope,**self.args))
 def test_cursor_pages_are_exact_and_wrong_extension_never_rebinds_approval(self):
  self.h.approve(operation_id='second-public-approval');page=self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key,limit=1);self.assertTrue(page['has_more']);cursor=page['next_after'];last=self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key,limit=1,after_principal_id=cursor['approval_principal_id'],after_operation_id=cursor['approval_operation_id']);self.assertFalse(last['has_more']);self.assertNotEqual(page['items'],last['items'])
  with self.assertRaises(PlatformError):self.api.get(self.h.admin,self.h.scope,**(self.args|dict(extension_id='unrelated')))
  with self.assertRaises(PlatformError):self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key,after_principal_id='alone')
 def test_applied_support_is_currently_active_and_old_approval_not_reusable(self):
  from seraph_platform.coalescence_extension_apply import ExtensionApply
  ExtensionApply(self.store).apply(self.h.admin,self.h.scope,approval_principal_id=self.args['approval_principal_id'],approval_operation_id=self.args['approval_operation_id'],reason='Synthetic append',operation_id='recovery-append',confirm_apply=True);value=self.get();self.assertTrue(value['source_support_active']);self.assertFalse(value['eligible_for_apply']);self.assertFalse(value['inputs_current'])
 def test_lookup_uses_partial_native_index_and_ignores_unrelated_receipts(self):
  plan=' '.join(str(tuple(r)) for r in self.store.db.execute('EXPLAIN QUERY PLAN '+LOOKUP_SQL,('workspace',self.h.scope,self.h.key,'','',26)));self.assertIn('coalescence_extension_approval_receipts',plan);self.assertNotIn('SCAN operations',plan)
  before=self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key)
  with self.store.transaction():self.store.db.executemany('INSERT INTO operations(workspace_id,principal_id,operation_id,input_digest,result_json,created_at) VALUES (?,?,?,?,?,?)',[(self.store.db.execute('SELECT workspace_id FROM principals WHERE id=?',(self.h.admin.principal_id,)).fetchone()[0],self.h.admin.principal_id,'unrelated-'+str(i),'0'*64,'{}',0.) for i in range(10000)])
  self.assertEqual(before,self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key))
 def test_nonempty_predecessor_upgrades_exactly_and_wrong_index_is_not_repaired(self):
  path=self.store.path.parent/'pre92.db'
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);without_evidence_approval_lookup(db);db.execute("UPDATE platform_meta SET value='91' WHERE key='schema_version'");db.commit()
  with closing(PlatformStore(path,clock=self.store.clock)) as other:self.assertEqual(self.get(),EvidenceApprovalViews(other).get(self.h.admin,self.h.scope,**self.args))
  with closing(sqlite3.connect(path)) as db:db.execute('DROP INDEX coalescence_extension_approval_receipts');db.execute('CREATE INDEX coalescence_extension_approval_receipts ON operations(workspace_id)');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))

 def test_source_stop_redacts_recovery_and_never_reauthorizes(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  sid=self.h.prepared['source_id'];requests=ForgettingRequests(self.store);review=requests.plans.preview(self.h.admin,self.h.scope,source_id=sid);request=requests.record(self.h.admin,self.h.scope,review=review,reason='Synthetic recovery stop',operation_id='recovery-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.h.admin,self.h.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic source stopped',operation_id='recovery-source-stop',confirm_local_stop=True)
  value=self.get();self.assertTrue(value['content_suppressed']);self.assertIsNone(value['approval_digest']);self.assertFalse(value['eligible_for_apply']);self.assertNotIn('reason',value);self.assertEqual(len(self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key)['items']),1)
 def test_revoked_original_approver_disables_current_recovery(self):
  self.store.set_grants(self.h.admin,self.h.agent.principal_id,self.h.scope,['read','write','accept']);approval=self.h.api.approve(self.h.agent,self.h.scope,**(self.h.args|dict(operation_id='other-approved')));self.args.update(approval_principal_id=approval['approval_principal_id'],approval_operation_id=approval['approval_operation_id']);self.assertTrue(self.get()['issuer_authority_current']);self.store.set_grants(self.h.admin,self.h.agent.principal_id,self.h.scope,['read','write']);self.assertFalse(self.get()['issuer_authority_current']);self.assertFalse(self.get()['eligible_for_apply'])
 def test_actual_read_only_mcp_exposes_exact_recovery_without_new_approval(self):
  self.agent_permissions=frozenset({'read'})
  # Reuse the existing real MCP fixture with this test's actual actors.
  self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope
  with fixtures.ReviewCommandsTests.wire(self) as call:
   before=list(self.store.db.iterdump());page=call('evidence_review_approval_list',dict(extension_id=self.h.key),agent=True);self.assertEqual(len(page['items']),1);value=call('evidence_review_approval_get',self.args,agent=True);self.assertFalse(value['actual_adoption_administrator']);self.assertFalse(value['eligible_for_apply']);self.assertEqual(before,list(self.store.db.iterdump()))
 def test_late_upgrade_failure_restores_nonempty_predecessor_and_can_retry(self):
  from pathlib import Path
  from unittest.mock import patch
  path=self.store.path.parent/'rollback92.db'
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);without_evidence_approval_lookup(db);db.execute("UPDATE platform_meta SET value='91' WHERE key='schema_version'");db.commit();before=list(db.iterdump())
  read=Path.read_text
  def broken(p,*args,**kwargs):return read(p,*args,**kwargs)+'\nCREATE TABLE incomplete(' if p.name=='migration_v92.sql' else read(p,*args,**kwargs)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path,clock=self.store.clock)) as other:self.assertEqual(self.get(),EvidenceApprovalViews(other).get(self.h.admin,self.h.scope,**self.args))
 def test_missing_discovery_index_fails_without_broad_fallback(self):
  with self.store.transaction():self.store.db.execute('DROP INDEX coalescence_extension_approval_receipts')
  with self.assertRaises(PlatformError):self.api.list(self.h.agent,self.h.scope,extension_id=self.h.key)
