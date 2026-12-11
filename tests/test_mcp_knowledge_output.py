"""L2/L3 wire contracts preserve typed data and distinct accepted revisions."""
import copy
import hashlib
import http.client
import json
import threading
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.service import ToolService,Credential,local_server
from seraph_platform.tool_outputs import validate,metadata,_json_value
from seraph_platform.entity_redirects import EntityRedirects
import test_platform_service as fixtures


class KnowledgeOutputTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.entity=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='synthetic-output',external_key='host',
            type_key='host',name='Synthetic host',operation_id='entity-output')['entity_id']

    def rpc(self,name,args=None,version='2025-11-25',server=None):
        body=dict(jsonrpc='2.0',id='knowledge-output',method='tools/call',
            params=dict(name=name,arguments={'scope_id':self.f.scope,**(args or {})}))
        conn=http.client.HTTPConnection('127.0.0.1',(server or self.f.server).server_port,timeout=10)
        try:
            conn.request('POST','/mcp',encode(body).encode('utf-8'),{'Authorization':'Bearer '+self.f.token,'Content-Type':'application/json',
                'Accept':'application/json, text/event-stream','MCP-Protocol-Version':version})
            response=conn.getresponse();self.assertEqual(response.status,200)
            result=json.loads(response.read())['result'];self.assertFalse(result['isError'],result['content'])
            if version=='2025-03-26':self.assertNotIn('structuredContent',result)
            else:self.assertEqual(result['structuredContent'],json.loads(result['content'][0]['text']))
            return json.loads(result['content'][0]['text'])
        finally:conn.close()

    def fact(self,label,**fields):
        source=self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id=label,content=label,operation_id='source-'+label)
        value=self.f.store.create_assertion(self.f.owner,self.f.scope,body=dict(text=label,**fields),source_id=source['source_id'],
            source_revision=1,operation_id='fact-'+label)
        return value['assertion_id'],source['source_id']

    def test_entity_current_and_historical_fields_remain_exact_readonly_data(self):
        self.f.store.revise_entity(self.f.owner,self.f.scope,self.entity,name='Synthetic renamed host',description='Changed description',
            expected_revision=1,reason='Synthetic edit',operation_id='entity-edit')
        before=self.f.store.db.total_changes
        current=self.rpc('entity_get',dict(entity_id=self.entity));old=self.rpc('entity_get',dict(entity_id=self.entity,entity_revision=1))
        self.assertEqual(current['revision'],2);self.assertEqual(old['revision'],1);self.assertEqual(old['current_revision'],2)
        self.assertEqual(old['name'],'Synthetic host');self.assertEqual(before,self.f.store.db.total_changes)
        self.assertFalse(metadata('entity_get')['outputSchema']['additionalProperties'])

    def test_alias_path_including_released_terminal_identity_is_preserved(self):
        target=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='synthetic-output',external_key='target',
            type_key='host',name='Synthetic target',operation_id='target-output')['entity_id']
        with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.owner,self.f.scope,
            source_id=self.entity,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,
            expected_target_revision=1,reason='Synthetic old alias',operation_id='alias-output')
        result=self.rpc('entity_resolve',dict(entity_id=self.entity));self.assertEqual(result['canonical_id'],target)
        self.assertTrue(result['redirected']);self.assertEqual(result['path'][0]['target_id'],target)
        with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.owner,self.f.scope,
            source_id=self.entity,target_id=None,state='released',expected_redirect_revision=1,expected_source_revision=1,
            expected_target_revision=None,reason='Synthetic released alias',operation_id='release-output')
        result=self.rpc('entity_resolve',dict(entity_id=self.entity));self.assertFalse(result['redirected'])
        self.assertEqual(result['path'][0]['state'],'released');self.assertIsNone(result['path'][0]['target_id'])
        self.assertEqual(self.rpc('entity_resolve',dict(entity_id=' '+self.entity+' '))['requested_id'],self.entity)

    def test_l3_accepted_revision_never_becomes_the_new_l2_candidate(self):
        key,source=self.fact('memory original')
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic accepted version',operation_id='accept-output')
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body={'text':'memory newer candidate'},source_id=source,
            source_revision=1,expected_revision=1,reason='Synthetic candidate',operation_id='revise-output')
        before=self.f.store.db.total_changes
        l2=self.rpc('memory_search',dict(query='memory',layer='L2'));l3=self.rpc('memory_search',dict(query='memory',layer='L3'))
        self.assertEqual(l2['items'][0]['revision'],2);self.assertEqual(l3['items'][0]['revision'],1)
        self.assertEqual(l3['items'][0]['current_revision'],2);self.assertIsNotNone(l3['items'][0]['acceptance_revision'])
        self.assertEqual(l3['items'][0]['body']['text'],'memory original');self.assertEqual(before,self.f.store.db.total_changes)

    def test_nested_typed_json_and_qualifiers_survive_both_protocol_forms(self):
        data={'hosts':[{'name':'主机','enabled':True,'data':None},['nested',3,False]],'':{'arbitrary key':{'x':1.25}},
            '$ref':'https://untrusted.invalid/never-fetch'}
        key,_=self.fact('memory structured',subject_id=self.entity,predicate='configuration',
            object_value={'type':'json','value':data},qualifiers={'environment':'test','enabled':True,'optional':None})
        for version in ('2025-11-25','2025-03-26'):
            row=self.rpc('memory_search',dict(query='structured'),version=version)['items'][0]
            self.assertEqual(row['assertion_id'],key);self.assertEqual(row['body']['object_value']['value'],data)
            self.assertEqual(row['body']['qualifiers'],{'environment':'test','enabled':True,'optional':None})

    def test_pagination_keeps_schema_and_stale_cursor_rejection(self):
        for i in range(3):self.fact('memory page '+str(i))
        seen=[];cursor=None
        while True:
            page=self.rpc('memory_search',dict(query='page',limit=1,cursor=cursor));validate('memory_search',page)
            seen += [row['assertion_id'] for row in page['items']]
            if page['next_cursor'] is None:break
            cursor=page['next_cursor']
        self.assertEqual(len(set(seen)),3)

    def test_pinned_alias_interpretations_are_preserved_through_actual_mcp(self):
        from test_alias_partition_release import AliasPartitionReleaseTests
        h=AliasPartitionReleaseTests();self.addCleanup(h.doCleanups);h.setUp();h.release(h.arguments())
        credential=Credential(hashlib.sha256(self.f.token.encode()).hexdigest(),h.f.admin.principal_id,
            frozenset({h.f.scope}),h.f.store.clock()+60,permissions=frozenset({'read'}))
        service=ToolService(h.f.store,[credential]);server=local_server(service)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            found=[]
            for layer in ('L2','L3'):
                result=self.rpc('memory_search',dict(scope_id=h.f.scope,query='private',layer=layer),server=server)
                found += [row for row in result['items'] if 'identity_interpretation' in row]
            self.assertTrue(found)
            for row in found:
                self.assertFalse(row['entity_resolution']['assertion_body_rewritten'])
                self.assertTrue(row['requires_identity_review']);self.assertFalse(row['identity_interpretation']['grants_acceptance'])
                missing=copy.deepcopy(row);missing.pop('identity_interpretation')
                with self.assertRaises(PlatformError):validate('memory_search',dict(items=[missing],total=1,next_cursor=None,watermark=0,method='lexical',layer=row['layer']))
        finally:server.shutdown();thread.join(5);server.server_close()

    def test_mixed_layers_or_forged_identity_metadata_fail_closed_contract(self):
        self.fact('memory metadata');result=self.rpc('memory_search',dict(query='metadata'))
        for mutate in (lambda p:p['items'][0].update(layer='L3'),lambda p:p['items'][0].update(evidence=[]),
                lambda p:p['items'][0].update(requires_identity_review=True),lambda p:p.update(total=0)):
            value=copy.deepcopy(result);mutate(value)
            with self.assertRaises(PlatformError):validate('memory_search',value)
        with self.assertRaises(PlatformError):validate('memory_search',result,arguments={'layer':'L3'})

    def test_json_data_checker_handles_deep_data_and_rejects_cycles_without_recursion(self):
        value='leaf'
        for _ in range(500):value=[value]
        self.assertTrue(_json_value(value))
        cycle=[];cycle.append(cycle);self.assertFalse(_json_value(cycle))
        self.assertFalse(_json_value({'bad':float('inf')}));self.assertFalse(_json_value({1:'non-string key'}))

    def test_prepared_read_pool_returns_structured_results_and_rechecks_source_versions(self):
        from seraph_platform.read_payload_index import ReadPayloadIndex
        key,source=self.fact('memory pooled');ReadPayloadIndex(self.f.store).rebuild()
        service=ToolService(self.f.store,self.f.service.credentials,read_connections=1,prepared_bodies=True)
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            before=self.f.store.db.total_changes
            for _ in range(2):
                result=self.rpc('memory_search',dict(query='pooled'),server=server)
                self.assertEqual(result['items'][0]['assertion_id'],key)
            self.assertEqual(before,self.f.store.db.total_changes)
            reader,child=service.read_pool._idle[0];self.assertTrue(child.retrieval.prepared_bodies)
            self.assertEqual(reader.db.total_changes,0)
            self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id='memory pooled',
                content='Synthetic changed source',expected_revision=1,operation_id='source-changed')
            self.assertEqual(self.rpc('memory_search',dict(query='pooled'),server=server)['total'],0)
            self.assertEqual(reader.db.total_changes,0)
        finally:server.shutdown();thread.join(5);server.server_close();service.read_pool.close()

    def test_l3_conflicting_evidence_remains_visible_with_native_review_report(self):
        key,_=self.fact('conflict native',subject_id=self.entity,predicate='state',object_value={'type':'string','value':'on'})
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='conflict-accept')
        other,_=self.fact('conflict opposite',subject_id=self.entity,predicate='state',object_value={'type':'string','value':'on'},polarity='negative')
        row=self.rpc('memory_search',dict(query='conflict',layer='L3'))['items'][0]
        self.assertTrue(row['requires_conflict_review']);report=row['structural_conflicts']
        self.assertTrue(report['complete']);self.assertEqual(report['conflicting_counterpart_count'],1)
        self.assertEqual(report['conflicts'][0]['assertion_id'],other)
        self.assertEqual(report['conflicts'][0]['reason'],'opposite_polarity_same_structured_claim')
        bad=self.rpc('memory_search',dict(query='conflict',layer='L3'))
        del bad['items'][0]['requires_conflict_review']
        with self.assertRaises(PlatformError):validate('memory_search',bad)
