from concurrent.futures import ThreadPoolExecutor
import json
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.entity_identity import domain_key
from seraph_platform.service import ToolService,Credential
from test_platform_core import PlatformCase


class DomainIdentityTests(PlatformCase):
    def register(self,key,**kw):
        args=dict(namespace='domain',external_key=key,type_key='domain',name=key,operation_id=self.op());args.update(kw)
        return self.store.create_entity(self.admin,self.scope,**args)
    def legacy(self,key,**kw):
        with patch('seraph_platform.entity_identity.registration_key',side_effect=lambda s,scope,namespace,value:(value,None)):
            return self.register(key,**kw)
    def test_case_trailing_root_dot_and_unicode_punycode_reuse_original_id_without_revisions(self):
        first=self.register('EXAMPLE.COM.')
        for key in ('example.com','Example.Com','ＥＸＡＭＰＬＥ。ＣＯＭ'):
            self.assertEqual(self.register(key),first)
        unicode=self.register('例子.测试')
        self.assertEqual(self.register('xn--fsqu00a.xn--0zwm56d.'),unicode)
        self.assertEqual(self.store.get_entity(self.admin,self.scope,first['entity_id'])['name'],'EXAMPLE.COM.')
        keys=[r[0] for r in self.store.db.execute("SELECT external_key FROM entity_keys WHERE namespace='domain'")]
        self.assertEqual(set(keys),{'example.com','xn--fsqu00a.xn--0zwm56d'})
    def test_nontransitional_idna_does_not_merge_sharp_s_with_ascii_ss(self):
        first=self.register('FAß.DE');second=self.register('fass.de')
        self.assertNotEqual(first['entity_id'],second['entity_id'])
        self.assertEqual(self.register('xn--fa-hia.de'),first)
    def test_old_key_is_reused_without_rewriting_key_history_or_name(self):
        first=self.legacy('EXAMPLE.COM.')
        before=self.store.db.execute('SELECT count(*) FROM entity_revisions').fetchone()[0]
        self.assertEqual(self.register('example.com'),first)
        self.assertEqual(self.store.db.execute('SELECT external_key FROM entity_keys').fetchone()[0],'EXAMPLE.COM.')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM entity_revisions').fetchone()[0],before)
    def test_preexisting_collision_is_refused_even_with_an_exact_canonical_match(self):
        a=self.legacy('EXAMPLE.COM');b=self.legacy('example.com')
        before=self.counts()
        self.code('IDENTITY_AMBIGUOUS',lambda:self.register('example.com'))
        self.assertEqual(self.counts(),before)
        for key in (a['entity_id'],b['entity_id']):self.assertEqual(self.store.get_entity(self.admin,self.scope,key)['current_revision'],1)
    def test_duplicate_keys_for_one_entity_are_not_multiple_entities(self):
        a=self.legacy('EXAMPLE.COM')
        self.store.db.execute('INSERT INTO entity_keys VALUES (?,?,?,?)',(self.scope,'domain','example.com',a['entity_id']))
        self.assertEqual(self.register('example.com.'),a)
    def test_type_conflict_and_invalid_keys_do_not_create_operations_or_entities(self):
        self.register('example.com');before=self.counts()
        self.code('IDENTITY_AMBIGUOUS',lambda:self.register('EXAMPLE.COM',type_key='host'))
        for key in ('https://example.com','example.com/path','*.example.com','user@example.com','127.0.0.1','::1','example..com','.','-bad.example','bad_.example','xn--bad-.example','\u200d.example'):
            self.code('IDENTITY_KEY_INVALID',lambda:self.register(key))
        self.assertEqual(self.counts(),before)
    def test_non_domain_namespaces_keep_exact_adapter_keys_and_scope_isolation(self):
        a=self.register('EXAMPLE.COM')
        b=self.store.create_entity(self.admin,self.private,namespace='domain',external_key='example.com',type_key='domain',name='Private',operation_id=self.op())
        self.assertNotEqual(a['entity_id'],b['entity_id'])
        one=self.register('/Path',namespace='file');two=self.register('/path',namespace='file')
        self.assertNotEqual(one['entity_id'],two['entity_id'])
        self.code('NOT_FOUND',lambda:self.store.create_entity(self.agent,self.private,namespace='domain',external_key='example.com',type_key='domain',name='Hidden',operation_id=self.op()))
    def test_exact_historical_receipt_is_replayed_before_new_normalization(self):
        args=dict(namespace='domain',external_key='EXAMPLE.COM.',type_key='domain',name='Original',operation_id='old-domain-operation')
        with patch('seraph_platform.entity_identity.registration_key',side_effect=lambda s,scope,namespace,value:(value,None)):
            first=self.store.create_entity(self.admin,self.scope,**args)
        with patch('seraph_platform.entity_identity.domain_key',side_effect=AssertionError('Receipt replay must not renormalize')):
            self.assertEqual(self.store.create_entity(self.admin,self.scope,**args),first)
        self.code('OPERATION_REUSED',lambda:self.store.create_entity(self.admin,self.scope,**{**args,'external_key':'example.com'}))
    def test_complete_scan_budget_refuses_instead_of_trusting_first_match(self):
        self.register('example.com');self.register('other.example')
        before=self.counts()
        with patch('seraph_platform.entity_identity.DOMAIN_SCAN_LIMIT',1):
            self.code('IDENTITY_NAMESPACE_LIMIT',lambda:self.register('example.com'))
        self.assertEqual(self.counts(),before)
    def test_missing_normalizer_fails_closed_without_using_old_stdlib_idna(self):
        with patch.dict('sys.modules',{'idna':None}):
            self.code('IDENTITY_NORMALIZER_UNAVAILABLE',lambda:self.register('example.com'))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],0)
    def test_concurrent_connections_register_one_id_and_reopen_preserves_it(self):
        def create(i):
            store=PlatformStore(self.path)
            try:return store.create_entity(self.admin,self.scope,namespace='domain',external_key=['Example.COM.','example.com','ＥＸＡＭＰＬＥ。ＣＯＭ'][i%3],type_key='domain',name='Domain',operation_id='parallel-'+str(i))
            finally:store.close()
        with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(create,range(12)))
        self.assertEqual(len({r['entity_id'] for r in rows}),1)
        reopened=self.open_store();self.assertEqual(reopened.get_entity(self.admin,self.scope,rows[0]['entity_id'])['current_revision'],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],1)
    def test_existing_tool_boundary_uses_core_rules_and_preserves_description(self):
        credential=Credential('0'*64,self.admin.principal_id,frozenset([self.scope]),9999999999)
        service=ToolService(self.store,[])
        def call(key,op):return service.call(credential,'entity_create',dict(scope_id=self.scope,namespace='domain',external_key=key,type_key='domain',name='Domain',operation_id=op))
        self.assertEqual(call('EXAMPLE.COM.','mcp-one'),call('example.com','mcp-two'))
        self.assertIn('IDNA2008',next(row for row in service.descriptors() if row['name']=='entity_create')['description'])

    def test_full_length_domain_key_and_label_bounds(self):
        key='.'.join(['a'*63,'b'*63,'c'*63,'d'*61]);self.assertEqual(len(key),253)
        first=self.register(key,name='Long domain')
        self.assertEqual(self.register(key+'.',name='Long domain'),first)
        self.code('IDENTITY_KEY_INVALID',lambda:self.register('a'*64+'.example',name='Invalid label'))

    def test_visually_similar_latin_and_cyrillic_labels_are_distinct_identities(self):
        latin=self.register('a.example');cyrillic=self.register('а.example')
        self.assertNotEqual(latin['entity_id'],cyrillic['entity_id'])


