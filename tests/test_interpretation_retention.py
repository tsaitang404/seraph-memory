"""Retained endpoints are literal references, never permission to rewrite them."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.interpretation_retention import interpretation_reference_contract
import test_entity_split_history as fixtures


class InterpretationRetentionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.SplitHistoryTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.store=self.f.store;self.api=AssertionInterpretation(self.store)

    def capture(self,aid=None,version=1):
        aid=aid or self.h.claim['assertion_id']
        with self.store.transaction():return self.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=version,
            expected_body_fingerprint=digest(self.store.get_assertion(self.f.admin,self.f.scope,aid,version)['body']),
            basis_digest='opaque-native-basis-not-for-output',operation_id='native-retention-capture')

    def contract(self):
        with self.store.transaction(read_only=True):return interpretation_reference_contract(self.store,self.f.scope)

    def release(self):
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,
            source_id=self.h.ids['b'],target_id=None,state='released',expected_redirect_revision=1,
            expected_source_revision=1,expected_target_revision=None,reason='Synthetic separate component',operation_id='retention-release')

    def merge(self):return EntityMergePreview(self.store).preview(self.f.admin,self.f.scope,source_entity_id=self.h.ids['root'],
        target_entity_id=self.h.ids['target'],expected_source_revision=1,expected_target_revision=1)

    def test_empty_native_contract_is_read_only_and_not_a_writer_waiver(self):
        before=self.store.db.total_changes;value=self.contract()
        self.assertTrue(value['supported']);self.assertTrue(value['schema_supported']);self.assertEqual(value['rows_checked'],0)
        self.assertEqual(before,self.store.db.total_changes)

    def test_valid_native_rows_are_audited_without_returning_body_or_granting_write_support(self):
        self.capture();before=self.store.db.total_changes;value=self.contract()
        self.assertTrue(value['schema_supported']);self.assertTrue(value['records_intact']);self.assertEqual(value['rows_checked'],1)
        self.assertFalse(value['supported']);self.assertIn('INTERPRETATION_WRITE_HANDLER_REQUIRED',value['reason_codes'])
        self.assertNotIn('private historical body',str(value));self.assertNotIn('opaque-native-basis',str(value))
        self.assertFalse(value['retained_ids_resolved_again']);self.assertEqual(before,self.store.db.total_changes)

    def test_weak_schema_is_unknown_not_a_successful_empty_inventory(self):
        self.capture()
        with self.store.transaction():self.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
        before=self.store.db.total_changes;value=self.contract()
        self.assertFalse(value['schema_supported']);self.assertFalse(value['complete']);self.assertFalse(value['supported'])
        self.assertIn('INTERPRETATION_SCHEMA_UNREVIEWED',value['reason_codes']);self.assertEqual(before,self.store.db.total_changes)

    def test_false_body_fingerprint_is_rejected_without_repairing_the_row(self):
        aid=self.h.claim['assertion_id']
        with self.store.transaction():self.store.db.execute('INSERT INTO assertion_interpretations VALUES (?,?,?,?,?,?,?,?,?,?)',
            (self.f.scope,aid,1,'subject_id',self.h.ids['a'],self.h.ids['root'],'0'*64,'synthetic',self.f.admin.principal_id,'bad-fingerprint'))
        before=self.store.db.total_changes;value=self.contract()
        self.assertFalse(value['records_intact']);self.assertIn('INTERPRETATION_REFERENCE_INTEGRITY',value['reason_codes'])
        self.assertEqual(before,self.store.db.total_changes)

    def test_body_budget_is_checked_before_loading_large_immutable_bodies(self):
        self.capture();aid=self.h.claim['assertion_id']
        with self.store.transaction():
            self.store.db.execute('DROP TRIGGER immutable_assertion_revisions_update')
            self.store.db.execute('UPDATE assertion_revisions SET body_json=? WHERE scope_id=? AND assertion_id=? AND revision=1',
                (json.dumps(dict(text='x'*800001)),self.f.scope,aid))
        with patch.object(AssertionInterpretation,'_body',side_effect=AssertionError('Body must not be loaded')):
            with self.assertRaises(PlatformError) as error:self.contract()
        self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')

    def test_merge_includes_retained_historical_subject_after_raw_alias_separates(self):
        self.capture();self.release();before=self.store.db.total_changes;value=self.merge()
        row=next(r for r in value['assertion_revisions'] if r['assertion_id']==self.h.claim['assertion_id'] and r['revision']==1)
        self.assertIn('subject_id',row['component_source_roles']);self.assertEqual(row['projection_roles'],[])
        self.assertEqual(row['retained_endpoints']['subject_id']['interpreted_entity_id'],self.h.ids['root'])
        self.assertFalse(row['retained_endpoints_implicitly_projected']);self.assertFalse(value['execution_available'])
        self.assertNotIn('assertion_interpretations',value['scope_reference_contract']['unreviewed_tables'])
        audit=value['scope_reference_contract']['interpretation_reference_contract']
        self.assertTrue(audit['retention_supported']);self.assertFalse(audit['writer_ready'])
        self.assertIn('RETAINED_KEY_OWNERSHIP_REVIEW_REQUIRED',value['blockers'])
        self.assertEqual(before,self.store.db.total_changes)

    def test_current_pinned_endpoints_require_copy_handler_and_never_implicit_projection(self):
        aid=self.h.incoming['assertion_id'];self.capture(aid);self.release();value=self.merge()
        row=next(r for r in value['assertion_revisions'] if r['assertion_id']==aid)
        self.assertEqual(row['projection_roles'],[]);self.assertIn('object_entity_id',row['component_source_roles'])
        self.assertIn('CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED',value['blockers'])
        self.assertFalse(value['scope_reference_contract']['interpretation_reference_contract']['supported'])

    def test_changing_an_unpinned_endpoint_does_not_project_its_pinned_counterpart(self):
        outsider=self.store.create_entity(self.f.admin,self.f.scope,namespace='retention',external_key='outside',type_key='host',name='Synthetic outside',operation_id='outside')['entity_id']
        claim,_=self.f.add('Synthetic partial retention',subject_id=self.h.ids['root'],predicate='uses',object_entity_id=outsider)
        body=self.store.get_assertion(self.f.admin,self.f.scope,claim['assertion_id'],1)['body']
        with self.store.transaction():self.store.db.execute('INSERT INTO assertion_interpretations VALUES (?,?,?,?,?,?,?,?,?,?)',
            (self.f.scope,claim['assertion_id'],1,'object_entity_id',outsider,outsider,digest(body),'synthetic-partial',self.f.admin.principal_id,'partial-pin'))
        value=self.merge();row=next(r for r in value['assertion_revisions'] if r['assertion_id']==claim['assertion_id'])
        self.assertEqual(row['projection_roles'],['subject_id']);self.assertIn('object_entity_id',row['retained_endpoints'])
        self.assertNotIn('CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED',value['blockers'])
        self.assertFalse(row['retained_endpoints_implicitly_projected'])
