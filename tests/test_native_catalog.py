"""Real authenticated native MCP catalog pagination and live authorization."""
import hashlib,http.client,json,secrets,unittest
import test_platform_service as fixtures
from seraph_platform.service import Credential
from seraph_platform.core import encode

class NativeCatalogTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def token(self,permissions,principal=None):
        token=secrets.token_urlsafe(32);f=self.f
        f.service.credentials=(*f.service.credentials,Credential(hashlib.sha256(token.encode()).hexdigest(),
            principal or f.agent.principal_id,frozenset({f.scope}),f.now+300,frozenset(permissions)))
        return token
    def request(self,path,body,token=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.f.server.server_port,timeout=10)
        try:
            conn.request('POST',path,encode(body),{'Authorization':'Bearer '+(token or self.f.token),'Content-Type':'application/json',
                'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
            response=conn.getresponse();return response.status,json.loads(response.read())
        finally:conn.close()
    def page(self,token=None,cursor=None,error=None):
        status,value=self.request('/mcp',dict(jsonrpc='2.0',id='catalog',method='tools/list',params={} if cursor is None else dict(cursor=cursor)),token)
        self.assertEqual(status,200)
        if error is not None:
            self.assertIn(error,value['error']['message']);return value
        self.assertNotIn('error',value);page=value['result'];self.assertLessEqual(len(page['tools']),50)
        return page
    def all(self,token=None):
        result=[];cursor=None;seen=set()
        for _ in range(20):
            page=self.page(token,cursor);result+=page['tools'];cursor=page.get('nextCursor')
            if cursor is None:break
            self.assertNotIn(cursor,seen);seen.add(cursor)
        else:self.fail('Catalog pagination did not terminate')
        self.assertEqual(len(result),len({r['name'] for r in result}));return result

    def test_readonly_catalog_hides_mutations_and_http_returns_same_authorized_set(self):
        token=self.token({'read'});before=self.f.store.db.total_changes
        rows=self.all(token);names={r['name'] for r in rows}
        self.assertIn('memory_search',names);self.assertIn('memory_cache_get',names)
        self.assertNotIn('memory_cache_write',names);self.assertNotIn('model_configuration_configure',names)
        status,value=self.request('/v1/tools/list',{},token);self.assertEqual(status,200)
        self.assertEqual(rows,value['result']['tools']);self.assertEqual(self.f.store.db.total_changes,before)

    def test_owner_pages_are_complete_repeatable_and_not_an_all_tools_dump(self):
        token=self.token({'read','write','work','accept','maintenance','admin'},self.f.owner.principal_id)
        first=self.page(token);self.assertIn('nextCursor',first)
        self.assertEqual(first,self.page(token));rows=self.all(token)
        self.assertEqual(rows,self.f.service.native_descriptors(self.f.service.authenticate('Bearer '+token)))
        self.assertGreater(len(rows),50)
        self.assertLess(len(first['tools']),len(rows))
        self.assertTrue({r['name'] for r in rows}<=set(self.f.service.tools))
        self.assertIn('model_configuration_configure',{r['name'] for r in rows})

    def test_live_revocation_invalidates_old_cursor_and_new_catalog_is_empty(self):
        token=self.token({'read','write','work'});first=self.page(token);self.assertIn('nextCursor',first)
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[])
        self.page(token,first['nextCursor'],error='GATEWAY_CATALOG_CHANGED')
        self.assertEqual(self.page(token)['tools'],[])

    def test_cursor_is_bound_to_credential_not_only_visible_tool_names(self):
        first_token=self.token({'read','write','work'});second_token=self.token({'read','write','work'})
        first=self.page(first_token);self.assertIn('nextCursor',first)
        self.page(second_token,first['nextCursor'],error='GATEWAY_CATALOG_CHANGED')

    def test_unknown_native_tool_blocks_whole_catalog_instead_of_disappearing(self):
        self.f.service.tools['synthetic_unreviewed']=(self.f.service.tools['memory_search'][0],'Synthetic descriptor')
        self.page(error='TOOL_AUTHORITY_INCOMPLETE')
        status,value=self.request('/v1/tools/list',{});self.assertEqual(status,400)
        self.assertEqual(value['error'],'TOOL_AUTHORITY_INCOMPLETE')

    def test_disabled_identity_is_authentication_failure_not_empty_success(self):
        token=self.token({'read'})
        with self.f.store.transaction():self.f.store.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(self.f.agent.principal_id,))
        status,value=self.request('/mcp',dict(jsonrpc='2.0',id=1,method='tools/list'),token)
        self.assertEqual(status,401)

    def test_frozen_scope_keeps_reads_but_invalidates_old_write_catalog_cursor(self):
        from seraph_platform.maintenance import ScopeMaintenance
        token=self.token({'read','write','work'});first=self.page(token)
        ScopeMaintenance(self.f.store).configure(self.f.owner,self.f.scope,frozen=True,expected_revision=0,reason='Synthetic',operation_id='catalog-freeze')
        self.page(token,first['nextCursor'],error='GATEWAY_CATALOG_CHANGED')
        names={r['name'] for r in self.all(token)}
        self.assertIn('memory_search',names);self.assertNotIn('memory_cache_write',names)

    def test_gateway_failure_still_bounds_native_fallback_page(self):
        from seraph_platform import PlatformError
        self.f.service.gateway_router.enabled=True
        def unavailable(*args,**kwargs):raise PlatformError('GATEWAY_CATALOG_SIZE','Synthetic unavailable gateway catalog')
        self.f.service.gateway_router.descriptors=unavailable
        first=self.page();self.assertIn('nextCursor',first)
        self.assertEqual(first['_meta']['seraph.gateway_error'],'GATEWAY_CATALOG_SIZE')
        self.page(cursor=first['nextCursor'],error='GATEWAY_CATALOG_CHANGED')
