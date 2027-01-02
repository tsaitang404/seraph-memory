import hashlib
import json
import secrets
import unittest
import test_platform_service as fixtures
from seraph_platform.client import PlatformClient, ClientError
from seraph_platform.hermes_adapter import NativeHermesProvider
from seraph_platform.service import Credential


class HermesAdapterTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ServiceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = PlatformClient(f'http://127.0.0.1:{self.fixture.server.server_port}',
                                    self.fixture.scope, 'secret://agent', lambda _: self.fixture.token)
        self.provider = NativeHermesProvider(self.client)

    def call(self, name, **arguments):
        value = json.loads(self.provider.handle_tool_call('seraph_' + name, arguments))
        self.assertNotIn('error', value)
        return value['result']

    def test_full_live_catalog_adapts_with_migration_target_identity(self):
        fixture = self.fixture
        token = secrets.token_urlsafe(32)
        owner = Credential(hashlib.sha256(token.encode()).hexdigest(),
                           fixture.owner.principal_id, frozenset({fixture.scope}),
                           fixture.now + 3600)
        fixture.service.credentials = (*fixture.service.credentials, owner)
        client = PlatformClient(f'http://127.0.0.1:{fixture.server.server_port}',
                                fixture.scope, 'secret://owner', lambda _: token)
        raw = client.tools()['tools']
        registered = set(fixture.service.tools)
        self.assertEqual(len(registered), 415)
        self.assertIn('observability_snapshot', registered)
        # The general Hermes credential must not inherit either project channel.
        project_only = {name for name in registered
                        if name.startswith(('agent_memory_', 'agent_skill_')) or name == 'get_skill'}
        self.assertEqual(len(project_only), 20)
        visible = {tool['name'] for tool in raw}
        self.assertTrue(project_only.isdisjoint(visible))
        self.assertEqual(visible, {tool['name'] for tool in fixture.service.native_descriptors(owner)})
        self.assertEqual(len(raw), len(visible))
        provider = NativeHermesProvider(client)
        provider.initialize('full-catalog')
        schemas = provider.get_tool_schemas()
        self.assertEqual(len(schemas), len(raw))
        by_name = {schema['name']: schema['parameters'] for schema in schemas}
        for name in ('preview', 'apply'):
            schema = by_name['seraph_hermes_instance_migration_' + name]
            self.assertIn('worker_principal_id', schema['required'])
            self.assertNotIn('principal_id', schema['properties'])
            self.assertNotIn('scope_id', schema['properties'])
        self.assertTrue(all({'session', 'principal_id', 'scope_id'}.isdisjoint(
            schema['parameters']['properties']) for schema in schemas))
        self.assertEqual(json.loads(provider.handle_tool_call(
            'seraph_hermes_instance_migration_preview',
            {'principal_id': fixture.owner.principal_id})), {'error': 'CLIENT_ARGUMENTS'})

    def test_lifecycle_native_write_replay_and_prefetch_boundary(self):
        self.assertEqual(self.provider.system_prompt_block(), '')
        self.provider.initialize('synthetic-session')
        schemas = self.provider.get_tool_schemas()
        self.assertTrue(schemas)
        for schema in schemas:
            self.assertNotIn('scope_id', schema['parameters']['properties'])
            self.assertNotIn('scope_id', schema['parameters']['required'])
        schemas.clear()
        self.assertTrue(self.provider.get_tool_schemas())
        args = dict(system='agent.fixture', external_id='1', content='Synthetic fact', operation_id='source')
        source = self.call('source_record', **args)
        self.assertEqual(source, self.call('source_record', **args))
        fact = self.call('assertion_create', body={'text':'Synthetic fact'}, source_id=source['source_id'],
                         source_revision=1, operation_id='fact')
        self.assertEqual(self.call('memory_search', query='Synthetic')['items'][0]['assertion_id'], fact['assertion_id'])
        # L2 candidates are not silently injected as accepted L3 knowledge.
        self.assertEqual(self.provider.prefetch('Synthetic'), '')
        self.assertIn('L2 is candidate', self.provider.system_prompt_block())
        self.assertEqual(json.loads(self.provider.handle_tool_call('fact_store', {})), {'error':'CLIENT_UNKNOWN_TOOL'})
        self.assertEqual(json.loads(self.provider.handle_tool_call('seraph_memory_search',
            {'query':'Synthetic','scope_id':self.fixture.private})), {'error':'CLIENT_ARGUMENTS'})

    def test_context_tools_and_guidance_use_existing_authenticated_transport(self):
        from seraph_platform.cache import MemoryCache
        f=self.fixture
        cache=MemoryCache(f.store).create(f.owner,f.scope,name='memory/AGENT.md',content='Synthetic working cache',auto_compress=False,operation_id='agent-context-cache')['cache_id']
        self.provider.initialize('context-session')
        prompt=self.provider.system_prompt_block()
        self.assertIn('seraph_memory_capabilities',prompt)
        self.assertIn('seraph_memory_context_build',prompt)
        self.assertIn('not tokens',prompt);self.assertIn('L2 candidates opt-in',prompt)
        self.assertIn('Refresh before reuse',prompt)
        schemas=self.provider.get_tool_schemas()
        context_schema=next(s for s in schemas if s['name']=='seraph_memory_context_build')
        self.assertNotIn('scope_id',context_schema['parameters']['properties'])
        source=self.call('source_record',system='fixture',external_id='context',content='Synthetic candidate context',operation_id='agent-context-source')
        self.call('assertion_create',body={'text':'Synthetic candidate context'},source_id=source['source_id'],source_revision=1,operation_id='agent-context-fact')
        before=f.store.db.total_changes
        capabilities=self.call('memory_capabilities')
        self.assertFalse(capabilities['permissions_authorized_now']['accept'])
        args=dict(task='Synthetic',cache_ids=[cache],include_profile=False,budget_chars=128)
        result=self.call('memory_context_build',**args)
        self.assertEqual([item['section'] for item in result['items']],['L1'])
        expanded=self.call('memory_context_build',**args,include_l2=True)
        self.assertEqual([item['section'] for item in expanded['items']],['L1','L2'])
        self.assertTrue(expanded['items'][1]['needs_verification'])
        self.assertFalse(expanded['agent_load_confirmed'])
        self.assertEqual(self.provider.prefetch('Synthetic'),'')
        self.assertEqual(f.store.db.total_changes,before)
        denied=json.loads(self.provider.handle_tool_call('seraph_memory_context_build',{**args,'scope_id':f.private}))
        self.assertEqual(denied,{'error':'CLIENT_ARGUMENTS'})

    def test_hybrid_guidance_requires_descriptor_and_never_changes_default_prefetch(self):
        self.provider.initialize('hybrid-guidance');prompt=self.provider.system_prompt_block()
        self.assertIn('seraph_memory_hybrid_search',prompt);self.assertIn('Do not enable semantic calls from implicit memory hooks',prompt)
        real=self.client
        class OlderClient:
            def tools(self):
                result=real.tools();return {**result,'tools':[t for t in result['tools'] if t['name']!='memory_hybrid_search']}
        provider=NativeHermesProvider(OlderClient());provider.initialize('no-hybrid')
        self.assertNotIn('seraph_memory_hybrid_search',provider.system_prompt_block())

    def test_context_guidance_is_not_advertised_for_older_tool_catalog(self):
        real=self.client
        class OlderClient:
            def tools(self):
                result=real.tools()
                return {**result,'tools':[t for t in result['tools'] if t['name'] not in ('memory_capabilities','memory_context_build')]}
        provider=NativeHermesProvider(OlderClient());provider.initialize('older-context-catalog')
        self.assertNotIn('seraph_memory_capabilities',provider.system_prompt_block())
        self.assertNotIn('seraph_memory_context_build',provider.system_prompt_block())
        self.assertIn('L2 is candidate',provider.system_prompt_block())

    def test_verification_guidance_requires_complete_tool_descriptors(self):
        real=self.client
        class OlderClient:
            def tools(self):
                result=real.tools()
                return {**result,'tools':[t for t in result['tools'] if t['name']!='verification_context']}
        provider=NativeHermesProvider(OlderClient())
        provider.initialize('older-descriptors')
        self.assertNotIn('seraph_verification_context',provider.system_prompt_block())
        self.assertIn('L2 is candidate',provider.system_prompt_block())

    def test_verification_tools_over_http_preserve_proposal_and_permission_boundary(self):
        f=self.fixture;self.provider.initialize('verification-session')
        self.assertNotIn('seraph_verification_context',self.provider.system_prompt_block())
        source=self.call('source_record',system='fixture',external_id='verification',content='Fictional archived evidence',operation_id='verification-source')
        fact=self.call('assertion_create',body={'text':'Fictional claim'},source_id=source['source_id'],source_revision=1,operation_id='verification-claim')
        feedback=self.call('knowledge_feedback',assertion_id=fact['assertion_id'],assertion_revision=1,kind='uncertain',reason='Inspect evidence',operation_id='verification-feedback')
        listed=self.call('verification_list',assertion_id=fact['assertion_id'],stage='verify',state='queued',limit=1)
        self.assertEqual(listed['items'][0]['id'],feedback['verification_job_id'])
        self.assertFalse(listed['current_inputs_checked'])
        self.assertEqual(json.loads(self.provider.handle_tool_call('seraph_verification_claim',{})),{'error':'CLIENT_UNKNOWN_TOOL'})
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','work'])
        self.provider.initialize('verification-session')
        self.assertIn('seraph_verification_context',self.provider.system_prompt_block())
        job=self.call('verification_claim')
        self.assertEqual(job['id'],feedback['verification_job_id'])
        context=self.call('verification_context',job_id=job['id'])
        self.assertTrue(context['task_versions_current'])
        self.assertEqual(context['assertion']['assertion_id'],fact['assertion_id'])
        args=dict(job_id=job['id'],fencing_token=job['fencing_token'],outcome='uncertain',confidence=.2,evidence=[{'source_id':source['source_id'],'source_revision':1}],reason='Insufficient independent evidence')
        denied=json.loads(self.provider.handle_tool_call('seraph_verification_report',{**args,'apply_assessment':True}))
        self.assertEqual(denied,{'error':'CLIENT_REMOTE_ERROR'})
        proposed=self.call('verification_report',**args)
        self.assertEqual(proposed,self.call('verification_report',**args))
        self.assertFalse(proposed['result']['applied'])
        self.assertEqual(self.call('knowledge_review_get',assertion_id=fact['assertion_id'])['status'],'needs_review')
        self.assertEqual(self.call('memory_search',query='Fictional')['total'],0)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)

        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write'])
        self.assertEqual(json.loads(self.provider.handle_tool_call('seraph_verification_claim',{})),{'error':'CLIENT_REMOTE_ERROR'})
        self.provider.initialize('verification-session')
        self.assertNotIn('seraph_verification_context',self.provider.system_prompt_block())
        self.assertEqual(json.loads(self.provider.handle_tool_call('seraph_verification_claim',{})),{'error':'CLIENT_UNKNOWN_TOOL'})

    def test_expired_session_reinitialization_fails_closed(self):
        self.assertTrue(self.provider.is_available())
        self.fixture.now += 3601
        self.assertFalse(self.provider.is_available())
        self.assertEqual(self.provider.system_prompt_block(), '')
        self.assertEqual(self.provider.prefetch('anything'), '')
        with self.assertRaises(ClientError):
            self.provider.get_tool_schemas()
        self.assertEqual(json.loads(self.provider.handle_tool_call('seraph_memory_search', {})),
                         {'error':'CLIENT_NOT_INITIALIZED'})

    def test_implicit_hooks_do_not_upload_transcripts(self):
        self.provider.initialize('synthetic-session')
        before = self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        self.provider.sync_turn('private user text', 'private assistant text')
        self.provider.on_session_end([{'content':'private transcript'}])
        self.provider.on_memory_write('add', 'user', 'private profile')
        self.assertEqual(before, self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0])

    def test_opt_in_archive_survives_ambiguous_response_and_replay(self):
        real = self.client
        class AmbiguousClient:
            lost = True
            def tools(self):
                return real.tools()
            def call(self, name, args):
                result = real.call(name, args)
                if self.lost:
                    self.lost = False
                    raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        provider = NativeHermesProvider(AmbiguousClient(), archive_sessions=True, producer_id='hermes-fixture')
        provider.initialize('session-1')
        transcript = [{'role':'user', 'content':'Synthetic memory with Chinese 中文'}]
        with self.assertRaises(ClientError):
            provider.on_session_end(transcript)
        self.assertEqual(provider.archive_status(), {'state':'failed','error':'CLIENT_TRANSPORT_ERROR'})
        provider.on_session_end(transcript)
        first = provider.archive_status()
        self.assertEqual(first['state'], 'stored')
        self.assertTrue(provider.is_available())
        provider.on_session_end(transcript)
        self.assertEqual(first, provider.archive_status())
        self.assertEqual(self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0], 1)
        transcript.append({'role':'assistant','content':'Synthetic response'})
        provider.on_session_end(transcript)
        self.assertNotEqual(first['source_id'], provider.archive_status()['source_id'])
        original = self.fixture.store.db.execute('SELECT content FROM source_revisions WHERE source_id=?',
                                                (first['source_id'],)).fetchone()[0]
        self.assertEqual(len(json.loads(original)['messages']), 1)
        self.assertEqual(self.fixture.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0], 0)

    def test_archive_rejects_invalid_secret_and_oversized_without_writes(self):
        provider = NativeHermesProvider(self.client, archive_sessions=True, producer_id='fixture')
        provider.initialize('session')
        for messages, error in [([{'content':'password: synthetic-value'}], 'CLIENT_TRANSCRIPT_CREDENTIAL'),
                                ([{'content':'x'*240000}], 'CLIENT_TRANSCRIPT_TOO_LARGE'),
                                ({'not':'messages'}, 'CLIENT_TRANSCRIPT_INVALID')]:
            with self.assertRaises(ClientError) as caught:
                provider.on_session_end(messages)
            self.assertEqual(caught.exception.code, error)
            self.assertEqual(provider.archive_status()['state'], 'failed')
        self.assertEqual(self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0], 0)

    def test_session_switch_rebinds_archive_and_precompression_keeps_original(self):
        provider = NativeHermesProvider(self.client,archive_sessions=True,producer_id='fixture')
        provider.initialize('first-session')
        messages = [{'role':'user','content':'Synthetic precompression memory'}]
        self.assertEqual(provider.on_pre_compress(messages),'')
        first = provider.archive_status()['source_id']
        provider.on_session_switch('second-session',parent_session_id='first-session')
        provider.on_session_end(messages)
        self.assertNotEqual(first,provider.archive_status()['source_id'])
        with self.assertRaises(ClientError):
            provider.on_session_switch('')

    def test_registration_before_initialize_and_disabled_checkpoint(self):
        self.assertTrue(self.provider.get_tool_schemas())
        self.assertEqual(self.provider.pre_compress_checkpoint_api_version,1)
        with self.assertRaises(ClientError) as caught:
            self.provider.on_pre_compress([{'content':'Synthetic'}],require_checkpoint=True)
        self.assertEqual(caught.exception.code,'CLIENT_CHECKPOINT_DISABLED')


if __name__ == '__main__':
    unittest.main()
