"""Startup options reach native readers; invalid combinations do not open data."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from seraph_platform import service,web_server
from seraph_platform.read_payload_index import ReadPayloadIndex
from seraph_platform.read_evidence_index import ReadEvidenceIndex
import test_platform_service as fixtures


class ReadHostOptionsTests(unittest.TestCase):
    def test_missing_native_module_and_account_action_fail_before_data_access(self):
        for module,base in ((service,['--database','missing','--credentials','missing']),
                            (web_server,['serve','--database','missing']),
                            (web_server,['user-add','--database','missing','--username','admin'])):
            with self.subTest(entry=module.__name__,base=base),redirect_stderr(StringIO()):
                with patch('seraph_platform.numeric_kernel.import_module',side_effect=ImportError('Synthetic missing extension')),\
                     patch('seraph_platform.core.PlatformStore',side_effect=AssertionError('No database access')),\
                     patch.object(web_server,'PlatformStore',side_effect=AssertionError('No account/database access')):
                    with self.assertRaises(SystemExit) as error:module.main(base+['--enable-native-numeric'])
                self.assertEqual(error.exception.code,2)

    def test_both_entries_forward_only_explicit_native_host_option(self):
        from seraph_platform.numeric_kernel import NativeNumericKernel
        f=fixtures.ServiceTests();f.setUp();self.addCleanup(f.doCleanups);f.stop()
        for module,factory,base in (
            (service,'local_server',['--database',str(Path(f.temp.name)/'db'),'--credentials','unused']),
            (web_server,'website',['serve','--database',str(Path(f.temp.name)/'db'),
                 '--accounts',str(Path(f.temp.name)/'accounts.db'),'--origin','https://seraph.example'])):
            for enabled in (False,True):
                seen=[]
                def inspect(host,*args,**kwargs):
                    seen.append(True)
                    if enabled:self.assertIs(type(host.vectors.numeric_kernel),NativeNumericKernel)
                    else:self.assertIsNone(host.vectors.numeric_kernel)
                    self.assertIsNone(host.vectors.numeric_facts)
                    self.assertFalse(host.staged_semantic_reads)
                    self.assertIsNone(host.read_pool)
                    return SimpleNamespace(server_close=lambda:None)
                with self.subTest(entry=module.__name__,enabled=enabled),\
                     patch.object(NativeNumericKernel,'__init__',return_value=None) as load,\
                     patch.object(module,factory,side_effect=inspect),\
                     patch.object(module,'_serve_until_signal'),\
                     patch.object(service,'load_credentials',return_value=f.service.credentials):
                    self.assertIn(module.main(base+(['--enable-native-numeric'] if enabled else [])),(None,0))
                    self.assertEqual(load.call_count,int(enabled))
                self.assertEqual(seen,[True])
    def test_invalid_combinations_fail_before_database_or_account_access(self):
        for module,base in ((service,['--database','missing','--credentials','missing']),
                            (web_server,['serve','--database','missing'])):
            for flags in (['--enable-prepared-bodies'],['--enable-l2-source-refresh'],['--enable-staged-semantic-reads'],
                          ['--read-connections','1','--enable-l2-source-refresh','--enable-lexical-index']):
                with self.subTest(entry=module.__name__,flags=flags),redirect_stderr(StringIO()):
                    with patch('seraph_platform.core.PlatformStore',side_effect=AssertionError('No database access')),patch.object(web_server,'PlatformStore',side_effect=AssertionError('No database access')):
                        with self.assertRaises(SystemExit) as error:module.main(base+flags)
                    self.assertEqual(error.exception.code,2)

    def test_both_entrypoints_keep_defaults_and_forward_explicit_flags_to_native_pool(self):
        f=fixtures.ServiceTests();f.setUp();self.addCleanup(f.doCleanups);f.stop()
        source=f.store.record_source(f.owner,f.scope,system='fixture',external_id='host-options',content='Synthetic option source',operation_id='host-source')
        f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic option knowledge'},source_id=source['source_id'],source_revision=1,operation_id='host-fact')
        ReadPayloadIndex(f.store).rebuild();ReadEvidenceIndex(f.store).rebuild()
        credential=f.service.credentials[0]
        arguments={'scope_id':f.scope,'query':'Synthetic','layer':'L2','limit':50}
        expected=f.service.call(credential,'memory_search',arguments)
        for module,factory,base in (
            (service,'local_server',['--database',str(Path(f.temp.name)/'db'),'--credentials','unused']),
            (web_server,'website',['serve','--database',str(Path(f.temp.name)/'db'),'--accounts',str(Path(f.temp.name)/'accounts.db'),'--origin','https://seraph.example'])):
            for enabled in (False,True):
                seen=[]
                def inspect_host(host,*args,**kwargs):
                    seen.append(True)
                    self.assertEqual(host.prepared_bodies,enabled);self.assertEqual(host.l2_source_refresh,enabled)
                    self.assertEqual(host.staged_semantic_reads,enabled)
                    actual=host.call(credential,'memory_search',arguments)
                    self.assertEqual(actual,expected)
                    if enabled:
                        self.assertIsNotNone(host.read_pool)
                        reader,child=host.read_pool._idle[0]
                        self.assertTrue(child.prepared_bodies);self.assertTrue(child.l2_source_refresh)
                        self.assertEqual(child.retrieval._source_refresh.statistics()['captures'],1)
                        self.assertEqual(host.call(credential,'memory_search',arguments),expected)
                        self.assertEqual(child.retrieval._source_refresh.statistics()['hits'],1)
                        self.assertEqual(reader.db.total_changes,0)
                    else:self.assertIsNone(host.read_pool)
                    return SimpleNamespace(server_close=lambda:host.read_pool.close() if host.read_pool else None)
                flags=['--read-connections','1','--enable-prepared-bodies','--enable-l2-source-refresh','--enable-staged-semantic-reads'] if enabled else []
                with self.subTest(entry=module.__name__,enabled=enabled),patch.object(module,factory,side_effect=inspect_host),patch.object(module,'_serve_until_signal'),patch.object(service,'load_credentials',return_value=f.service.credentials):
                    self.assertIn(module.main(base+flags),(None,0))
                self.assertEqual(seen,[True])

    def test_real_cli_http_rechecks_source_updates_and_revocation_in_all_enabled_modes(self):
        from contextlib import closing
        import http.client,json,signal
        from seraph_platform import PlatformStore
        from seraph_platform.retrieval import Retrieval
        import test_service_shutdown as process_fixture
        for prepared,refresh in ((True,False),(False,True),(True,True)):
            with self.subTest(prepared=prepared,refresh=refresh):
                h=process_fixture.ServiceShutdownTests();h.setUp();self.addCleanup(h.doCleanups)
                f=h.f
                with closing(PlatformStore(f.path)) as writer:
                    source=writer.record_source(f.admin,f.scope,system='fixture',external_id='cli-source',content='Synthetic HTTP source',operation_id='seed-source')
                    claim=writer.create_assertion(f.admin,f.scope,body={'text':'Synthetic CLI knowledge'},source_id=source['source_id'],source_revision=1,operation_id='seed-claim')
                    ReadPayloadIndex(writer).rebuild();ReadEvidenceIndex(writer).rebuild()
                    child=h.start(read_connections=1,read_execution_slots=1,prepared_bodies=prepared,source_refresh=refresh)
                    def call(name,scope=None,**args):
                        with closing(http.client.HTTPConnection('127.0.0.1',h.port,timeout=5)) as connection:
                            connection.request('POST','/v1/tools/call',json.dumps({'name':name,'arguments':{'scope_id':scope or f.scope,**args}}),{'Content-Type':'application/json','Authorization':'Bearer '+h.token})
                            response=connection.getresponse();return response.status,json.loads(response.read())
                    status,body=call('memory_capabilities')
                    self.assertEqual(status,200)
                    runtime=body['result']['read_runtime']
                    self.assertEqual(runtime['prepared_bodies'],prepared);self.assertEqual(runtime['l2_source_refresh'],refresh)
                    def compare(total):
                        before=writer.db.total_changes
                        expected=Retrieval(writer).search(f.agent,f.scope,query='Synthetic',layer='L2',limit=50)
                        for _ in range(2):
                            status,body=call('memory_search',query='Synthetic',layer='L2',limit=50)
                            self.assertEqual(status,200);self.assertEqual(body['result'],expected)
                            self.assertEqual(body['result']['total'],total)
                        self.assertEqual(writer.db.total_changes,before)
                    compare(1)
                    writer.record_source(f.admin,f.scope,system='fixture',external_id='cli-source',content='Synthetic revised source',expected_revision=1,operation_id='revise-source')
                    compare(0)
                    restored=writer.create_assertion(f.admin,f.scope,body={'text':'Synthetic CLI knowledge'},source_id=source['source_id'],source_revision=2,operation_id='renew-support')
                    self.assertEqual(restored['assertion_id'],claim['assertion_id']);compare(1)
                    self.assertEqual(call('memory_search',scope=f.private,query='Synthetic')[0],404)
                    writer.set_grants(f.admin,f.agent.principal_id,f.scope,[])
                    status,body=call('memory_search',query='Synthetic')
                    self.assertEqual(status,404);self.assertEqual(body['error'],'NOT_FOUND')
                    child.send_signal(signal.SIGTERM);h.stopped(child)

    def test_real_web_cli_login_and_logout_keep_refreshed_reads_authenticated(self):
        from contextlib import closing
        import http.client,json,os,secrets,signal,subprocess,sys,time
        from seraph_platform import PlatformStore
        from seraph_platform.retrieval import Retrieval
        from seraph_platform.web_auth import WebAccounts
        import test_service_shutdown as process_fixture
        h=process_fixture.ServiceShutdownTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f
        password=secrets.token_urlsafe(24);account_file=h.folder/'web-accounts.db'
        with closing(WebAccounts(account_file)) as accounts:
            accounts.create('reader',password,principal_id=f.agent.principal_id,scope_ids=[f.scope])
        with closing(PlatformStore(f.path)) as writer:
            source=writer.record_source(f.admin,f.scope,system='fixture',external_id='web-cli',content='Synthetic webpage evidence',operation_id='web-seed')
            writer.create_assertion(f.admin,f.scope,body={'text':'Synthetic webpage knowledge'},source_id=source['source_id'],source_revision=1,operation_id='web-claim')
            ReadPayloadIndex(writer).rebuild();ReadEvidenceIndex(writer).rebuild()
            site=os.environ.get('SERAPH_PLATFORM_TEST_SITE',str(process_fixture.fixtures.ROOT))
            code='import sys;sys.path.insert(0,sys.argv.pop(1));from seraph_platform.web_server import main;raise SystemExit(main())'
            child=subprocess.Popen([sys.executable,'-I','-B','-c',code,site,'serve','--database',str(f.path),'--accounts',str(account_file),'--origin','https://seraph.example','--port',str(h.port),'--read-connections','1','--enable-prepared-bodies','--enable-l2-source-refresh'],cwd=h.folder,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            h.children.append(child)
            def request(path,body=None,token=None,csrf=None):
                with closing(http.client.HTTPConnection('127.0.0.1',h.port,timeout=5)) as connection:
                    headers={'Host':'seraph.example'}
                    if body is not None:headers.update({'Content-Type':'application/json','Origin':'https://seraph.example'})
                    if token:headers['Cookie']=web_server.COOKIE+'='+token
                    if csrf:headers['X-CSRF-Token']=csrf
                    connection.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),headers)
                    response=connection.getresponse();return response.status,json.loads(response.read()),dict(response.getheaders())
            deadline=time.monotonic()+8
            while True:
                self.assertIsNone(child.poll(),'Web process exited before readiness')
                try:
                    self.assertEqual(request('/api/session')[0],401);break
                except OSError:
                    self.assertLess(time.monotonic(),deadline);time.sleep(.02)
            status,_,headers=request('/auth/login',{'username':'reader','password':password});self.assertEqual(status,200)
            token=headers['Set-Cookie'].split(';')[0].split('=',1)[1]
            status,session,_=request('/api/session',token=token);self.assertEqual(status,200);csrf=session['csrf']
            payload={'name':'memory_search','arguments':{'scope_id':f.scope,'query':'Synthetic','layer':'L2','limit':50}}
            for total in (1,0):
                expected=Retrieval(writer).search(f.agent,f.scope,query='Synthetic',layer='L2',limit=50)
                self.assertEqual(expected['total'],total)
                for _ in range(2):
                    status,body,_=request('/api/call',payload,token,csrf)
                    self.assertEqual(status,200);self.assertEqual(body['result'],expected)
                if total:writer.record_source(f.admin,f.scope,system='fixture',external_id='web-cli',content='Synthetic changed evidence',expected_revision=1,operation_id='web-change')
            self.assertEqual(request('/api/call',payload,token=token)[0],403)
            self.assertEqual(request('/auth/logout',{},token,csrf)[0],200)
            self.assertEqual(request('/api/call',payload,token,csrf)[0],401)
            child.send_signal(signal.SIGTERM);h.stopped(child)
