"""Promotion configuration is retained, never rewritten by identity operations."""
import json,unittest
from unittest.mock import patch
import test_entity_merge_commands as fixtures
from seraph_platform import PlatformError
from seraph_platform.promotion import Promotion,DEFAULTS
from seraph_platform.promotion_policy_retention import inspect,TABLES
from seraph_platform.entity_redirects import EntityRedirects


class PromotionRetentionTests(unittest.TestCase):
 def setUp(self):
  self.c=fixtures.PublicMergeTests();self.c.setUp();self.addCleanup(self.c.doCleanups);self.store=self.c.store;self.f=self.c.f
 def configure(self,revision=0,**changes):
  return Promotion(self.store).policy_configure(self.f.admin,self.f.scope,values=dict(DEFAULTS,**changes),expected_revision=revision,reason='Synthetic retained policy configuration',operation_id='retention-policy-'+str(revision))
 def inspect(self):
  with self.store.transaction(read_only=True):return inspect(self.store,self.f.scope)
 def rows(self):return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t+' WHERE scope_id=? ORDER BY rowid',(self.f.scope,))] for t in TABLES}
 def invalid(self,raw):
  self.store.db.execute('INSERT INTO promotion_policy_revisions VALUES (?,?,?,?,?,?,?)',(self.f.scope,1,raw,self.f.admin.principal_id,'invalid-policy','Synthetic invalid policy',self.store.clock()))
  self.store.db.execute('INSERT INTO promotion_policy_heads VALUES (?,?)',(self.f.scope,1))

 def test_empty_contract_is_read_only_and_explicitly_supported(self):
  before=list(self.store.db.iterdump());value=self.inspect();self.assertTrue(value['supported']);self.assertEqual(value,self.inspect());self.assertEqual(before,list(self.store.db.iterdump()))

 def test_empty_policy_scope_retains_legacy_scope_fingerprint(self):
  from seraph_platform.core import digest
  from seraph_platform.entity_merge_core import SAFE_SCOPE_TABLES
  self.assertEqual(self.c.preview()['scope_reference_contract']['policy_fingerprint'],digest(sorted(SAFE_SCOPE_TABLES)))
  self.configure();self.c.drain();self.assertNotEqual(self.c.preview()['scope_reference_contract']['policy_fingerprint'],digest(sorted(SAFE_SCOPE_TABLES)))

 def test_complete_policy_history_is_retained_by_native_merge_and_compensation(self):
  self.configure();self.c.drain();self.configure(1,enabled=False);self.c.drain();before=self.rows();plan=self.c.preview();self.assertTrue(plan['execution_available']);self.assertNotIn('promotion_policy_heads',plan['scope_reference_contract']['unreviewed_tables'])
  self.c.apply(plan_digest=plan['plan_digest']);self.assertEqual(before,self.rows());self.c.drain();self.c.compensate();self.assertEqual(before,self.rows());self.assertEqual(len(before['promotion_policy_revisions']),2)

 def test_policy_change_after_preview_invalidates_the_original_plan(self):
  p=self.c.preview();self.configure();self.c.drain();before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.c.apply(plan_digest=p['plan_digest'])
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_extra_policy_column_is_not_silently_retained(self):
  self.configure();self.c.drain();self.store.db.execute('ALTER TABLE promotion_policy_revisions ADD COLUMN entity_id TEXT')
  self.assertFalse(self.inspect()['supported']);plan=self.c.preview();self.assertIn('promotion_policy_revisions',plan['scope_reference_contract']['unreviewed_tables']);self.assertFalse(plan['execution_available'])

 def test_split_foreign_keys_cannot_impersonate_the_reviewed_composite_reference(self):
  self.store.db.execute('DROP TABLE promotion_policy_heads')
  self.store.db.execute('CREATE TABLE promotion_policy_heads(scope_id TEXT PRIMARY KEY REFERENCES scopes(id),revision INTEGER NOT NULL,FOREIGN KEY(scope_id) REFERENCES promotion_policy_revisions(scope_id),FOREIGN KEY(revision) REFERENCES promotion_policy_revisions(revision))')
  self.assertFalse(self.inspect()['supported'])

 def test_binary_json_is_not_native_text_policy_history(self):
  self.invalid(json.dumps(DEFAULTS).encode());self.assertFalse(self.inspect()['supported'])

 def test_duplicate_json_keys_are_not_a_closed_policy(self):
  self.invalid('{"enabled":true,"enabled":false,"min_confidence":0.95,"min_independent_sources":2,"require_structured":true}');self.assertFalse(self.inspect()['supported'])

 def test_entity_reference_field_in_policy_json_is_not_whitelisted(self):
  self.invalid(json.dumps(dict(DEFAULTS,entity_id=self.c.h.ids[0])));self.assertFalse(self.inspect()['supported']);self.assertIn('SCOPED_DATA_CONTRACT_UNREVIEWED',self.c.preview()['scope_reference_contract']['reason_codes'])

 def test_boolean_confidence_is_not_a_valid_numeric_threshold(self):
  self.invalid(json.dumps(dict(DEFAULTS,min_confidence=True)));self.assertFalse(self.inspect()['supported'])

 def test_extreme_integer_confidence_is_rejected_without_float_overflow(self):
  self.invalid(json.dumps(dict(DEFAULTS,min_confidence=10**1000)));self.assertFalse(self.inspect()['supported'])

 def test_missing_immutable_trigger_disables_the_contract(self):
  self.store.db.execute('DROP TRIGGER promotion_policy_no_update');self.assertFalse(self.inspect()['supported']);self.assertFalse(self.c.preview()['scope_reference_contract']['supported'])

 def test_head_cannot_hide_later_historical_revisions(self):
  self.configure();self.c.drain();self.configure(1,enabled=False);self.c.drain();self.store.db.execute('UPDATE promotion_policy_heads SET revision=1 WHERE scope_id=?',(self.f.scope,));self.assertFalse(self.inspect()['supported'])

 def test_oversized_values_are_rejected_before_parsing_json(self):
  self.invalid('x'*5000)
  with patch('seraph_platform.promotion_policy_retention.strict_json',side_effect=AssertionError('Must reject byte size first')):self.assertFalse(self.inspect()['supported'])

 def test_history_row_budget_does_not_degrade_to_an_empty_contract(self):
  rows=[(self.f.scope,n,json.dumps(DEFAULTS),self.f.admin.principal_id,'bounded-policy-'+str(n),'Synthetic bounded policy',self.store.clock()) for n in range(1,1002)];self.store.db.executemany('INSERT INTO promotion_policy_revisions VALUES (?,?,?,?,?,?,?)',rows);self.store.db.execute('INSERT INTO promotion_policy_heads VALUES (?,?)',(self.f.scope,1001))
  with self.assertRaises(PlatformError) as caught:self.inspect()
  self.assertEqual(caught.exception.code,'MERGE_PREVIEW_LIMIT')

 def test_compensation_retains_a_legitimate_later_policy_instead_of_rewinding_it(self):
  self.configure();self.c.drain();self.c.apply();self.c.drain();self.configure(1,enabled=False);self.c.drain();current=self.rows();self.c.compensate();self.assertEqual(current,self.rows());self.assertEqual(Promotion(self.store).policy_get(self.f.admin,self.f.scope)['revision'],2)

 def test_other_scope_invalid_policy_is_not_read_or_disclosed(self):
  other=self.store.create_scope(self.f.admin,'Synthetic other policy scope');self.store.db.execute('INSERT INTO promotion_policy_revisions VALUES (?,?,?,?,?,?,?)',(other,1,'SYNTHETIC_PRIVATE_POLICY',self.f.admin.principal_id,'private-policy','Synthetic private audit reason',self.store.clock()));self.store.db.execute('INSERT INTO promotion_policy_heads VALUES (?,?)',(other,1))
  self.assertTrue(self.inspect()['supported']);plan=self.c.preview();self.assertTrue(plan['scope_reference_contract']['supported']);self.assertNotIn('SYNTHETIC_PRIVATE_POLICY',json.dumps(plan));self.assertNotIn(other,json.dumps(plan))

 def test_legal_history_within_byte_budget_remains_supported(self):
  rows=[(self.f.scope,n,json.dumps(DEFAULTS),self.f.admin.principal_id,'revision-'+str(n).zfill(4)+'x'*137,'r'*1950,self.store.clock()) for n in range(1,421)]
  self.store.db.executemany('INSERT INTO promotion_policy_revisions VALUES (?,?,?,?,?,?,?)',rows);self.store.db.execute('INSERT INTO promotion_policy_heads VALUES (?,?)',(self.f.scope,420));self.assertTrue(self.inspect()['supported'])

 def test_policy_write_inside_merge_rolls_back_the_entire_operation(self):
  self.configure();self.c.drain();before=list(self.store.db.iterdump());native=EntityRedirects._append_in_transaction
  def inject(api,*a,**kw):
   value=native(api,*a,**kw);self.configure(1,enabled=False);return value
  with patch.object(EntityRedirects,'_append_in_transaction',new=inject),self.assertRaises(PlatformError) as caught:self.c.apply()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_policy_write_inside_compensation_rolls_back_release_and_restore(self):
  self.configure();self.c.drain();self.c.apply();self.c.drain();before=list(self.store.db.iterdump());native=EntityRedirects._append_in_transaction
  def inject(api,*a,**kw):
   value=native(api,*a,**kw);self.configure(1,enabled=False);return value
  with patch.object(EntityRedirects,'_append_in_transaction',new=inject),self.assertRaises(PlatformError) as caught:self.c.compensate()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.store.db.iterdump()))


