"""Synthetic scoped Agent context; composition never writes or calls models."""
from test_retrieval import RetrievalTests
from seraph_platform import PlatformError, Session
from seraph_platform.context import MemoryContext
from seraph_platform.cache import MemoryCache
from seraph_platform.profiles import Profiles


class ContextTests(RetrievalTests):
    def setUp(self):
        super().setUp();self.context=MemoryContext(self.store)

    def build(self,**kwargs):return self.context.build(self.agent,self.scope,task='memory',**kwargs)

    def test_l3_first_and_l2_is_explicit_with_exact_versions_and_no_writes(self):
        accepted,_=self.add('memory accepted')
        self.store.accept(self.admin,self.scope,accepted['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accept-context')
        draft,_=self.add('memory candidate')
        before=self.store.db.total_changes
        default=self.build();expanded=self.build(include_l2=True)
        self.assertEqual([r['ref']['assertion_id'] for r in default['items']],[accepted['assertion_id']])
        self.assertEqual(len(expanded['items']),2)
        candidate=next(r for r in expanded['items'] if r['ref']['assertion_id']==draft['assertion_id'])
        self.assertEqual(candidate['section'],'L2');self.assertTrue(candidate['needs_verification'])
        self.assertIsNone(candidate['confidence']);self.assertFalse(expanded['model_called'])
        self.assertFalse(expanded['agent_load_confirmed']);self.assertFalse(expanded['host_files_changed'])
        self.assertEqual(self.store.db.total_changes,before)

    def test_l3_accepted_revision_and_l2_draft_are_not_collapsed(self):
        fact,source=self.add('memory accepted version')
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accepted-version')
        self.store.revise_assertion(self.admin,self.scope,fact['assertion_id'],body={'text':'memory draft version'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic draft',operation_id='draft-version')
        result=self.build(include_l2=True)
        self.assertEqual([(r['section'],r['ref']['revision']) for r in result['items']],[('L3',1),('L2',2)])
        self.assertEqual(result['items'][0]['content'],'memory accepted version')
        self.assertEqual(result['items'][1]['content'],'memory draft version')

    def test_budget_omits_whole_cache_and_does_not_truncate_next_record(self):
        caches=MemoryCache(self.store)
        first=caches.create(self.admin,self.scope,name='large.md',content='x'*80,capacity_chars=200,auto_compress=False,operation_id='large')['cache_id']
        second=caches.create(self.admin,self.scope,name='small.md',content='small',capacity_chars=200,auto_compress=False,operation_id='small')['cache_id']
        before=self.store.db.total_changes
        result=self.build(cache_ids=[first,second],budget_chars=64)
        self.assertEqual(result['omitted'][0]['ref']['cache_id'],first)
        self.assertEqual(result['omitted'][0]['reason'],'CHARACTER_BUDGET')
        self.assertEqual(result['items'][0]['content'],'small')
        self.assertEqual(result['budget']['used'],5)
        self.assertFalse(result['budget_selection_complete'])
        self.assertEqual(self.store.db.total_changes,before)

    def test_caller_profile_private_override_and_configuration_are_separate(self):
        profiles=Profiles(self.store)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])
        preset=profiles.create(self.admin,self.scope,name='Context profile',description='',operation_id='context-preset')['preset_id']
        base=dict(preset_id=preset,path='USER.md',category='user',enabled=True,load_order=0)
        profiles.file_create(self.admin,self.scope,**base,visibility='shared',content='Shared rules',operation_id='shared-file')
        profiles.file_create(self.agent,self.scope,**base,visibility='private',content='Caller private rules',operation_id='private-file')
        profiles.select(self.agent,self.scope,preset_id=preset,expected_revision=0,expected_preset_revision=3,reason='Select',operation_id='select-context')
        before=self.store.db.total_changes
        result=self.build()
        self.assertEqual([r['content'] for r in result['items']],['Caller private rules'])
        self.assertEqual(result['items'][0]['authority'],'user_configuration')
        self.assertFalse(result['items'][0]['truth_assessed'])
        self.assertEqual(self.build(include_profile=False)['items'],[])
        self.assertEqual(self.store.db.total_changes,before)

    def test_another_agent_never_inherits_private_profile_selection(self):
        profiles=Profiles(self.store)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])
        preset=profiles.create(self.agent,self.scope,name='Private choice',description='',operation_id='private-preset')['preset_id']
        profiles.file_create(self.agent,self.scope,preset_id=preset,path='SOUL.md',category='identity',visibility='private',content='Caller private style',enabled=True,load_order=0,operation_id='private-style')
        profiles.select(self.agent,self.scope,preset_id=preset,expected_revision=0,expected_preset_revision=2,reason='Choose',operation_id='choose-private')
        other=Session(self.store.provision_principal(self.admin,'Other Agent'))
        self.store.set_grants(self.admin,other.principal_id,self.scope,['read'])
        before=self.store.db.total_changes
        result=self.context.build(other,self.scope,task='memory')
        self.assertIsNone(result['profile']['selection']['preset_id'])
        self.assertEqual(result['items'],[])
        self.assertNotIn('Caller private style',str(result))
        self.assertEqual(self.store.db.total_changes,before)

    def test_cache_credential_lines_masked_and_current_version_refreshed(self):
        caches=MemoryCache(self.store)
        first=caches.create(self.admin,self.scope,name='work.md',content='memory\npassword=synthetic-secret-value',capacity_chars=200,auto_compress=False,operation_id='work')['cache_id']
        result=self.build(cache_ids=[first]);self.assertTrue(result['items'][0]['credential_lines_masked'])
        self.assertNotIn('synthetic-secret-value',str(result))
        caches.write(self.admin,self.scope,first,content='memory changed',expected_revision=1,reason='Synthetic edit',operation_id='work-edit')
        refreshed=self.build(cache_ids=[first])
        self.assertEqual(refreshed['items'][0]['ref']['revision'],2)
        self.assertNotEqual(result['context_digest'],refreshed['context_digest'])
        self.assertTrue(refreshed['requires_refresh_before_reuse'])

    def test_invalid_input_and_cross_scope_cache_are_rejected(self):
        cache=MemoryCache(self.store).create(self.admin,self.scope,name='private.md',content='memory',auto_compress=False,operation_id='scoped')['cache_id']
        private=self.store.create_scope(self.admin,'Other')
        for kwargs in ({'budget_chars':True},{'include_l2':1},{'cache_ids':[cache,cache]},{'knowledge_limit':0}):
            with self.subTest(kwargs=kwargs),self.assertRaises(PlatformError):self.build(**kwargs)
        with self.assertRaises(PlatformError):self.context.build(self.admin,private,task='memory',cache_ids=[cache])

    def test_changed_evidence_source_is_not_recalled_in_new_context(self):
        fact,source=self.add('memory from original source')
        self.assertEqual(len(self.build(include_l2=True)['items']),1)
        self.store.record_source(self.admin,self.scope,system='test',external_id='1',content='Replacement source',expected_revision=1,operation_id='replace-context-evidence')
        before=self.store.db.total_changes
        result=self.build(include_l2=True)
        self.assertEqual(result['items'],[])
        self.assertNotIn(fact['assertion_id'],str(result))
        self.assertEqual(self.store.db.total_changes,before)

    def test_search_page_limit_is_reported_not_claimed_complete(self):
        self.add('memory first');self.add('memory second')
        result=self.build(include_l2=True,knowledge_limit=1)
        layer=next(s for s in result['searches'] if s['layer']=='L2')
        self.assertTrue(layer['more_available']);self.assertEqual(layer['total'],2)
        self.assertEqual(len(result['items']),1)


def load_tests(loader,tests,pattern):
    import unittest
    return unittest.TestSuite(ContextTests(name) for name in ContextTests.__dict__ if name.startswith('test_'))
