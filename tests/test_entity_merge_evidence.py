"""Real private merge/compensation paths retain original evidence ancestry."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.evidence_inheritance import EvidenceInheritance
from seraph_platform.entity_merge_scope import scope_reference_contract
from seraph_platform.entity_redirects import EntityRedirects
import test_entity_merge_core as fixtures

class MergeEvidenceTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoreMergeTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key=self.h.claim['assertion_id'];self.api=EvidenceInheritance(self.f.store)
  self.roots={r['id'] for r in self.f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=1',(self.key,))}
 def states(self,revision):
  return [self.api.inspect(self.f.admin,self.f.scope,contribution_id=r[0]) for r in self.f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=?',(self.key,revision)).fetchall()]
 def test_merge_and_compensation_flatten_to_original_roots_only(self):
  self.h.apply()
  with self.f.store.transaction(read_only=True):self.assertTrue(scope_reference_contract(self.f.store,self.f.scope)['supported'])
  self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='core-merge',reason='Synthetic correction',operation_id='undo-evidence')
  for version in (2,3):
   states=self.states(version);self.assertEqual(len(states),2)
   self.assertTrue(all(s['derived'] and s['active_under_inheritance_rules'] for s in states))
   self.assertEqual({r for s in states for r in s['roots']},self.roots)
  roots=[tuple(r) for r in self.f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=1',(self.key,))]
  self.assertEqual({r[0] for r in roots},self.roots)
 def test_unknown_original_attribution_is_never_invented_by_identity_migration(self):
  f=self.f
  with f.store.transaction():f.store.db.execute("""INSERT INTO evidence_contributions (id,workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,origin_kind)
   SELECT 'legacy:synthetic-identity-root',workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,'legacy_unknown'
   FROM evidence_contributions WHERE id=?""",(next(iter(self.roots)),))
  self.h.plan=self.h.preview();self.h.apply();states=self.states(2)
  self.assertTrue(any(not s['attribution_known'] and 'legacy:synthetic-identity-root' in s['roots'] for s in states))
 def test_late_redirect_failure_rolls_back_all_registration_receipts_and_rows(self):
  f=self.f
  with patch.object(EntityRedirects,'_append_in_transaction',side_effect=RuntimeError('Synthetic late identity failure')),self.assertRaises(RuntimeError):self.h.apply()
  for table in ('evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals'):self.assertEqual(f.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.key)['revision'],1)
  self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id LIKE 'merge-inheritance:%'").fetchone())
 def test_later_same_source_independent_contribution_requires_reconciliation(self):
  f=self.f;self.h.apply();record=f.store.get_assertion(f.admin,f.scope,self.key)
  f.store.create_assertion(f.admin,f.scope,body=record['body'],source_id=self.h.evidence['source_id'],source_revision=1,operation_id='independent-same-source')
  with self.assertRaises(PlatformError) as error:self.h.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic correction',operation_id='unsafe-undo')
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.key)['revision'],2)
  self.assertIsNone(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='unsafe-undo'").fetchone())
 def test_unproven_inheritance_and_modified_schema_keep_scope_blocked(self):
  f=self.f;self.h.apply();child=f.store.revise_assertion(f.admin,f.scope,self.key,body={'text':'Unreviewed later wording'},source_id=self.h.evidence['source_id'],source_revision=1,expected_revision=2,reason='Synthetic',operation_id='unproven-child')
  contribution=f.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='unproven-child'").fetchone()[0]
  with f.store.transaction():
   f.store.db.execute('INSERT INTO evidence_identity_derivations VALUES (?,?,?,?,?,?,?)',(contribution,f.scope,2,f.admin.principal_id,'unproven-inheritance','Synthetic',f.store.clock()))
   gate=scope_reference_contract(f.store,f.scope)
  self.assertFalse(gate['supported']);self.assertIn('EVIDENCE_IDENTITY_RETENTION_REQUIRED',gate['reason_codes'])
  self.assertFalse(gate['evidence_identity_contract']['complete'])
  f.store.db.execute('DROP TRIGGER evidence_identity_roots_no_delete')
  with f.store.transaction(read_only=True):gate=scope_reference_contract(f.store,f.scope)
  self.assertIn('EVIDENCE_IDENTITY_SCHEMA_UNREVIEWED',gate['evidence_identity_contract']['reason_codes'])
 def test_scope_budget_failure_never_reports_partial_retention_as_complete(self):
  self.h.apply()
  with patch('seraph_platform.evidence_identity_retention.MAX_ROOTS',1),self.f.store.transaction(read_only=True):gate=scope_reference_contract(self.f.store,self.f.scope)
  contract=gate['evidence_identity_contract'];self.assertFalse(contract['supported']);self.assertFalse(contract['complete']);self.assertIsNone(contract['validated_derivations'])
  self.assertIn('EVIDENCE_INHERITANCE_LIMIT',contract['reason_codes'])
 def test_old_receipt_without_inheritance_guards_cannot_authorize_compensation(self):
  f=self.f;receipt=self.h.apply()
  for item in receipt['migrated_assertions']:
   item.pop('evidence_inheritance_operation_id');item.pop('inherited_contributions_digest')
  # Construct a synthetic historical-shaped native receipt; existing
  # operation history is immutable and must never be rewritten.
  with f.store.transaction():f.store._command(f.admin,f.scope,'admin','synthetic-legacy-core-receipt','entity.core_reference_migration',receipt['request'],lambda:receipt)
  with self.assertRaises(PlatformError) as error:self.h.api._compensate_local(f.admin,f.scope,original_operation_id='synthetic-legacy-core-receipt',reason='Synthetic legacy receipt',operation_id='unsafe-legacy-undo')
  self.assertEqual(error.exception.code,'COMPENSATION_UNSUPPORTED');self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.key)['revision'],2)