class SplitPolicyRetentionTests(unittest.TestCase):
 def setUp(self):
  import test_entity_split_commands as split_fixtures
  self.c=split_fixtures.SplitCommandTests();self.c.setUp();self.addCleanup(self.c.doCleanups);self.store=self.c.store;self.f=self.c.f
  self.configure();self.drain();self.c.plan=self.c.preview()
 def configure(self,revision=0):return Promotion(self.store).policy_configure(self.f.admin,self.f.scope,values=dict(DEFAULTS,enabled=False),expected_revision=revision,reason='Synthetic retained split policy',operation_id='split-retention-policy-'+str(revision))
 def drain(self):
  for _ in range(50):
   if Promotion(self.store).run_one(self.f.admin,self.f.scope)['state']=='idle':return
  self.fail('Synthetic split promotion jobs did not drain')
 def rows(self):return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t+' WHERE scope_id=? ORDER BY rowid',(self.f.scope,))] for t in TABLES}
 def test_split_and_undo_preserve_exact_configured_history(self):
  before=self.rows();self.c.apply();self.assertEqual(before,self.rows());self.drain();self.c.undo(self.c.undo_plan());self.assertEqual(before,self.rows())
 def test_policy_injection_during_split_rolls_back_every_candidate(self):
  import seraph_platform.entity_split_core as module
  native=module.revise_candidates;before=list(self.store.db.iterdump())
  def inject(*a,**kw):value=native(*a,**kw);self.configure(1);return value
  with patch.object(module,'revise_candidates',new=inject),self.assertRaises(PlatformError):self.c.apply()
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_policy_injection_during_split_undo_rolls_back_every_restore(self):
  import seraph_platform.entity_split_compensation as module
  self.c.apply();self.drain();plan=self.c.undo_plan();before=list(self.store.db.iterdump());native=module.revise_candidates
  def inject(*a,**kw):value=native(*a,**kw);self.configure(1);return value
  with patch.object(module,'revise_candidates',new=inject),self.assertRaises(PlatformError):self.c.undo(plan)
  self.assertEqual(before,list(self.store.db.iterdump()))


