"""Authenticated native L1 MCP contracts and old-version compatibility."""
import copy
import http.client
import json
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.tool_outputs import metadata,validate,_matches
import test_platform_service as fixtures


class L1OutputTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.cache=self.f.service.caches.create(self.f.agent,self.f.scope,name='memory/WORK.md',
            content='Synthetic full working memory.',capacity_chars=200,auto_compress=False,operation_id='output-cache')

    def rpc(self,name=None,args=None,version='2025-11-25',listing=False):
        body=dict(jsonrpc='2.0',id='output-fixture',method='tools/list' if listing else 'tools/call',
            params={} if listing else dict(name=name,arguments=dict(scope_id=self.f.scope,**(args or {}))))
        headers={'Authorization':'Bearer '+self.f.token,'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
        if version is not None:headers['MCP-Protocol-Version']=version
        conn=http.client.HTTPConnection('127.0.0.1',self.f.server.server_port,timeout=5)
        try:
            conn.request('POST','/mcp',encode(body),headers);response=conn.getresponse()
            self.assertEqual(response.status,200);result=json.loads(response.read())['result']
            if listing:
                tools=list(result['tools'])
                while result.get('nextCursor'):
                    body['params']={'cursor':result['nextCursor']}
                    conn.request('POST','/mcp',encode(body),headers);response=conn.getresponse()
                    self.assertEqual(response.status,200);result=json.loads(response.read())['result'];tools+=result['tools']
                result=dict(result,tools=tools)
            return result
        finally:conn.close()

    def test_new_protocols_discover_closed_contract_and_return_equal_structured_and_text(self):
        for version in ('2025-06-18','2025-11-25'):
            with self.subTest(version=version):
                tools={t['name']:t for t in self.rpc(version=version,listing=True)['tools']}
                before=self.f.store.db.total_changes
                for name,args in [('memory_cache_list',{}),('memory_cache_get',dict(cache_id=self.cache['cache_id']))]:
                    result=self.rpc(name,args,version=version);self.assertFalse(result['isError'])
                    self.assertEqual(result['structuredContent'],json.loads(result['content'][0]['text']))
                    self.assertTrue(_matches(result['structuredContent'],tools[name]['outputSchema']))
                    self.assertTrue(tools[name]['annotations']['readOnlyHint']);self.assertFalse(tools[name]['annotations']['openWorldHint'])
                self.assertEqual(before,self.f.store.db.total_changes)

    def test_old_or_missing_version_keeps_text_result_and_hides_new_output_schema(self):
        for version in ('2025-03-26',None):
            with self.subTest(version=version):
                tools={t['name']:t for t in self.rpc(version=version,listing=True)['tools']}
                self.assertNotIn('outputSchema',tools['memory_cache_get'])
                result=self.rpc('memory_cache_get',dict(cache_id=self.cache['cache_id']),version=version)
                self.assertNotIn('structuredContent',result)
                self.assertEqual(json.loads(result['content'][0]['text'])['content'],'Synthetic full working memory.')

    def test_pagination_and_historical_cache_revision_keep_exact_contract(self):
        for i in range(2):self.f.service.caches.create(self.f.agent,self.f.scope,name='memory/'+str(i)+'.md',
            content='Synthetic other cache',capacity_chars=200,auto_compress=False,operation_id='cache-'+str(i))
        seen=[];after=None
        while True:
            value=self.rpc('memory_cache_list',dict(after=after,limit=1))['structuredContent']
            validate('memory_cache_list',value);seen += [r['id'] for r in value['items']]
            if not value['has_more']:break
            after=value['next_after']
        self.assertEqual(len(set(seen)),3)
        self.f.service.caches.write(self.f.agent,self.f.scope,self.cache['cache_id'],content='Synthetic changed memory',
            expected_revision=1,reason='Synthetic revision',operation_id='output-cache-change')
        value=self.rpc('memory_cache_get',dict(cache_id=self.cache['cache_id'],cache_revision=1))['structuredContent']
        self.assertEqual(value['revision'],1);self.assertEqual(value['current_revision'],2)
        self.assertEqual(value['content'],'Synthetic full working memory.')

    def test_business_error_never_returns_structured_success_or_hidden_content(self):
        result=self.rpc('memory_cache_get',dict(cache_id='synthetic-missing'))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'NOT_FOUND')
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[])
        result=self.rpc('memory_cache_get',dict(cache_id=self.cache['cache_id']))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertNotIn('Synthetic full working memory',encode(result))

    def test_malformed_native_result_is_rejected_without_partial_output(self):
        native,description=self.f.service.tools['memory_cache_get']
        def broken(session,scope_id,cache_id,*,cache_revision=None):
            return dict(native(session,scope_id,cache_id,cache_revision=cache_revision),unexpected='Synthetic confidential marker')
        self.f.service.tools['memory_cache_get']=(broken,description)
        result=self.rpc('memory_cache_get',dict(cache_id=self.cache['cache_id']))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
        self.assertNotIn('Synthetic confidential marker',encode(result))

    def test_metadata_copies_and_strict_types_do_not_weaken_native_contract(self):
        schema=metadata('memory_cache_get');schema['outputSchema']['required'].clear();schema['annotations']['readOnlyHint']=False
        self.assertTrue(metadata('memory_cache_get')['outputSchema']['required']);self.assertTrue(metadata('memory_cache_get')['annotations']['readOnlyHint'])
        original=self.f.service.caches.get(self.f.agent,self.f.scope,self.cache['cache_id'])
        for field,bad in [('revision',True),('usage',float('nan')),('characters',99),('derived_from',{'parent_source_id':'source','parent_source_revision':1,'extra':'bad'})]:
            value=copy.deepcopy(original);value[field]=bad
            with self.subTest(field=field),self.assertRaises(PlatformError):validate('memory_cache_get',value)

    def test_restored_original_lineage_remains_typed_provenance(self):
        caches=self.f.service.caches;key=self.cache['cache_id']
        caches.write(self.f.agent,self.f.scope,key,content='Synthetic replacement',expected_revision=1,reason='Synthetic',operation_id='replace')
        caches.restore(self.f.agent,self.f.scope,key,target_revision=1,expected_revision=2,reason='Synthetic restore',operation_id='restore')
        result=self.rpc('memory_cache_get',dict(cache_id=key))['structuredContent']
        self.assertEqual(result['derived_from']['kind'],'original');self.assertEqual(result['content_origin'],'agent_cache')

    def test_manual_and_restored_summaries_keep_closed_provenance_branches(self):
        from test_cache_processing import ProcessingTests
        h=ProcessingTests();self.addCleanup(h.doCleanups);h.setUp();key=h.make();h.summary(key)
        value=h.cache.get(h.agent,h.scope,key);validate('memory_cache_get',value)
        self.assertEqual(value['content_origin'],'manual_summary');self.assertEqual(set(value['derived_from']),{'archived_source_id','job_id'})
        h.cache.write(h.agent,h.scope,key,content='Synthetic later raw context',expected_revision=2,reason='Synthetic',operation_id='raw')
        h.cache.restore(h.agent,h.scope,key,target_revision=2,expected_revision=3,reason='Synthetic restore',operation_id='restore')
        value=h.cache.get(h.agent,h.scope,key);validate('memory_cache_get',value)
        self.assertEqual(value['content_origin'],'restored_summary');self.assertEqual(value['derived_from']['kind'],'summary')

    def test_oauth_mcp_uses_same_versioned_output_contract_without_new_permissions(self):
        from test_oauth_http import OAuthHTTPTests
        h=OAuthHTTPTests();self.addCleanup(h.doCleanups);h.setUp()
        from seraph_platform.cache import MemoryCache
        cached=MemoryCache(h.store).create(h.owner,h.scope,name='memory/OAUTH.md',content='Synthetic OAuth memory',
            capacity_chars=200,auto_compress=False,operation_id='oauth-cache')
        token=h.browser_flow()['access_token']
        request=dict(jsonrpc='2.0',id='oauth-output',method='tools/call',params=dict(name='memory_cache_get',arguments=dict(scope_id=h.scope,cache_id=cached['cache_id'])))
        for version in ('2025-06-18','2025-11-25','2025-03-26',None):
            headers={} if version is None else {'MCP-Protocol-Version':version}
            status,body,_=h.rpc(token,request,**headers);self.assertEqual(status,200)
            result=json.loads(body)['result'];self.assertFalse(result['isError'])
            self.assertEqual('structuredContent' in result,version in ('2025-06-18','2025-11-25'))
            if 'structuredContent' in result:self.assertEqual(result['structuredContent'],json.loads(result['content'][0]['text']))
        status,body,_=h.rpc(token,request,**{'MCP-Protocol-Version':'2025-06-18','mcp-protocol-version':'2025-11-25'})
        self.assertEqual(status,400);self.assertNotIn('Synthetic OAuth memory',body.decode())
