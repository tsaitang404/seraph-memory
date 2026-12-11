"""Exact name hints are scoped, attributed, bounded and never identity approval."""
import unittest
import re
from unittest.mock import patch
import test_platform_core as fixtures
from seraph_platform import PlatformError
from seraph_platform.entity_aliases import EntityAliases, SYSTEM
from seraph_platform.source_alias_candidates import SourceAliasCandidates
from seraph_platform.tool_outputs import validate


class SourceAliasTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.api=SourceAliasCandidates(self.f.store);self.entities=[]
    def entity(self,aliases):
        entity=self.f.entity(external_key='host-'+str(len(self.entities)))['entity_id'];self.entities.append(entity)
        EntityAliases(self.f.store).set(self.f.agent,self.f.scope,entity_id=entity,aliases=aliases,expected_revision=0,reason='Synthetic source alias',operation_id='source-alias-'+str(len(self.entities)))
        return entity
    def source(self,content):self.source_value=self.f.source(content=content);return self.source_value
    def get(self,**kw):
        args=dict(source_id=self.source_value['source_id'],source_revision=1);args.update(kw);return self.api.get(self.f.agent,self.f.scope,**args)
    def test_same_alias_returns_multiple_candidates_and_exact_quote_not_identity(self):
        one=self.entity(['Host A']);two=self.entity(['HOST A']);self.source('Use host a for the service.');before=list(self.f.store.db.iterdump());value=self.get()
        self.assertEqual({i['entity_id'] for i in value['items']},{one,two});self.assertEqual(value['matched_candidate_count'],2);self.assertTrue(value['candidate_only']);self.assertFalse(value['identity_proven']);self.assertFalse(value['automatic_changes']);self.assertTrue(value['inventory_scan_complete']);self.assertFalse(value['normalization_recall_complete'])
        for item in value['items']:
            self.assertEqual(item['quote'],'host a');self.assertEqual((item['start'],item['end']),(4,10));self.assertEqual(item['entity_revision'],1);self.assertEqual(item['aliases_revision'],1);self.assertTrue(item['requires_identity_review'])
        validate('entity_source_alias_candidates',value,arguments=dict(scope_id=self.f.scope,source_id=self.source_value['source_id'],source_revision=1));self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_casefold_decomposition_and_original_unicode_offsets(self):
        self.entity(['Straße','Café','主机甲']);raw='😀 STRASSE · Cafe\u0301 · 主机甲运行。';self.source(raw);value=self.get()
        self.assertEqual({i['quote'] for i in value['items']},{'STRASSE','Cafe\u0301','主机甲'})
        for item in value['items']:self.assertEqual(raw[item['start']:item['end']],item['quote'])
        validate('entity_source_alias_candidates',value,arguments=dict(source_id=self.source_value['source_id'],source_revision=1))
    def test_display_and_canonical_spelling_but_no_unclaimed_fuzzy_recall(self):
        self.entity(['Ｈｏｓｔ A']);self.source('Host A runs a service.');value=self.get();self.assertEqual(value['items'][0]['quote'],'Host A')
        self.assertFalse(value['absence_proves_distinct_identity']);self.assertFalse(value['normalization_recall_complete'])
    def test_partial_casefold_expansion_and_ascii_substrings_do_not_match(self):
        self.entity(['s','prod']);self.source('ß production stops.');self.assertEqual(self.get()['items'],[])
    def test_overlapping_distinct_names_and_repetitions_return_first_span_per_entity_alias(self):
        self.entity(['Host','Host A']);self.source('Host A then Host A.');value=self.get();self.assertEqual(len(value['items']),2);self.assertEqual({i['quote'] for i in value['items']},{'Host','Host A'});self.assertEqual({i['start'] for i in value['items']},{0})
    def test_failure_links_and_nested_patterns_match_independent_ascii_oracle(self):
        aliases=['Foo','Foo Bar','Bar','foo-bar'];self.entity(aliases);raw='foo-bar; BAR. Foo Bar? foobar.';self.source(raw);value=self.get()
        expected={}
        for name in aliases:
            found=re.search(r'(?<![A-Za-z0-9_])'+re.escape(name)+r'(?![A-Za-z0-9_])',raw,re.I)
            if found:expected[name.casefold()]=(found.start(),found.end(),found.group())
        self.assertEqual({item['normalized_alias']:(item['start'],item['end'],item['quote']) for item in value['items']},expected)
    def test_secret_lines_and_private_key_blocks_are_not_candidate_evidence(self):
        self.entity(['Host A']);raw='password=synthetic-private Host A\n-----BEGIN PRIVATE KEY-----\nHost A\n-----END PRIVATE KEY-----\nVisible Host A\n';self.source(raw);value=self.get()
        self.assertEqual(len(value['items']),1);self.assertEqual(value['items'][0]['start'],raw.index('Host A',raw.index('Visible')));self.assertNotIn('synthetic-private',str(value))
    def test_masked_lines_cannot_bridge_two_parts_of_a_name(self):
        self.entity(['Host A']);self.source('Host\npassword=synthetic-private\nA');self.assertEqual(self.get()['items'],[])
    def test_truncation_is_explicit_and_does_not_claim_zero_or_distinct_identity(self):
        for i in range(3):self.entity(['Host A'])
        self.source('Host A');value=self.get(limit=1);self.assertEqual(len(value['items']),1);self.assertEqual(value['matched_candidate_count'],3);self.assertTrue(value['truncated']);validate('entity_source_alias_candidates',value,arguments=dict(source_id=self.source_value['source_id'],source_revision=1,limit=1))
    def test_clear_excludes_historical_aliases_but_historical_source_quotes_remain_exact(self):
        entity=self.entity(['Host A']);self.source('Host A runs a service.');self.f.store.record_source(self.f.agent,self.f.scope,system='fixture',external_id='source-1',content='Changed source',expected_revision=1,operation_id='source-alias-new-source')
        self.assertEqual(self.get()['items'][0]['quote'],'Host A');self.assertEqual(self.get(source_revision=2)['items'],[])
        EntityAliases(self.f.store).set(self.f.agent,self.f.scope,entity_id=entity,aliases=[],expected_revision=1,reason='Clear current alias',operation_id='source-alias-clear');self.assertEqual(self.get()['items'],[])
    def test_inventory_and_matcher_limits_fail_explicitly_without_partial_result_or_mutation(self):
        self.entity(['Host A']);self.source('Host A');before=list(self.f.store.db.iterdump())
        for name,value,code in (('MAX_ROWS',0,'ALIAS_INVENTORY_LIMIT'),('MAX_NODES',1,'ALIAS_SCAN_LIMIT'),('MAX_TEXT',1,'ALIAS_SCAN_LIMIT'),('MAX_STEPS',1,'ALIAS_SCAN_LIMIT')):
            with patch('seraph_platform.source_alias_candidates.'+name,value),self.assertRaises(PlatformError) as error:self.get()
            self.assertEqual(error.exception.code,code);self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_alias_inventory_byte_budget_is_not_reported_as_no_match(self):
        self.entity(['Host A']);self.source('');before=list(self.f.store.db.iterdump())
        with patch('seraph_platform.source_alias_candidates.MAX_BYTES',1),self.assertRaises(PlatformError) as error:self.get()
        self.assertEqual(error.exception.code,'ALIAS_INVENTORY_LIMIT');self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_invalid_limit_revision_and_foreign_scope_are_rejected(self):
        self.entity(['Host A']);self.source('Host A');before=list(self.f.store.db.iterdump())
        for limit in (True,0,81):
            with self.assertRaises(PlatformError):self.get(limit=limit)
        for version in (True,0,99):
            with self.assertRaises(PlatformError):self.get(source_revision=version)
        with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.private,source_id=self.source_value['source_id'],source_revision=1)
        self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_source_hash_mismatch_is_not_silently_scanned(self):
        self.entity(['Host A']);self.source('Host A');native=self.f.store.get_source;before=list(self.f.store.db.iterdump())
        with patch.object(self.f.store,'get_source',side_effect=lambda *a,**kw:dict(native(*a,**kw),content='Different source')),self.assertRaises(PlatformError) as error:self.get()
        self.assertEqual(error.exception.code,'IMPORT_INTEGRITY');self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_alias_source_stop_excludes_only_stopped_inventory_without_proving_global_absence(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        entity=self.entity(['Host A']);self.source('Host A');f=self.f;sid=f.store.db.execute('SELECT id FROM sources WHERE system=? AND external_id=?',(SYSTEM,entity)).fetchone()[0]
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=sid);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic alias stop',operation_id='source-alias-stop-record',confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='source-alias-stop',confirm_local_stop=True)
        value=self.get();self.assertEqual(value['items'],[]);self.assertEqual(value['examined_alias_count'],0);self.assertEqual(value['inventory_scope'],'usable_alias_sources');self.assertFalse(value['absence_proves_distinct_identity'])