class IdentityLookupTests(PlatformCase):
    register=DomainIdentityTests.register
    legacy=DomainIdentityTests.legacy
    def lookup(self,key,**kw):
        from seraph_platform.entity_identity import EntityIdentity
        return EntityIdentity(self.store).lookup(self.agent,self.scope,namespace='domain',external_key=key,**kw)
    def test_read_only_lookup_returns_current_id_and_type_without_new_revisions(self):
        first=self.register('Example.COM.');before=self.store.db.total_changes
        r=self.lookup('ＥＸＡＭＰＬＥ。ＣＯＭ',type_key='domain')
        self.assertEqual(r['status'],'matched');self.assertEqual(r['canonical_external_key'],'example.com')
        self.assertEqual(r['items'],[dict(entity_id=first['entity_id'],revision=1,type_key='domain',name='Example.COM.',type_compatible=True)])
        self.assertEqual(self.store.db.total_changes,before);self.assertFalse(r['identity_verification_performed']);self.assertFalse(r['registration_performed'])
    def test_absence_is_not_distinctness_and_does_not_reserve_identity(self):
        before=self.store.db.total_changes;r=self.lookup('missing.example')
        self.assertEqual(r['status'],'absent');self.assertFalse(r['absence_proves_distinct_identity']);self.assertTrue(r['fresh_registration_check_required'])
        self.assertEqual(self.store.db.total_changes,before)
        entity=self.register('missing.example');self.assertEqual(self.lookup('MISSING.EXAMPLE.')['items'][0]['entity_id'],entity['entity_id'])
    def test_ambiguous_results_never_choose_by_type_or_hide_conflict_when_display_is_limited(self):
        self.legacy('EXAMPLE.COM',type_key='domain');self.legacy('example.com.',type_key='host')
        before=self.store.db.total_changes;r=self.lookup('example.com',type_key='domain',limit=1)
        self.assertEqual(r['status'],'ambiguous');self.assertEqual(r['matched_entity_count'],2);self.assertTrue(r['has_more']);self.assertTrue(r['requires_identity_review'])
        self.assertEqual(len(r['items']),1);self.assertEqual(self.store.db.total_changes,before)
    def test_unique_type_conflict_is_visible_and_never_mutates_entity(self):
        first=self.register('example.com',type_key='host');r=self.lookup('example.com',type_key='domain')
        self.assertEqual(r['status'],'type_conflict');self.assertFalse(r['items'][0]['type_compatible'])
        self.assertEqual(self.store.get_entity(self.admin,self.scope,first['entity_id'])['type_key'],'host')
    def test_invalid_legacy_keys_are_counted_but_not_repaired(self):
        self.legacy('*.example.com');self.legacy('EXAMPLE.COM.')
        r=self.lookup('example.com');self.assertEqual(r['status'],'matched');self.assertEqual(r['invalid_legacy_key_count'],1);self.assertEqual(r['examined_key_count'],2)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM entity_keys WHERE external_key='*.example.com'").fetchone()[0],1)
    def test_non_domain_exact_keys_and_scope_boundaries_are_preserved(self):
        first=self.register('/Path',namespace='file')
        from seraph_platform.entity_identity import EntityIdentity
        api=EntityIdentity(self.store)
        self.assertEqual(api.lookup(self.agent,self.scope,namespace='file',external_key='/Path')['items'][0]['entity_id'],first['entity_id'])
        self.assertEqual(api.lookup(self.agent,self.scope,namespace='file',external_key='/path')['status'],'absent')
        self.code('NOT_FOUND',lambda:api.lookup(self.agent,self.private,namespace='domain',external_key='example.com'))
    def test_budget_limit_and_invalid_arguments_never_return_partial_match(self):
        self.register('example.com');self.register('other.example')
        with patch('seraph_platform.entity_identity.DOMAIN_SCAN_LIMIT',1):self.code('IDENTITY_NAMESPACE_LIMIT',lambda:self.lookup('example.com'))
        for limit in (0,101,True,'2'):self.code('INPUT_INVALID',lambda:self.lookup('example.com',limit=limit))
        self.code('IDENTITY_KEY_INVALID',lambda:self.lookup('https://example.com'))
    def test_recovery_read_barrier_applies_but_ordinary_frozen_snapshot_is_readable(self):
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.forgetting_catalog import ForgettingCatalog
        self.register('example.com');ScopeMaintenance(self.store).configure(self.admin,self.scope,frozen=True,expected_revision=0,reason='Fictional recovery',operation_id='freeze')
        self.assertEqual(self.lookup('example.com')['status'],'matched')
        api=ForgettingCatalog(self.store);r=api.export(self.admin,self.scope)
        api.arm(self.admin,self.scope,catalog=r['catalog'],expected_catalog_digest=r['catalog_digest'],reason='Fictional gate',operation_id='arm',confirm_read_barrier=True)
        self.code('SCOPE_RECOVERY_REQUIRED',lambda:self.lookup('example.com'))
    def test_read_only_delegated_tool_can_lookup_but_cannot_register_or_supply_identity(self):
        first=self.register('example.com');service=ToolService(self.store,[])
        credential=Credential('0'*64,self.agent.principal_id,frozenset([self.scope]),9999999999,permissions=frozenset(['read']))
        args=dict(scope_id=self.scope,namespace='domain',external_key='EXAMPLE.COM.')
        self.assertEqual(service.call(credential,'entity_identity_lookup',args)['items'][0]['entity_id'],first['entity_id'])
        self.code('INSUFFICIENT_SCOPE',lambda:service.call(credential,'entity_create',{**args,'type_key':'domain','name':'Domain','operation_id':'forbidden'}))
        self.code('INPUT_INVALID',lambda:service.call(credential,'entity_identity_lookup',{**args,'principal_id':self.admin.principal_id}))
        descriptor=next(t for t in service.descriptors() if t['name']=='entity_identity_lookup')
        self.assertEqual(set(descriptor['inputSchema']['required']),{'scope_id','namespace','external_key'})

    def test_later_creation_rechecks_a_previously_unique_read_snapshot(self):
        self.register('example.com');self.assertEqual(self.lookup('EXAMPLE.COM')['status'],'matched')
        self.legacy('Example.COM.');before=self.counts()
        self.code('IDENTITY_AMBIGUOUS',lambda:self.register('example.com'))
        self.assertEqual(self.counts(),before)
