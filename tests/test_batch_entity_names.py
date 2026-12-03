"""Bounded current-L2 name reads equal independently filtered full scans."""
from unittest.mock import patch
import json,unittest
from seraph_platform import PlatformError
from seraph_platform import retrieval as module
from seraph_platform.read_payload_index import ReadPayloadIndex
import test_prepared_retrieval as fixtures


class BatchEntityNamesTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.PreparedRetrievalTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.reader=self.h.reader;f=self.f
        self.subject=f.store.create_entity(f.admin,f.scope,namespace='batch-names',external_key='subject',type_key='host',name='Ｍｅｍｏｒｙ 主机',operation_id='batch-subject')['entity_id']
        self.target=f.store.create_entity(f.admin,f.scope,namespace='batch-names',external_key='target',type_key='service',name='Database 名称',operation_id='batch-target')['entity_id']
        self.claim,self.source=f.add('observation',subject_id=self.subject,predicate='uses',object_entity_id=self.target)
        ReadPayloadIndex(f.store).rebuild()

    def compare(self,query,ids=None):
        f=self.f;ids=(self.claim['assertion_id'],) if ids is None else ids
        terms=list(dict.fromkeys(module.normalized(query).split()))
        with self.reader.transaction(read_only=True):
            # No selector in this oracle: it must retain the old scope-wide
            # name lookup, not exercise the new code twice.
            expected=[r for r in self.h.reference._eligible(f.agent,f.scope,'L2',None,terms) if r['assertion_id'] in ids]
            actual=self.h.fast._eligible(f.agent,f.scope,'L2',None,terms,_assertion_ids=ids)
        self.assertEqual(sorted(actual,key=lambda r:r['assertion_id']),sorted(expected,key=lambda r:r['assertion_id']))
        self.assertEqual(self.reader.db.total_changes,0)
        return actual

    def test_subject_object_unicode_split_and_body_matches_equal_full_scope_oracle(self):
        for query in ('memory 主机','database 名称','uses 主机 名称','observation','absent'):
            with self.subTest(query=query):self.compare(query)

    def test_unrelated_entities_do_not_enter_normalization_or_lookup_work(self):
        f=self.f;encoded=json.dumps((self.claim['assertion_id'],))
        def work():
            with self.reader.transaction(read_only=True):
                self.h.fast._entity_names(f.scope,_assertion_ids_json=encoded)
                count=[0]
                def tick():count[0]+=1;return 0
                self.reader.db.set_progress_handler(tick,1)
                try:names=self.h.fast._entity_names(f.scope,_assertion_ids_json=encoded)
                finally:self.reader.db.set_progress_handler(None,0)
                self.assertEqual(set(names),{self.subject,self.target})
                return count[0]
        initial=work()
        with f.store.transaction():
            for i in range(300):
                f.store.create_entity(f.admin,f.scope,namespace='batch-unused',external_key=str(i),type_key='host',name='unused memory '+str(i),operation_id='batch-unused-'+str(i))
        self.assertLessEqual(work(),initial+20)
        ReadPayloadIndex(f.store).rebuild()
        with self.reader.transaction(read_only=True),patch.object(module,'normalized',wraps=module.normalized) as normalize:
            actual=self.h.fast._eligible(f.agent,f.scope,'L2',None,['memory'],_assertion_ids=(self.claim['assertion_id'],))
        self.assertEqual(len(actual),1);self.assertEqual(normalize.call_count,2)
        self.assertFalse(any(call.args[0].startswith('unused') for call in normalize.call_args_list))

    def test_current_revision_replaces_historical_entity_references(self):
        f=self.f
        f.store.revise_assertion(f.admin,f.scope,self.claim['assertion_id'],body={'text':'observation revised','subject_id':self.target,'predicate':'uses','object_entity_id':self.target},
            source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic current reference',operation_id='batch-revision')
        ReadPayloadIndex(f.store).rebuild()
        self.assertEqual(self.compare('memory 主机'),[]);self.assertEqual(len(self.compare('database')),1)
        with self.reader.transaction(read_only=True):
            names=self.h.fast._entity_names(f.scope,_assertion_ids_json=json.dumps((self.claim['assertion_id'],)))
        self.assertEqual(set(names),{self.target})

    def test_certified_reference_metadata_avoids_parsing_body_and_missing_rows_fall_back(self):
        f=self.f;encoded=json.dumps((self.claim['assertion_id'],))
        with self.reader.transaction(read_only=True):
            def unexpected(_):raise AssertionError('Certified references need no body parse')
            self.reader.db.create_function('json_valid',1,unexpected)
            names=self.h.fast._entity_names(f.scope,_assertion_ids_json=encoded,_prepared_body=True)
            self.assertEqual(set(names),{self.subject,self.target})
        # The overridden scalar belongs only to this temporary connection.
        # A fresh native reader exercises defensive per-row canonical fallback.
        other=f.store.open_reader();self.addCleanup(other.close)
        f.store.db.execute('DELETE FROM read_body_payloads WHERE assertion_id=?',(self.claim['assertion_id'],))
        f.store.db.execute("UPDATE read_payload_meta SET state='ready'")
        api=module.Retrieval(other,prepared_bodies=True)
        with other.transaction(read_only=True):
            rows=api._eligible(f.agent,f.scope,'L2',None,['memory'],_assertion_ids=(self.claim['assertion_id'],))
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['assertion_id'],self.claim['assertion_id'])
        self.assertEqual(other.db.total_changes,0)

    def test_rename_during_pinned_snapshot_is_seen_only_in_next_snapshot(self):
        f=self.f;encoded=json.dumps((self.claim['assertion_id'],))
        with self.reader.transaction(read_only=True):
            before=self.h.fast._entity_names(f.scope,_assertion_ids_json=encoded)
            f.store.revise_entity(f.admin,f.scope,self.subject,name='Renamed subject',description='',expected_revision=1,reason='Synthetic rename',operation_id='batch-rename')
            self.assertEqual(self.h.fast._entity_names(f.scope,_assertion_ids_json=encoded),before)
        ReadPayloadIndex(f.store).rebuild()
        self.assertEqual(self.compare('memory 主机'),[]);self.assertEqual(len(self.compare('renamed subject')),1)

    def test_empty_unknown_and_foreign_scope_ids_do_not_broaden_name_reads(self):
        f=self.f;other=f.store.create_scope(f.admin,'Other synthetic scope')
        entity=f.store.create_entity(f.admin,other,namespace='batch-foreign',external_key='one',type_key='host',name='Foreign secret name',operation_id='batch-foreign-entity')['entity_id']
        source=f.store.record_source(f.admin,other,system='synthetic',external_id='foreign',content='Synthetic other scope',operation_id='batch-foreign-source')
        claim=f.store.create_assertion(f.admin,other,body={'text':'observation','subject_id':entity,'predicate':'uses','object_entity_id':entity},source_id=source['source_id'],source_revision=1,operation_id='batch-foreign-claim')
        ReadPayloadIndex(f.store).rebuild()
        for ids in ((),('unknown',),(claim['assertion_id'],),(self.claim['assertion_id'],claim['assertion_id'])):
            with self.subTest(ids=ids):self.compare('memory',ids)
        with self.reader.transaction(read_only=True):
            names=self.h.fast._entity_names(f.scope,_assertion_ids_json=json.dumps((claim['assertion_id'],)))
        self.assertEqual(names,{})

    def test_dormant_malformed_body_still_skips_before_native_body_decode(self):
        f=self.f;key=self.claim['assertion_id']
        f.store.accept(f.admin,f.scope,key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,
            status='retracted',reason='Synthetic dormant record',operation_id='batch-retract')
        # Raw synthetic fault injection, not a production writer path. Insert
        # preserves immutable revision history and invalidates derived metadata.
        with f.store.transaction():
            f.store.db.execute('INSERT INTO assertion_revisions VALUES (?,?,2,?,?,1,?,?,?)',
                (key,f.scope,'"not a body object"',self.source['source_id'],'Synthetic dormant fault','batch-raw-fault',f.store.clock()))
            f.store.db.execute('UPDATE assertions SET current_revision=2 WHERE id=?',(key,))
        self.assertEqual(self.compare('memory'),[])

    def test_revocation_is_checked_before_selected_name_lookup(self):
        f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.reader.transaction(read_only=True),patch.object(self.h.fast,'_entity_names',side_effect=AssertionError('Authorize first')):
            with self.assertRaises(PlatformError):self.h.fast._eligible(f.agent,f.scope,'L2',None,['memory'],_assertion_ids=(self.claim['assertion_id'],))
