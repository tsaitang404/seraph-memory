"""Native nonunique aliases preserve independent history without identity effects."""
import sqlite3
import unittest
from unittest.mock import patch
import test_platform_core as fixtures
from seraph_platform import PlatformError, PlatformStore
from seraph_platform.entity_aliases import EntityAliases, SYSTEM, normalize
from seraph_platform.tool_outputs import validate


class EntityAliasTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.entity=self.f.entity()['entity_id'];self.api=EntityAliases(self.f.store)
    def args(self,**kw):
        args=dict(entity_id=self.entity,aliases=[' Server A ','Ｓｅｒｖｅｒ A'],expected_revision=0,reason='Synthetic alias update',operation_id='alias-change');args.update(kw);return args
    def append(self,**kw):return self.api.append(self.f.agent,self.f.scope,**self.args(**kw))
    def get(self,**kw):return self.api.get(self.f.agent,self.f.scope,entity_id=self.entity,**kw)
    def candidates(self,alias='SERVER A',**kw):return self.api.candidates(self.f.agent,self.f.scope,alias=alias,**kw)
    def snapshot(self):return list(self.f.store.db.iterdump())
    def test_unicode_dedup_history_cas_and_retry(self):
        zero=self.get();first=self.append();self.assertEqual(first['aliases'],[dict(display_alias='Server A',normalized_alias='server a')]);self.assertEqual(first['revision'],1)
        validate('entity_aliases_append',first,arguments=dict(scope_id=self.f.scope,**self.args()))
        same=self.append(aliases=['server  a'],expected_revision=1,operation_id='alias-noop');self.assertFalse(same['changed']);self.assertEqual(same['aliases'],first['aliases'])
        second=self.append(aliases=['生产主机'],expected_revision=1,operation_id='alias-more');self.assertEqual(second['revision'],2)
        before=self.snapshot();self.assertEqual(self.append(),first);self.assertEqual(self.get(aliases_revision=0),zero);self.assertEqual(self.get(aliases_revision=1)['aliases'],first['aliases']);self.assertEqual(self.snapshot(),before)
        with self.assertRaises(PlatformError) as error:self.append(aliases=['new'],expected_revision=1,operation_id='alias-stale')
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.snapshot(),before)
    def test_nonunique_pages_are_only_candidates_and_no_identity_side_effects(self):
        before={name:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+name)] for name in ('entity_keys','entity_revisions','assertion_revisions','acceptances','jobs')}
        self.append();other=self.f.entity(external_key='host-2')['entity_id'];self.api.append(self.f.agent,self.f.scope,**self.args(entity_id=other,operation_id='other-alias'))
        page=self.candidates(limit=1);self.assertTrue(page['has_more']);next_page=self.candidates(limit=1,after_entity_id=page['next_after']);self.assertFalse(next_page['has_more'])
        self.assertEqual({page['items'][0]['entity_id'],next_page['items'][0]['entity_id']},{self.entity,other});self.assertTrue(page['candidate_only']);self.assertFalse(page['identity_proven'])
        for name in ('assertion_revisions','acceptances','jobs'):self.assertEqual([tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+name)],before[name])
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM entity_keys').fetchone()[0],len(before['entity_keys'])+1)
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM entity_revisions').fetchone()[0],len(before['entity_revisions'])+1)
    def test_clear_retains_history_but_not_current_candidate(self):
        first=self.append();cleared=self.api.set(self.f.agent,self.f.scope,**self.args(aliases=[],expected_revision=1,operation_id='alias-clear'))
        self.assertEqual(cleared['revision'],2);self.assertEqual(self.candidates()['items'],[]);self.assertEqual(self.get(aliases_revision=1)['aliases'],first['aliases'])
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM entity_aliases').fetchone()[0],1)
    def test_capacity_never_drops_old_aliases(self):
        self.api.set(self.f.agent,self.f.scope,**self.args(aliases=['alias'+str(i) for i in range(128)]));before=self.snapshot()
        with self.assertRaises(PlatformError):self.append(aliases=['new'],expected_revision=1,operation_id='alias-capacity')
        self.assertEqual(self.snapshot(),before);self.assertFalse(self.append(aliases=['ALIAS0'],expected_revision=1,operation_id='alias-full-noop')['changed'])
    def test_source_and_index_and_receipt_are_atomic(self):
        native=self.f.store.record_source;before=self.snapshot()
        def interrupted(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic interruption')
        with patch.object(self.f.store,'record_source',side_effect=interrupted),self.assertRaises(RuntimeError):self.append()
        self.assertEqual(self.snapshot(),before);self.append();self.assertEqual(len(self.candidates()['items']),1)
    def test_reopen_preserves_index_history_and_current_aliases(self):
        first=self.append();other=PlatformStore(self.f.path,clock=self.f.clock)
        try:self.assertEqual(EntityAliases(other).get(self.f.agent,self.f.scope,entity_id=self.entity)['aliases'],first['aliases'])
        finally:other.close()
    def test_immutable_index_rejects_delete_update_replace_and_extra_row(self):
        self.append();f=self.f;row=f.store.db.execute('SELECT * FROM entity_aliases').fetchone();before=self.snapshot()
        statements=[('DELETE FROM entity_aliases',()),("UPDATE entity_aliases SET display_alias='different'",()),('INSERT OR REPLACE INTO entity_aliases VALUES (?,?,?,?,?,?)',tuple(row)),('INSERT INTO entity_aliases VALUES (?,?,?,?,?,?)',(*tuple(row)[:4],'unbound','Unbound'))]
        for sql,args in statements:
            with self.assertRaises(sqlite3.IntegrityError),f.store.transaction():f.store.db.execute(sql,args)
            self.assertEqual(self.snapshot(),before)
    def test_invalid_inputs_scope_and_revoked_write_do_not_mutate(self):
        before=self.snapshot()
        for changes in (dict(aliases=[]),dict(aliases=['x']*33),dict(aliases=[' ']),dict(aliases=['x'*201]),dict(aliases=['a\x00b']),dict(aliases=['a\u200bb']),dict(aliases=['password=synthetic-private']),dict(reason='password=synthetic-private'),dict(expected_revision=True),dict(entity_id=' '+self.entity)):
            with self.assertRaises(PlatformError):self.append(**changes)
        with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.private,entity_id=self.entity)
        for selected in (-1,True,1.5,'1',2**63,99):
            with self.assertRaises(PlatformError):self.get(aliases_revision=selected)
        for limit in (True,0,101):
            with self.assertRaises(PlatformError):self.candidates(limit=limit)
        self.assertEqual(self.snapshot(),before);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot()
        with self.assertRaises(PlatformError):self.append()
        self.assertEqual(self.snapshot(),before)
    def test_normalization_keeps_display_and_normalizes_name_without_domain_identity_rules(self):
        self.assertEqual(normalize('Ｓｅｒｖｅｒ　 A'),dict(display_alias='Ｓｅｒｖｅｒ　 A',normalized_alias='server a'))
        self.assertEqual(normalize('Cafe\u0301')['normalized_alias'],normalize('CAFÉ')['normalized_alias'])
        self.assertEqual(normalize('İ')['normalized_alias'],normalize('İ')['normalized_alias'])
    def test_corrupt_source_read_fails_without_empty_fallback(self):
        self.append();native=self.f.store.get_source;before=self.snapshot()
        def corrupt(*a,**kw):return dict(native(*a,**kw),content='[]')
        with patch.object(self.f.store,'get_source',side_effect=corrupt):
            for read in (self.get,self.candidates,self.append):
                with self.assertRaises(PlatformError) as error:read()
                self.assertEqual(error.exception.code,'IMPORT_INTEGRITY')
        self.assertEqual(self.snapshot(),before)
    def test_stop_blocks_read_candidate_and_historical_receipt(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        self.append();f=self.f;source=f.store.db.execute('SELECT id FROM sources WHERE system=? AND external_id=?',(SYSTEM,self.entity)).fetchone()[0]
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source)
        record=requests.record(f.admin,f.scope,review=review,reason='Synthetic alias stop',operation_id='alias-stop-record',confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='alias-stop-apply',confirm_local_stop=True)
        before=self.snapshot()
        for read in (self.get,self.candidates,self.append):
            with self.assertRaises(PlatformError) as error:read()
            self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED')
        self.assertEqual(self.snapshot(),before)
    def test_aliases_are_not_trilium_content_or_evidence(self):
        from seraph_platform.trilium_mapping import TriliumMapping
        mapping=TriliumMapping(self.f.store);before=mapping.snapshot(self.f.admin,self.f.scope,self.entity)
        self.append();self.assertEqual(mapping.snapshot(self.f.admin,self.f.scope,self.entity),before)
