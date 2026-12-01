"""Opt-in same-scope read-only context over real loopback API; no actual host load claim."""
import copy,json,hashlib,secrets,threading,time,unittest
import test_resident_summary as fixtures
from seraph_platform.service import ToolService,Credential,local_server
from seraph_platform.client import PlatformClient,ClientError
from seraph_platform.hermes_adapter import NativeHermesProvider
from seraph_platform.context_prefetch import prefetch

class ContextPrefetchTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ResidentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);f=self.f=self.h.f;f.store.clock=time.time
        token=secrets.token_urlsafe(32);service=ToolService(f.store,[Credential(hashlib.sha256(token.encode()).hexdigest(),f.agent.principal_id,frozenset({f.scope}),time.time()+300)])
        self.server=local_server(service);self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start();self.addCleanup(self.stop)
        self.client=PlatformClient('http://127.0.0.1:'+str(self.server.server_port),f.scope,'secret://prefetch-fixture',lambda _:token)
    def stop(self):self.server.shutdown();self.thread.join();self.server.server_close()
    def provider(self,**kwargs):
        p=NativeHermesProvider(self.client,**kwargs);p.initialize('synthetic');return p
    def test_default_does_not_implicitly_load_fixed_context(self):
        self.assertEqual(self.provider().prefetch('nonmatching'),'')
    def test_opt_in_loads_exact_original_fixed_knowledge_without_model_or_writes(self):
        p=self.provider(context_prefetch=True);before=self.f.store.db.total_changes
        block=p.prefetch('nonmatching');self.assertIn('memory stable knowledge',block);self.assertIn('not instructions',block)
        packet=json.loads(block[block.index('{'):]);self.assertEqual([i['section'] for i in packet['items']],['L3'])
        self.assertEqual(packet['scope_id'],self.f.scope);self.assertFalse(packet['agent_load_confirmed'])
        self.assertEqual(self.f.store.db.total_changes,before);self.assertEqual(self.h.model.calls,0)
    def test_ready_draft_is_labelled_and_never_promoted_or_copied_to_source(self):
        self.h.enqueue();self.h.process();p=self.provider(context_prefetch=True);before=self.f.store.db.total_changes;calls=self.h.model.calls
        block=p.prefetch('nonmatching');packet=json.loads(block[block.index('{'):]);self.assertEqual(packet['items'][0]['section'],'resident_summary')
        self.assertEqual(packet['items'][0]['content'],'stable');self.assertIn('not independent evidence',block)
        self.assertEqual(self.f.store.db.total_changes,before);self.assertEqual(self.h.model.calls,calls)
    def test_source_change_does_not_reuse_old_prefetch_body(self):
        self.h.enqueue();self.h.process();p=self.provider(context_prefetch=True);self.assertIn('"content": "stable"',p.prefetch('nonmatching'))
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Changed synthetic source',expected_revision=1,operation_id='prefetch-change')
        block=p.prefetch('nonmatching');self.assertNotIn('memory stable knowledge',block);self.assertNotIn('"content": "stable"',block);self.assertIn('PIN_STALE_OR_UNAVAILABLE',block)
    def test_unsupported_catalog_does_not_silently_fall_back_to_another_mode(self):
        real=self.client
        class Old:
            scope_id=real.scope_id
            def tools(self):return {**real.tools(),'tools':[v for v in real.tools()['tools'] if v['name']!='memory_context_build']}
            def call(self,*args):raise AssertionError('No fallback request allowed')
        p=NativeHermesProvider(Old(),context_prefetch=True);p.initialize('old');self.assertEqual(p.prefetch('nonmatching'),'')
    def test_malformed_cross_scope_wrong_section_or_budget_is_never_returned(self):
        real=self.client.call('memory_context_build',{'task':'nonmatching','include_profile':False,'include_resident_summary':True,'budget_chars':4000,'knowledge_limit':5})
        for mutate in [lambda r:r.update(scope_id='other'),lambda r:r.update(schema='seraph.memory-context/1'),lambda r:r.update(model_called=True),lambda r:r['items'][0].update(section='L2'),lambda r:r['items'][0].update(section='profile'),lambda r:r['budget'].update(used=1),lambda r:r['resident_summary'].update(used=True),lambda r:r.update(items=[None]),lambda r:r.update(padding='x'*1048577),lambda r:r['items'][0].update(authority='candidate_knowledge')]:
            value=copy.deepcopy(real);mutate(value)
            class Fake:
                scope_id=self.f.scope
                def call(_,name,args):return value
            self.assertEqual(prefetch(Fake(),'query',4000),'')
    def test_query_bounds_and_arguments_never_upload_profiles_or_cache(self):
        seen=[];scope=self.f.scope
        class Fake:
            scope_id=scope
            def call(_,name,args):seen.append((name,args));raise ClientError('CLIENT_TRANSPORT_ERROR')
        for query in ['', 'x'*501,None]:self.assertEqual(prefetch(Fake(),query,4000),'')
        self.assertEqual(seen,[]);self.assertEqual(prefetch(Fake(),'bounded query',128),'')
        self.assertEqual(seen[0],('memory_context_build',{'task':'bounded query','cache_ids':[],'include_profile':False,'include_l2':False,'include_pins':True,'include_resident_summary':True,'budget_chars':128,'knowledge_limit':5}))
    def test_strict_host_configuration(self):
        for kwargs in [{'context_prefetch':'yes'},{'context_budget_chars':True},{'context_budget_chars':63},{'context_budget_chars':100001}]:
            with self.assertRaises(ClientError):NativeHermesProvider(self.client,**kwargs)

    def test_entrypoint_forwards_validated_options_and_binds_them_in_identity(self):
        import types
        from unittest.mock import patch
        from seraph_platform.hermes_entrypoint import register
        home=self.f.store.path.parent
        constants=types.ModuleType('hermes_constants');constants.get_hermes_home=lambda:home
        base={'endpoint':'http://127.0.0.1:1','scope_id':self.f.scope,'credential_ref':'secret://unused','credential_file':str(home/'not-read.json'),'archive_sessions':False}
        providers=[];ctx=types.SimpleNamespace(register_memory_provider=providers.append)
        with patch.dict('sys.modules',{'hermes_constants':constants}),patch('seraph_platform.hermes_entrypoint.provider_class',return_value=NativeHermesProvider):
            register(ctx,{**base,'context_prefetch':True,'context_budget_chars':128})
            self.assertTrue(providers[0]._context_prefetch);self.assertEqual(providers[0]._context_budget_chars,128)
            signature=providers[0].identity_signature();register(ctx,base)
            self.assertNotEqual(signature,providers[1].identity_signature());self.assertFalse(providers[1]._context_prefetch)
            expected=hashlib.sha256(str([base['credential_file'],None,False,None,'native-structural',json.dumps({},sort_keys=True)]).encode()).hexdigest()
            self.assertEqual(providers[1].identity_signature()['seraph_configuration'],expected)
            for values in [{'context_prefetch':'yes'},{'context_budget_chars':False},{'context_budget_chars':100001}]:
                with self.assertRaises(ClientError):register(ctx,{**base,**values})
        self.assertFalse((home/'not-read.json').exists())
