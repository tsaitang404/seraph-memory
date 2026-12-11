"""Merge reservations include literal retained meaning, never transfer keys."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode,digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.entity_merge_components import projected_key_owners
from seraph_platform.interpretation_key_projection import retained_key_owners
import test_interpretation_retention as fixtures


class RetainedKeyProjectionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.InterpretationRetentionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.store=self.h.store;self.ids=self.h.h.ids

    def project(self,limit=1000):
        with self.store.transaction(read_only=True):
            return retained_key_owners(self.store,self.f.scope,{self.ids['root'],self.ids['target']},self.ids['target'],limit)

    def incoming(self):
        aid=self.h.h.incoming['assertion_id'];self.h.capture(aid);self.h.release();return aid

    def test_retained_key_survives_raw_alias_leaving_merge_component(self):
        aid=self.incoming();before=self.store.db.total_changes;owners,inventory=self.project()
        body=self.store.get_assertion(self.f.admin,self.f.scope,aid)['body']
        key=self.store._body(self.f.scope,dict(body,object_entity_id=self.ids['root']))[1]
        self.assertEqual(owners[key],{aid});self.assertTrue(inventory['complete'])
        self.assertFalse(inventory['retained_ids_resolved_again']);self.assertFalse(inventory['writer_ready'])
        self.assertEqual(before,self.store.db.total_changes)

    def test_fixed_literal_is_not_projected_even_when_that_id_later_redirects(self):
        aid=self.incoming()
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,
            source_id=self.ids['root'],target_id=self.ids['target'],state='active',expected_redirect_revision=0,
            expected_source_revision=1,expected_target_revision=1,reason='Synthetic later redirect',operation_id='later-key-redirect')
        owners,_=self.project();keys=[json.loads(key) for key,ids in owners.items() if aid in ids]
        self.assertEqual([key['object_entity_id'] for key in keys],[self.ids['root']])

    def test_unpinned_counterpart_projects_but_fixed_endpoint_remains_literal(self):
        outsider=self.store.create_entity(self.f.admin,self.f.scope,namespace='keys',external_key='outside',type_key='host',name='Outside',operation_id='keys-outside')['entity_id']
        claim,_=self.f.add('Synthetic partial key',subject_id=self.ids['root'],predicate='uses',object_entity_id=outsider)
        aid=claim['assertion_id'];body=self.store.get_assertion(self.f.admin,self.f.scope,aid)['body']
        with self.store.transaction():self.store.db.execute('INSERT INTO assertion_interpretations VALUES (?,?,?,?,?,?,?,?,?,?)',
            (self.f.scope,aid,1,'object_entity_id',outsider,outsider,digest(body),'synthetic',self.f.admin.principal_id,'partial-key'))
        owners,_=self.project();key=next(json.loads(k) for k,v in owners.items() if aid in v)
        self.assertEqual(key['subject_id'],self.ids['target']);self.assertEqual(key['object_entity_id'],outsider)

    def test_registered_and_literal_witness_owners_are_both_preserved(self):
        aid=self.incoming();keys=[tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_keys ORDER BY rowid')]
        with self.store.transaction(read_only=True):owners,metadata=projected_key_owners(self.store,self.f.scope,
            {self.ids['root'],self.ids['target']},self.ids['target'],1000)
        self.assertTrue(any(aid in ids and json.loads(key)['object_entity_id']==self.ids['root'] for key,ids in owners.items()))
        self.assertTrue(metadata['registered_key_owners_preserved']);self.assertEqual(metadata['retained_projection']['checked_revisions'],1)
        self.assertEqual(keys,[tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_keys ORDER BY rowid')])

    def test_same_semantic_key_keeps_multiple_owners_as_a_collision(self):
        aid=self.incoming()
        # A legacy duplicate may already exist before retention was introduced.
        other='synthetic-legacy-owner';body=dict(self.store.get_assertion(self.f.admin,self.f.scope,aid)['body'],object_entity_id=self.ids['root'])
        source=self.store.get_assertion(self.f.admin,self.f.scope,aid)['evidence'][0]
        with self.store.transaction():
            self.store.db.execute('INSERT INTO assertions VALUES (?,?,1)',(other,self.f.scope))
            self.store.db.execute('INSERT INTO assertion_revisions VALUES (?,?,?,?,?,?,?,?,?)',
                (other,self.f.scope,1,encode(body),source['source_id'],source['source_revision'],'Synthetic legacy duplicate','legacy-duplicate',self.store.clock()))
            AssertionInterpretation(self.store)._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=other,assertion_revision=1,
                expected_body_fingerprint=digest(body),basis_digest='synthetic',operation_id='duplicate-capture')
        owners,_=self.project();self.assertTrue(any(ids=={aid,other} for ids in owners.values()))

    def test_budget_is_checked_before_loading_any_original_body(self):
        self.incoming()
        with patch.object(AssertionInterpretation,'_body',side_effect=AssertionError('No body read')):
            with self.assertRaises(PlatformError) as error:self.project(limit=0)
        self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')

    def test_large_body_budget_is_checked_before_loading_any_original_body(self):
        aid=self.incoming()
        with self.store.transaction():
            self.store.db.execute('DROP TRIGGER immutable_assertion_revisions_update')
            self.store.db.execute('UPDATE assertion_revisions SET body_json=? WHERE assertion_id=? AND revision=1',
                (json.dumps(dict(text='x'*800001)),aid))
        with patch.object(AssertionInterpretation,'_body',side_effect=AssertionError('No body read')):
            with self.assertRaises(PlatformError) as error:self.project()
        self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')

    def test_historical_and_current_fixed_versions_are_both_in_complete_inventory(self):
        aid=self.incoming();record=self.store.get_assertion(self.f.admin,self.f.scope,aid)
        ref=record['evidence'][0]
        self.store.revise_assertion(self.f.admin,self.f.scope,aid,body=dict(record['body'],text='Synthetic later candidate'),
            source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=1,reason='Synthetic later version',operation_id='key-later-version')
        owners,inventory=self.project();self.assertEqual(inventory['checked_revisions'],2)
        self.assertEqual(inventory['affected_revisions'],2);self.assertEqual(inventory['projected_keys'],1)
        self.assertEqual(next(iter(owners.values())),{aid})

    def test_unmanaged_projection_is_rejected(self):
        with self.assertRaises(PlatformError) as error:
            retained_key_owners(self.store,self.f.scope,set(),self.ids['target'],1000)
        self.assertEqual(error.exception.code,'INTERPRETATION_CONTEXT')

    def test_invalid_unrelated_pin_cannot_be_hidden_by_endpoint_filter(self):
        self.incoming();aid=self.h.h.claim['assertion_id'];body=self.store.get_assertion(self.f.admin,self.f.scope,aid,1)['body']
        with self.store.transaction():self.store.db.execute('INSERT INTO assertion_interpretations VALUES (?,?,?,?,?,?,?,?,?,?)',
            (self.f.scope,aid,1,'subject_id',body['subject_id'],self.ids['root'],'0'*64,'bad',self.f.admin.principal_id,'bad-key'))
        with self.assertRaises(PlatformError) as error:self.project()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

    def test_public_preview_reports_complete_projection_without_enabling_writers(self):
        self.incoming();value=self.h.merge()
        self.assertTrue(value['coverage']['reserved_key_interpretation_projection'])
        self.assertFalse(value['execution_available']);self.assertIn('RETAINED_KEY_OWNERSHIP_REVIEW_REQUIRED',value['blockers'])
        self.assertFalse(value['projected_reserved_keys']['retained_projection']['writer_ready'])
        self.assertNotIn('private incoming',str(value['projected_reserved_keys']))


if __name__=='__main__':unittest.main()