class AliasPolicyRetentionTests(unittest.TestCase):
 def setUp(self):
  import test_alias_partition_compensation as alias_fixtures
  self.c=alias_fixtures.AliasPartitionCompensationTests();self.c.setUp();self.addCleanup(self.c.doCleanups);self.f=self.c.f;self.store=self.f.store
  self.configure();self.c.h.drain()
 def configure(self,revision=0):return Promotion(self.store).policy_configure(self.f.admin,self.f.scope,values=dict(DEFAULTS,enabled=False),expected_revision=revision,reason='Synthetic retained alias policy',operation_id='alias-retention-policy-'+str(revision))
 def rows(self):return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t+' WHERE scope_id=? ORDER BY rowid',(self.f.scope,))] for t in TABLES}
 def test_alias_release_and_restore_preserve_policy_rows(self):
  before=self.rows();self.c.release();self.assertEqual(before,self.rows());self.c.undo();self.assertEqual(before,self.rows())
 def test_policy_injection_during_alias_release_rolls_back_the_edge(self):
  args=self.c.h.arguments();before=list(self.store.db.iterdump());native=EntityRedirects._append_in_transaction
  def inject(api,*a,**kw):value=native(api,*a,**kw);self.configure(1);return value
  with patch.object(EntityRedirects,'_append_in_transaction',new=inject),self.assertRaises(PlatformError):self.c.h.release(args)
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_policy_injection_during_alias_undo_rolls_back_restoration(self):
  self.c.release();plan=self.c.plan();before=list(self.store.db.iterdump());native=EntityRedirects._restore_released_in_transaction
  def inject(api,*a,**kw):value=native(api,*a,**kw);self.configure(1);return value
  with patch.object(EntityRedirects,'_restore_released_in_transaction',new=inject),self.assertRaises(PlatformError):self.c.undo(plan)
  self.assertEqual(before,list(self.store.db.iterdump()))
