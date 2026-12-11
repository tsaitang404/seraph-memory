"""Scope-specific capability guidance shares the native catalog authority."""
import json,unittest
import test_native_catalog as fixtures
from seraph_platform import PlatformError
from seraph_platform.service import Credential
from seraph_platform.core import request_authority

class CapabilityCatalogTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.NativeCatalogTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def names(self,value):return {tool['name'] for tools in value['groups'].values() for tool in tools}
    def capability(self,token,scope=None):
        status,value=self.h.request('/v1/tools/call',dict(name='memory_capabilities',arguments=dict(scope_id=scope or self.f.scope)),token)
        self.assertEqual(status,200,value);return value['result']
    def test_readonly_groups_are_curated_subset_of_authorized_catalog(self):
        token=self.h.token({'read'});before=self.f.store.db.total_changes
        value=self.capability(token);indexed=self.names(value);catalog={t['name'] for t in self.h.all(token)}
        self.assertTrue(indexed<=catalog);self.assertIn('memory_search',indexed)
        self.assertNotIn('knowledge_assess',indexed);self.assertNotIn('entity_merge_preview',indexed)
        self.assertTrue(value['groups_filtered_by_scope_permissions']);self.assertFalse(value['catalog_complete'])
        self.assertFalse(value['tool_visibility_grants_permission']);self.assertEqual(self.f.store.db.total_changes,before)
    def test_other_scope_write_cannot_enter_current_readonly_guidance(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read'])
        f.store.set_grants(f.owner,f.agent.principal_id,f.private,['read','write'])
        credential=Credential('3'*64,f.agent.principal_id,frozenset({f.scope,f.private}),f.now+300,frozenset({'read','write'}))
        f.service.credentials=(*f.service.credentials,credential)
        all_names={t['name'] for t in f.service.native_descriptors(credential)}
        self.assertIn('memory_cache_write',all_names)
        first=f.service.call(credential,'memory_capabilities',dict(scope_id=f.scope))
        second=f.service.call(credential,'memory_capabilities',dict(scope_id=f.private))
        self.assertNotIn('memory_cache_write',self.names(first));self.assertIn('memory_cache_write',self.names(second))
        self.assertFalse(first['permissions_authorized_now']['write']);self.assertTrue(second['permissions_authorized_now']['write'])
    def test_live_grant_change_updates_flags_and_groups_together(self):
        token=self.h.token({'read','write'});self.assertIn('knowledge_feedback',self.names(self.capability(token)))
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read'])
        current=self.capability(token)
        self.assertFalse(current['permissions_authorized_now']['write']);self.assertNotIn('knowledge_feedback',self.names(current))
    def test_owner_read_delegation_cannot_advertise_admin_commands(self):
        token=self.h.token({'read'},self.f.owner.principal_id)
        self.assertNotIn('entity_merge_preview',self.names(self.capability(token)))
        token=self.h.token({'read','admin'},self.f.owner.principal_id)
        self.assertIn('entity_merge_preview',self.names(self.capability(token)))
        self.assertNotIn('entity_merge_apply',self.names(self.capability(token)))
    def test_nested_ceiling_and_unavailable_scope_remain_enforced(self):
        token=self.h.token({'read','write'});credential=self.f.service.authenticate('Bearer '+token)
        with request_authority({self.f.scope},{'read'}):
            value=self.f.service.call(credential,'memory_capabilities',dict(scope_id=self.f.scope))
        self.assertNotIn('memory_cache_write',self.names(value))
        with self.assertRaises(PlatformError):self.f.service.native_descriptors(credential,scope_id=self.f.private)
    def test_mcp_returns_same_filtered_groups_without_extra_identity_inputs(self):
        token=self.h.token({'read'});expected=self.capability(token)
        status,value=self.h.request('/mcp',dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name='memory_capabilities',arguments=dict(scope_id=self.f.scope))),token)
        self.assertEqual(status,200);self.assertFalse(value['result']['isError'])
        self.assertEqual(expected,json.loads(value['result']['content'][0]['text']))
    def test_unknown_tool_blocks_capability_guidance_instead_of_returning_partial_index(self):
        token=self.h.token({'read'})
        self.f.service.tools['synthetic_unreviewed']=(self.f.service.tools['memory_search'][0],'Synthetic')
        status,value=self.h.request('/v1/tools/call',dict(name='memory_capabilities',arguments=dict(scope_id=self.f.scope)),token)
        self.assertEqual(status,400);self.assertEqual(value['error'],'TOOL_AUTHORITY_INCOMPLETE')

    def test_permissions_and_guidance_use_one_readonly_snapshot(self):
        token=self.h.token({'read','write'});seen=[];original=self.f.service.descriptors
        def observed():
            seen.append((self.f.store._transaction_token,self.f.store.db.in_transaction,
                self.f.store.db.execute('PRAGMA query_only').fetchone()[0]))
            return original()
        self.f.service.descriptors=observed
        before=self.f.store.db.total_changes;self.capability(token)
        self.assertEqual(len(seen),2);self.assertIsNotNone(seen[0][0]);self.assertIs(seen[0][0],seen[1][0])
        self.assertTrue(all(active and readonly==1 for _,active,readonly in seen))
        self.assertEqual(self.f.store.db.total_changes,before)

    def test_unregistered_credential_cannot_read_catalog_backed_guidance(self):
        f=self.f;unregistered=Credential('4'*64,f.owner.principal_id,frozenset({f.scope}),f.now+300,frozenset({'read'}))
        with self.assertRaises(PlatformError) as error:
            f.service.call(unregistered,'memory_capabilities',dict(scope_id=f.scope))
        self.assertEqual(error.exception.code,'UNAUTHENTICATED')
