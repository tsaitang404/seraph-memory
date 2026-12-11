"""Exercise MCP through the real authenticated loopback server."""
import http.client
import json
from test_platform_service import ServiceTests


class MCPTests(ServiceTests):
    def rpc(self, message, *, version='2025-11-25'):
        conn=http.client.HTTPConnection('127.0.0.1', self.server.server_port,timeout=5)
        conn.request('POST','/mcp',json.dumps(message),{
            'Authorization':'Bearer '+self.token,'Content-Type':'application/json',
            'Accept':'application/json, text/event-stream','MCP-Protocol-Version':version})
        response=conn.getresponse(); raw=response.read(); status=response.status; conn.close()
        return status, json.loads(raw) if raw else None

    def test_agent_can_build_versioned_context_through_mcp_without_writes(self):
        before=self.store.db.total_changes
        status,value=self.rpc({'jsonrpc':'2.0','id':'context','method':'tools/call','params':{
            'name':'memory_context_build','arguments':{'scope_id':self.scope,'task':'Synthetic task',
                'budget_chars':128,'include_l2':False,'cache_ids':[]}}})
        self.assertEqual(status,200);self.assertFalse(value['result']['isError'])
        result=json.loads(value['result']['content'][0]['text'])
        self.assertEqual(result['schema'],'seraph.memory-context/1')
        self.assertTrue(result['read_only']);self.assertFalse(result['model_called'])
        self.assertEqual(result['budget']['limit'],128)
        status,value=self.rpc({'jsonrpc':'2.0','id':'capabilities','method':'tools/call','params':{
            'name':'memory_capabilities','arguments':{'scope_id':self.scope}}})
        self.assertEqual(status,200);self.assertFalse(value['result']['isError'])
        capabilities=json.loads(value['result']['content'][0]['text'])
        self.assertEqual(capabilities['schema'],'seraph.memory-capabilities/1')
        self.assertFalse(capabilities['permissions_authorized_now']['accept'])
        self.assertIn('memory_context_build',[t['name'] for t in capabilities['groups']['context']])
        self.assertEqual(self.store.db.total_changes,before)

    def test_initialize_notification_tools_and_search(self):
        status,value=self.rpc({'jsonrpc':'2.0','id':1,'method':'initialize','params':{
            'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'test','version':'1'}}})
        self.assertEqual(status,200)
        self.assertEqual(value['result']['protocolVersion'],'2025-11-25')
        self.assertEqual(self.rpc({'jsonrpc':'2.0','method':'notifications/initialized'}),(202,None))
        tools=[];cursor=None
        while True:
            page=self.rpc({'jsonrpc':'2.0','id':'list','method':'tools/list','params':{} if cursor is None else {'cursor':cursor}})[1]['result']
            tools+=page['tools'];cursor=page.get('nextCursor')
            if cursor is None:break
        self.assertIn('memory_search',[t['name'] for t in tools])
        value=self.rpc({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{
            'name':'memory_search','arguments':{'scope_id':self.scope,'query':'memory'}}})[1]
        self.assertFalse(value['result']['isError'])
        self.assertEqual(json.loads(value['result']['content'][0]['text'])['total'],0)

    def test_errors_batch_and_unsupported_version(self):
        self.assertEqual(self.rpc([])[1]['error']['code'],-32600)
        self.assertEqual(self.rpc({'jsonrpc':'2.0','id':True,'method':'ping'})[1]['error']['code'],-32600)
        self.assertEqual(self.rpc({'jsonrpc':'2.0','id':1,'method':'unknown'})[1]['error']['code'],-32601)
        self.assertEqual(self.rpc({'jsonrpc':'2.0','id':1,'method':'ping'},version='invalid')[0],400)
        value=self.rpc({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{
            'name':'memory_search','arguments':{'scope_id':self.private,'query':'secret'}}})[1]
        self.assertTrue(value['result']['isError'])
        self.assertEqual(value['result']['content'][0]['text'],'NOT_FOUND')

    def test_notification_cannot_cause_write(self):
        before=self.store.db.total_changes
        self.assertEqual(self.rpc({'jsonrpc':'2.0','method':'tools/call','params':{
            'name':'source_record','arguments':{'scope_id':self.scope,'system':'test','external_id':'x','content':'x','operation_id':'x'}}}),(202,None))
        self.assertEqual(self.store.db.total_changes,before)

    def test_mcp_write_retry_and_correction(self):
        def tool(name, **arguments):
            status, response = self.rpc({'jsonrpc':'2.0','id':'call','method':'tools/call',
                'params':{'name':name,'arguments':{'scope_id':self.scope,**arguments}}})
            self.assertEqual(status,200)
            self.assertFalse(response['result']['isError'])
            return json.loads(response['result']['content'][0]['text'])
        source=tool('source_record',system='mcp-test',external_id='source',content='MCP evidence',operation_id='mcp-source')
        arguments=dict(body={'text':'MCP original'},source_id=source['source_id'],source_revision=1,operation_id='mcp-fact')
        first=tool('assertion_create',**arguments)
        self.assertEqual(first,tool('assertion_create',**arguments))
        tool('assertion_revise',assertion_id=first['assertion_id'],body={'text':'MCP corrected'},
             source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Verified',operation_id='mcp-correct')
        self.assertEqual(tool('memory_search',query='original')['total'],0)
        self.assertEqual(tool('memory_search',query='corrected')['items'][0]['revision'],2)

    def test_http_transport_guards(self):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'}
        connection.request('POST','/mcp','{"jsonrpc":"2.0","id":1,"method":"ping"}',headers)
        response=connection.getresponse(); self.assertEqual(response.status,406); response.read(); connection.close()
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        headers['Accept']='application/json, text/event-stream'
        connection.request('POST','/mcp','{broken',headers)
        response=connection.getresponse(); self.assertEqual(json.loads(response.read())['error']['code'],-32700); connection.close()
        for extra, expected in (({},405),({'Origin':'https://untrusted.invalid'},403),({'Authorization':'Bearer '+'x'*43},401)):
            connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
            connection.request('GET','/mcp',headers={**headers,**extra})
            response=connection.getresponse(); self.assertEqual(response.status,expected); response.read(); connection.close()

    def test_mcp_legacy_lookup_uses_authenticated_scope(self):
        from seraph_platform.importer import OfflineImporter
        OfflineImporter(self.store).import_data(self.owner,self.scope,instance_id='mcp-fixture',data={
            'entities':[{'entity_id':7,'name':'Host','entity_type':'host'}],'facts':[]})
        status,response=self.rpc({'jsonrpc':'2.0','id':'legacy','method':'tools/call','params':{
            'name':'legacy_resolve','arguments':{'scope_id':self.scope,'instance_id':'mcp-fixture','kind':'entity','legacy_id':'7'}}})
        self.assertEqual(status,200)
        self.assertFalse(response['result']['isError'])
        result=json.loads(response['result']['content'][0]['text'])
        self.assertEqual(result['targets'][0]['kind'],'entity')
        self.assertFalse(result['retrieval_approved'])

    def test_mcp_feedback_changes_retrieval_but_cannot_self_verify(self):
        source=self.store.record_source(self.owner,self.scope,system='feedback-fixture',external_id='source',content='Evidence',operation_id='review-source')
        assertion=self.store.create_assertion(self.owner,self.scope,body={'text':'memory feedback'},source_id=source['source_id'],source_revision=1,operation_id='review-fact')
        arguments={'scope_id':self.scope,'assertion_id':assertion['assertion_id'],'assertion_revision':1,'kind':'wrong','reason':'Check it','operation_id':'review-feedback'}
        status,response=self.rpc({'jsonrpc':'2.0','id':'feedback','method':'tools/call','params':{'name':'knowledge_feedback','arguments':arguments}})
        self.assertEqual(status,200)
        self.assertFalse(response['result']['isError'])
        result=self.call('memory_search',query='feedback')[1]['result']
        self.assertEqual(result['total'],0)
        values={'scope_id':self.scope,'assertion_id':assertion['assertion_id'],'assertion_revision':1,'expected_review_revision':1,'status':'verified','confidence':1,'evidence':[{'source_id':source['source_id'],'source_revision':1}],'reason':'Self verify','operation_id':'self-assess'}
        response=self.rpc({'jsonrpc':'2.0','id':'assess','method':'tools/call','params':{'name':'knowledge_assess','arguments':values}})[1]
        self.assertTrue(response['result']['isError'])

    def test_mcp_verification_lease_and_report_are_proposals(self):
        from seraph_platform.review import KnowledgeReview
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read','write','work'])
        source=self.store.record_source(self.owner,self.scope,system='verify-fixture',external_id='source',content='Evidence',operation_id='verify-source')
        fact=self.store.create_assertion(self.owner,self.scope,body={'text':'memory verify'},source_id=source['source_id'],source_revision=1,operation_id='verify-fact')
        KnowledgeReview(self.store).feedback(self.agent,self.scope,fact['assertion_id'],assertion_revision=1,kind='wrong',reason='Check',operation_id='verify-feedback')
        def tool(name,**args):
            response=self.rpc({'jsonrpc':'2.0','id':'verify','method':'tools/call','params':{'name':name,'arguments':{'scope_id':self.scope,**args}}})[1]
            self.assertFalse(response['result']['isError'])
            return json.loads(response['result']['content'][0]['text'])
        job=tool('verification_claim')
        completed=tool('verification_report',job_id=job['id'],fencing_token=job['fencing_token'],outcome='verified',confidence=.9,evidence=[{'source_id':source['source_id'],'source_revision':1}],reason='Checked source')
        self.assertEqual(completed['state'],'succeeded')
        self.assertFalse(completed['result']['applied'])
        self.assertEqual(tool('memory_search',query='verify')['total'],0)

    def test_mcp_policy_configuration_is_admin_only_and_versioned(self):
        import secrets, hashlib
        from seraph_platform.service import Credential
        arguments={'scope_id':self.scope,'values':{'auto_verify':True,'verify_below':.8},'expected_revision':0,'reason':'Explicit threshold','operation_id':'policy-config'}
        message={'jsonrpc':'2.0','id':'policy','method':'tools/call','params':{'name':'automation_policy_configure','arguments':arguments}}
        denied=self.rpc(message)[1]
        self.assertTrue(denied['result']['isError'])
        original=self.token
        self.token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.owner.principal_id,frozenset({self.scope}),self.now+1000)
        self.service.credentials=(*self.service.credentials,credential)
        try:
            response=self.rpc(message)[1]
            self.assertFalse(response['result']['isError'])
            result=json.loads(response['result']['content'][0]['text'])
            self.assertEqual((result['revision'],result['values']['verify_below']),(1,.8))
        finally: self.token=original
        result=self.call('automation_policy_get')[1]['result']
        self.assertEqual(result['revision'],1)

    def test_mcp_model_metadata_is_unconfigured_and_admin_only(self):
        from test_model_transport import configuration
        response=self.rpc({'jsonrpc':'2.0','id':'models','method':'tools/call','params':{'name':'model_configuration_get','arguments':{'scope_id':self.scope}}})[1]
        self.assertIsNone(json.loads(response['result']['content'][0]['text'])['values'])
        response=self.rpc({'jsonrpc':'2.0','id':'models','method':'tools/call','params':{'name':'model_configuration_configure','arguments':{'scope_id':self.scope,'values':configuration(),'expected_revision':0,'reason':'Self configure','operation_id':'self-model'}}})[1]
        self.assertTrue(response['result']['isError'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM model_configurations').fetchone()[0],0)

    def test_mcp_vector_build_and_semantic_query_use_guarded_fixture_transport(self):
        from test_vector_index import FixtureTransport
        from test_model_transport import configuration
        from seraph_platform.models import ModelConfiguration
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic model',operation_id='vector-model')
        self.service.vectors.transport=FixtureTransport()
        source=self.store.record_source(self.owner,self.scope,system='vector-fixture',external_id='source',content='Evidence',operation_id='vector-source')
        fact=self.store.create_assertion(self.owner,self.scope,body={'text':'dog companion'},source_id=source['source_id'],source_revision=1,operation_id='vector-fact')
        def tool(name,**arguments):
            response=self.rpc({'jsonrpc':'2.0','id':'vector','method':'tools/call','params':{'name':name,'arguments':{'scope_id':self.scope,**arguments}}})[1]
            self.assertFalse(response['result']['isError'])
            return json.loads(response['result']['content'][0]['text'])
        tool('vector_build',assertion_id=fact['assertion_id'],expected_assertion_revision=1,expected_model_revision=1,operation_id='index-vector')
        result=tool('memory_semantic_search',query='puppy')
        self.assertEqual(result['items'][0]['assertion_id'],fact['assertion_id'])
        self.assertEqual(result['unindexed'],0)
        tool('knowledge_feedback',assertion_id=fact['assertion_id'],assertion_revision=1,kind='wrong',reason='Check',operation_id='vector-feedback')
        self.assertEqual(tool('memory_semantic_search',query='puppy')['total'],0)

    def test_mcp_source_extraction_inserts_only_candidate_knowledge(self):
        from test_extraction import FixtureLanguage
        from test_model_transport import configuration
        from seraph_platform.models import ModelConfiguration
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read','write','work'])
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic model',operation_id='extract-model')
        self.service.extraction.transport=FixtureLanguage()
        source=self.store.record_source(self.owner,self.scope,system='L1',external_id='source',content='Service uses Host.',operation_id='extract-source')
        def tool(name,**arguments):
            response=self.rpc({'jsonrpc':'2.0','id':'extract','method':'tools/call','params':{'name':name,'arguments':{'scope_id':self.scope,**arguments}}})[1]
            self.assertFalse(response['result']['isError'])
            return json.loads(response['result']['content'][0]['text'])
        task=tool('extraction_enqueue',source_id=source['source_id'],source_revision=1,model_revision=1)
        completed=tool('extraction_run_one')
        self.assertEqual(completed['id'],task['id'])
        self.assertEqual(completed['state'],'succeeded')
        self.assertEqual(len(completed['result']['ingested']),1)
        self.assertEqual(tool('memory_search',query='Service')['total'],1)
        self.assertEqual(tool('memory_search',query='Service',layer='L3')['total'],0)

    def test_mcp_pipeline_archives_extracts_and_indexes_l1_automatically(self):
        from test_pipeline_worker import PipelineTransport
        from test_model_transport import configuration
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.worker import L1_SYSTEM
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read','write','work'])
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic worker',operation_id='worker-model')
        transport=PipelineTransport()
        self.service.pipeline.transport=transport
        self.service.pipeline.extraction.transport=transport
        self.service.pipeline.vectors.transport=transport
        self.store.record_source(self.owner,self.scope,system=L1_SYSTEM,external_id='cache',content='Service uses Host.',operation_id='worker-source')
        for _ in range(4):
            response=self.rpc({'jsonrpc':'2.0','id':'cycle','method':'tools/call','params':{'name':'pipeline_run_once','arguments':{'scope_id':self.scope}}})[1]
            self.assertFalse(response['result']['isError'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM l1_archives').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_mcp_skill_draft_is_editable_but_does_not_publish_itself(self):
        def tool(name,**arguments):
            return self.rpc({'jsonrpc':'2.0','id':'skill','method':'tools/call','params':{'name':name,'arguments':{'scope_id':self.scope,**arguments}}})[1]['result']
        current=tool('skill_get',skill_id='memory.extract')
        self.assertEqual(json.loads(current['content'][0]['text'])['revision'],0)
        draft=tool('skill_save_draft',skill_id='memory.extract',purpose='extract',instructions='Only extract deployment facts.',expected_revision=0,reason='Proposed guidance',operation_id='skill-draft')
        self.assertFalse(draft['isError'])
        self.assertEqual(json.loads(draft['content'][0]['text'])['state'],'draft')
        active=tool('skill_get',skill_id='memory.extract')
        self.assertEqual(json.loads(active['content'][0]['text'])['revision'],0)
        denied=tool('skill_publish',skill_id='memory.extract',expected_revision=1,release_version='1.0.0',reason='Self publish',operation_id='self-publish')
        self.assertTrue(denied['isError'])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM skill_revisions WHERE state='published'").fetchone()[0],0)

    def test_mcp_cache_preserves_original_and_blocks_generic_source_overwrite(self):
        from test_memory_cache import CompressionFixture
        from test_model_transport import configuration
        from seraph_platform.models import ModelConfiguration
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read','write','work'])
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic compression',operation_id='cache-model')
        self.service.caches.transport=CompressionFixture()
        def tool(tool_name,**arguments):
            return self.rpc({'jsonrpc':'2.0','id':'cache','method':'tools/call','params':{'name':tool_name,'arguments':{'scope_id':self.scope,**arguments}}})[1]['result']
        original='Keep this decision. '+('Transient detail. '*12)
        created=tool('memory_cache_create',name='memory/WORK.md',content=original,capacity_chars=100,operation_id='cache-create')
        self.assertFalse(created['isError']);key=json.loads(created['content'][0]['text'])['cache_id']
        denied=tool('source_record',system='memory.l1/1',external_id=key,content='Bypass cache version',operation_id='bypass')
        self.assertTrue(denied['isError']);self.assertEqual(denied['content'][0]['text'],'CACHE_MANAGED')
        pending=tool('memory_cache_compress_run_one');self.assertFalse(pending['isError'])
        self.assertEqual(json.loads(pending['content'][0]['text'])['reason'],'EXTRACTION_INCOMPLETE')
        from test_extraction import FixtureLanguage
        self.service.extraction.transport=FixtureLanguage()
        extracted=tool('extraction_run_one');self.assertFalse(extracted['isError'])
        self.assertEqual(json.loads(extracted['content'][0]['text'])['state'],'succeeded')
        compressed=tool('memory_cache_compress_run_one');self.assertFalse(compressed['isError'])
        result=json.loads(tool('memory_cache_get',cache_id=key)['content'][0]['text'])
        self.assertEqual(result['content_origin'],'model_candidate')
        historical=json.loads(tool('memory_cache_get',cache_id=key,cache_revision=1)['content'][0]['text'])
        self.assertEqual(historical['content'],original)

    def test_mcp_privileged_provenance_and_review_enable_guarded_promotion(self):
        import hashlib,secrets
        from seraph_platform.service import Credential
        entities=[]
        for key in ('service','host'):
            entities.append(self.store.create_entity(self.owner,self.scope,namespace='inventory',external_key=key,type_key=key,name=key,operation_id='promotion-entity-'+key)['entity_id'])
        sources=[self.store.record_source(self.owner,self.scope,system='primary',external_id=key,content='Independent record '+key,operation_id='promotion-source-'+key) for key in ('a','b')]
        body={'text':'Service uses host.','subject_id':entities[0],'predicate':'uses','object_entity_id':entities[1]}
        fact=None
        for index,source in enumerate(sources):fact=self.store.create_assertion(self.owner,self.scope,body=body,source_id=source['source_id'],source_revision=1,operation_id='promotion-fact-'+str(index))
        def tool(tool_name,**arguments):
            return self.rpc({'jsonrpc':'2.0','id':'promotion','method':'tools/call','params':{'name':tool_name,'arguments':{'scope_id':self.scope,**arguments}}})[1]['result']
        denied=tool('source_attest',source_id=sources[0]['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='a',origin_ref='record://a',reason='Self',operation_id='self-attest')
        self.assertTrue(denied['isError'])
        original=self.token;self.token=secrets.token_urlsafe(32)
        self.service.credentials=(*self.service.credentials,Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.owner.principal_id,frozenset({self.scope}),self.now+1000))
        try:
            for key,entity in zip(('service','host'),entities):
                result=tool('entity_identity_attest',entity_id=entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='inventory',external_key=key,reason='Stable ID reviewed',operation_id='identity-'+key)
                self.assertFalse(result['isError'])
            for key,source in zip(('a','b'),sources):
                result=tool('source_attest',source_id=source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family=key,origin_ref='record://'+key,reason='Origin reviewed',operation_id='origin-'+key)
                self.assertFalse(result['isError'])
            result=tool('knowledge_assess',assertion_id=fact['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,evidence=[{'source_id':s['source_id'],'source_revision':1} for s in sources],reason='Verified evidence',operation_id='review-promotion')
            self.assertFalse(result['isError'])
        finally:self.token=original
        result=tool('memory_search',query='Service',layer='L3')
        self.assertFalse(result['isError'])
        self.assertEqual(json.loads(result['content'][0]['text'])['total'],1)

    def test_mcp_identity_lookup_returns_real_ids_and_ambiguity_without_creating_entities(self):
        created=self.store.create_entity(self.owner,self.scope,namespace='domain',external_key='EXAMPLE.COM.',type_key='domain',name='Original',operation_id='domain-create')
        def lookup(scope,limit=20):
            status,value=self.rpc({'jsonrpc':'2.0','id':73,'method':'tools/call','params':{'name':'entity_identity_lookup','arguments':{'scope_id':scope,'namespace':'domain','external_key':'example.com','type_key':'domain','limit':limit}}})
            self.assertEqual(status,200);return value['result']
        before=self.store.db.total_changes;r=lookup(self.scope)
        self.assertFalse(r['isError']);value=json.loads(r['content'][0]['text'])
        self.assertEqual(value['status'],'matched');self.assertEqual(value['items'][0]['entity_id'],created['entity_id'])
        self.assertEqual(self.store.db.total_changes,before)
        other=self.store.create_entity(self.owner,self.scope,namespace='fixture',external_key='separate-domain',type_key='host',name='Second original',operation_id='second-entity')
        self.store.db.execute('INSERT INTO entity_keys VALUES (?,?,?,?)',(self.scope,'domain','Example.COM',other['entity_id']))
        before=self.store.db.total_changes;r=lookup(self.scope,1);value=json.loads(r['content'][0]['text'])
        self.assertEqual(value['status'],'ambiguous');self.assertEqual(value['matched_entity_count'],2);self.assertTrue(value['has_more'])
        self.assertEqual(self.store.db.total_changes,before)
        denied=lookup(self.private);self.assertTrue(denied['isError']);self.assertEqual(denied['content'][0]['text'],'NOT_FOUND')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],2)

    def test_mcp_declared_single_predicate_only_adds_read_only_conflict_candidates(self):
        import hashlib
        from seraph_platform.service import Credential
        subject=self.store.create_entity(self.owner,self.scope,namespace='fixture',external_key='predicate-subject',type_key='service',name='Service',operation_id='subject')['entity_id']
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='cardinality-evidence',content='Fictional source',operation_id='source')
        ids=[]
        for i,value in enumerate(('a','b')):
            ids.append(self.store.create_assertion(self.owner,self.scope,body={'text':'Fictional value '+value,'subject_id':subject,'predicate':'owner','object_value':{'type':'string','value':value}},source_id=source['source_id'],source_revision=1,operation_id='value-'+str(i))['assertion_id'])
        def tool(name,**args):
            status,value=self.rpc({'jsonrpc':'2.0','id':88,'method':'tools/call','params':{'name':name,'arguments':{'scope_id':self.scope,**args}}});self.assertEqual(status,200);return value['result']
        args=dict(values={'predicates':{'owner':'single'}},expected_revision=0,reason='Fictional cardinality',operation_id='configure-cardinality')
        self.assertEqual(json.loads(tool('knowledge_conflicts')['content'][0]['text'])['count'],0)
        self.assertEqual(tool('predicate_policy_configure',**args)['content'][0]['text'],'FORBIDDEN')
        original=self.token;self.token='synthetic-cardinality-owner-1234567890'
        self.service.credentials=(*self.service.credentials,Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.owner.principal_id,frozenset({self.scope}),self.now+1000))
        try:self.assertEqual(json.loads(tool('predicate_policy_configure',**args)['content'][0]['text'])['revision'],1)
        finally:self.token=original
        before=self.store.db.total_changes;r=json.loads(tool('knowledge_conflicts')['content'][0]['text'])
        self.assertEqual(r['count'],1);self.assertEqual(r['predicate_policy_revision'],1)
        self.assertEqual({r['items'][0]['left']['assertion_id'],r['items'][0]['right']['assertion_id']},set(ids))
        self.assertFalse(r['items'][0]['verified_contradiction']);self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(json.loads(tool('predicate_policy_history')['content'][0]['text'])['items'][0]['values'],args['values'])


def load_tests(loader, tests, pattern):
    # Reuse the HTTP fixture without running inherited service tests twice.
    import unittest
    return unittest.TestSuite(MCPTests(name) for name in (
        'test_initialize_notification_tools_and_search',
        'test_mcp_declared_single_predicate_only_adds_read_only_conflict_candidates',
        'test_mcp_identity_lookup_returns_real_ids_and_ambiguity_without_creating_entities',
        'test_errors_batch_and_unsupported_version',
        'test_notification_cannot_cause_write',
        'test_mcp_write_retry_and_correction',
        'test_http_transport_guards',
        'test_mcp_legacy_lookup_uses_authenticated_scope',
        'test_mcp_feedback_changes_retrieval_but_cannot_self_verify',
        'test_mcp_verification_lease_and_report_are_proposals',
        'test_mcp_policy_configuration_is_admin_only_and_versioned',
        'test_mcp_model_metadata_is_unconfigured_and_admin_only',
        'test_mcp_vector_build_and_semantic_query_use_guarded_fixture_transport',
        'test_mcp_source_extraction_inserts_only_candidate_knowledge',
        'test_mcp_pipeline_archives_extracts_and_indexes_l1_automatically',
        'test_mcp_skill_draft_is_editable_but_does_not_publish_itself',
        'test_mcp_cache_preserves_original_and_blocks_generic_source_overwrite',
        'test_mcp_privileged_provenance_and_review_enable_guarded_promotion'))
