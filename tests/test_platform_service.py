"""Real loopback HTTP tests using ephemeral synthetic credentials and database."""
import hashlib
import http.client
import json
import platform
from pathlib import Path
import secrets
import tempfile
import threading
import unittest
from seraph_platform import PlatformStore, Session
from seraph_platform.service import Credential, ToolService, local_server

ROOT=Path(__file__).resolve().parents[1]


class ServiceTests(unittest.TestCase):
    def test_fixed_context_refs_use_existing_acceptance_and_caller_identity_over_http(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='pin-http',content='Synthetic accepted pin',operation_id='pin-http-source')
        claim=self.store.create_assertion(self.owner,self.scope,body={'text':'Synthetic accepted pin'},source_id=source['source_id'],source_revision=1,operation_id='pin-http-claim')['assertion_id']
        self.store.accept(self.owner,self.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='pin-http-accept')
        ref={'assertion_id':claim,'assertion_revision':1,'acceptance_revision':1}
        status,saved=self.call('context_pins_set',references=[ref],expected_revision=0,reason='Fixed context',operation_id='pin-http-select')
        self.assertEqual(status,200);self.assertFalse(saved['result']['knowledge_changed'])
        self.assertEqual(self.call('context_pins_get')[1]['result']['references'],[ref])
        before_inspection=self.store.db.total_changes
        status,inspection=self.call('context_pins_inspect')
        self.assertEqual(status,200);self.assertEqual(inspection['result']['scope_id'],self.scope)
        self.assertEqual(inspection['result']['items'][0]['reference'],ref)
        self.assertEqual(self.store.db.total_changes,before_inspection)
        before=self.store.db.total_changes
        status,data=self.call('memory_context_build',task='nonmatching')
        self.assertEqual(status,200);self.assertTrue(data['result']['items'][0]['pinned'])
        self.assertEqual(self.call('context_pins_get',principal_id=self.owner.principal_id)[0],400)
        self.assertEqual(self.call('context_pins_get',scope_id=self.private)[0],404)
        self.assertEqual(self.store.db.total_changes,before)
        schemas={d['name']:d['inputSchema'] for d in self.service.descriptors()}
        self.assertEqual(schemas['context_pins_set']['properties']['expected_revision']['minimum'],0)
        self.assertEqual(schemas['context_pins_set']['properties']['references']['maxItems'],20)
        self.assertEqual(schemas['memory_context_build']['properties']['include_pins']['type'],'boolean')

    def test_memory_capabilities_reports_live_permissions_without_granting_tools(self):
        before=self.store.db.total_changes
        status,data=self.call('memory_capabilities')
        self.assertEqual(status,200);result=data['result']
        self.assertEqual(result['schema'],'seraph.memory-capabilities/1')
        self.assertEqual(result['permissions_authorized_now'],{'read':True,'write':True,'work':False,'accept':False})
        self.assertFalse(result['tool_visibility_grants_permission']);self.assertFalse(result['worker_observed'])
        self.assertFalse(result['model_availability_checked']);self.assertFalse(result['catalog_complete'])
        self.assertEqual(result['policies']['verification']['revision'],0)
        self.assertEqual(result['policies']['promotion']['revision'],0)
        self.assertIsInstance(result['observed_at'],(int,float))
        contracts=[tool for group in result['groups'].values() for tool in group]
        self.assertIn('memory_context_build',[tool['name'] for tool in contracts])
        self.assertTrue(all('inputSchema' in tool and tool['description'] for tool in contracts))
        self.assertEqual(self.call('memory_capabilities',scope_id=self.private)[0],404)
        self.assertEqual(self.store.db.total_changes,before)
        delegated=Credential('0'*64,self.owner.principal_id,frozenset({self.scope}),self.now+100,frozenset({'read'}))
        self.service.credentials=(*self.service.credentials,delegated)
        limited=self.service.call(delegated,'memory_capabilities',{'scope_id':self.scope})
        self.assertEqual(limited['permissions_authorized_now'],{'read':True,'write':False,'work':False,'accept':False})
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,[])
        self.assertEqual(self.call('memory_capabilities')[0],404)

    def test_memory_context_build_over_http_is_read_only_and_scope_bound(self):
        before=self.store.db.total_changes
        status,data=self.call('memory_context_build',task='Synthetic task',cache_ids=[],include_l2=True,budget_chars=64)
        self.assertEqual(status,200)
        result=data['result'];self.assertEqual(result['schema'],'seraph.memory-context/1')
        self.assertEqual(result['items'],[]);self.assertTrue(result['read_only'])
        self.assertFalse(result['model_called']);self.assertFalse(result['agent_load_confirmed'])
        self.assertEqual(self.call('memory_context_build',task='Synthetic task',scope_id=self.private)[0],404)
        self.assertEqual(self.call('memory_context_build',task='Synthetic task',principal_id=self.owner.principal_id)[0],400)
        descriptor=next(d for d in self.service.descriptors() if d['name']=='memory_context_build')
        schema=descriptor['inputSchema']['properties']
        self.assertEqual(schema['cache_ids']['maxItems'],20)
        self.assertEqual(schema['include_l2']['type'],'boolean')
        self.assertEqual(schema['budget_chars']['maximum'],100000)
        self.assertEqual(schema['knowledge_limit']['maximum'],50)
        self.assertEqual(self.store.db.total_changes,before)

    def test_extraction_list_is_available_over_http_without_work_or_model_calls(self):
        before=self.store.db.total_changes
        status,data=self.call('extraction_list',needs_review=True,state='succeeded',limit=1)
        self.assertEqual(status,200);self.assertEqual(data['result']['items'],[])
        self.assertTrue(data['result']['review_resolution_tracked'])
        self.assertEqual(self.call('extraction_list',scope_id=self.private)[0],404)
        self.assertEqual(self.store.db.total_changes,before)

    def test_source_domain_candidates_over_authenticated_http_reuse_existing_identity(self):
        entity=self.store.create_entity(self.owner,self.scope,namespace='domain',external_key='service.example',type_key='domain',name='Fictional service',operation_id='domain-candidate')
        status,source=self.call('source_record',system='fixture',external_id='candidate-source',content='SERVICE.EXAMPLE is mentioned.',operation_id='candidate-source')
        self.assertEqual(status,200);before=self.store.db.total_changes
        status,data=self.call('entity_source_domain_candidates',source_id=source['result']['source_id'],source_revision=1)
        self.assertEqual(status,200);self.assertEqual(data['result']['items'][0]['entity_id'],entity['entity_id'])
        self.assertFalse(data['result']['registration_performed']);self.assertEqual(self.store.db.total_changes,before)

    def test_verification_summary_is_read_only_scoped_and_not_executor_health(self):
        before=self.store.db.total_changes
        status,data=self.call('verification_summary')
        self.assertEqual(status,200)
        summary=data['result'];self.assertTrue(summary['stored_counts_only'])
        self.assertFalse(summary['executor_observed'])
        self.assertEqual(summary['local_delivery_status'],'not_observed')
        self.assertEqual(summary['stages']['verify']['total'],0)
        self.assertIsNone(summary['stages']['verify']['oldest_due_at'])
        self.assertIsNone(summary['stages']['verify']['oldest_due_age_seconds'])
        self.assertEqual(self.call('verification_summary',scope_id=self.private)[0],404)
        self.assertEqual(self.store.db.total_changes,before)
        self.service.verification.queue.enqueue(self.owner,self.scope,kind='knowledge.verify',dedupe_key='summary-age',payload={},run_after=self.now-12)
        before=self.store.db.total_changes
        status,data=self.call('verification_summary')
        self.assertEqual(status,200)
        stage=data['result']['stages']['verify']
        self.assertEqual(stage['oldest_due_at'],self.now-12)
        self.assertEqual(stage['oldest_due_age_seconds'],12)
        self.assertIsNone(stage['oldest_expired_lease_age_seconds'])
        self.assertEqual(self.store.db.total_changes,before)

    def setUp(self):
        scratch=ROOT/'artifacts/service-tests'; scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch); self.addCleanup(self.temp.cleanup)
        self.now=1800000000
        self.store=PlatformStore(Path(self.temp.name)/'db', clock=lambda:self.now); self.addCleanup(self.store.close)
        self.owner=Session(self.store.bootstrap('Local','Owner')['principal_id'])
        self.scope=self.store.create_scope(self.owner,'Shared')
        self.private=self.store.create_scope(self.owner,'Private')
        self.agent=Session(self.store.provision_principal(self.owner,'Agent'))
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read','write'])
        self.token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.agent.principal_id,frozenset({self.scope}),self.now+3600)
        self.service=ToolService(self.store,[credential])
        self.server=local_server(self.service)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':0.01},daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def test_migration_http_worker_target_does_not_change_authenticated_caller(self):
        from seraph_platform.plugins import PluginRegistry
        home = str(Path(self.temp.name) / 'hermes')
        PluginRegistry(self.store).configure(
            self.owner, self.scope, plugin_id='hermes', enabled=True,
            grants=['files.read', 'files.write'],
            config={'profile_id':'legacy', 'home':home}, expected_revision=0,
            reason='Synthetic migration', operation_id='migration-plugin')
        admin_token = secrets.token_urlsafe(32)
        self.service.credentials = (*self.service.credentials, Credential(
            hashlib.sha256(admin_token.encode()).hexdigest(), self.owner.principal_id,
            frozenset({self.scope}), self.now + 3600))
        name = 'hermes_instance_migration_preview'
        arguments = dict(scope_id=self.scope, profile_id='legacy', home=home,
                         worker_principal_id=self.agent.principal_id)
        request = lambda tool, args, token: self.request(
            {'name':tool, 'arguments':args}, token=token)
        self.assertEqual(request(name, arguments, self.token)[0], 403)
        self.assertEqual(request(name, {**arguments, 'principal_id':self.owner.principal_id}, admin_token),
                         (400, {'error':'INPUT_INVALID'}))
        status, preview = request(name, arguments, admin_token)
        self.assertEqual(status, 200)
        self.assertEqual(preview['result']['principal_id'], self.agent.principal_id)
        applied = request('hermes_instance_migration_apply', dict(
            arguments, expected_plan_digest=preview['result']['plan_digest'],
            reason='Adopt worker', operation_id='migration-apply'), admin_token)
        self.assertEqual(applied[0], 200)
        row = self.store.db.execute(
            'SELECT i.principal_id, m.principal_id FROM hermes_instances i '
            'JOIN hermes_instance_migrations m ON i.id=m.instance_id WHERE m.id=?',
            (applied[1]['result']['migration_id'],)).fetchone()
        self.assertEqual(tuple(row), (self.agent.principal_id, self.owner.principal_id))

    def test_profile_tools_use_caller_identity_and_keep_configuration_out_of_memory(self):
        status,created=self.request({'name':'profile_preset_create','arguments':{'scope_id':self.scope,'name':'Work','description':'','operation_id':'profile-create'}})
        self.assertEqual(status,200);preset=created['result']['preset_id']
        status,added=self.call('profile_file_create',preset_id=preset,path='SOUL.md',category='identity',visibility='private',content='Synthetic private style',enabled=True,load_order=10,operation_id='profile-file')
        self.assertEqual(status,200);key=added['result']['file_id']
        status,selected=self.call('profile_selection_set',preset_id=preset,expected_revision=0,expected_preset_revision=2,reason='Choose preset',operation_id='profile-select')
        self.assertEqual(status,200);self.assertFalse(selected['result']['host_files_changed'])
        status,context=self.call('profile_context')
        self.assertEqual(status,200);self.assertEqual(context['result']['files'][0]['content'],'Synthetic private style')
        self.assertEqual(self.call('profile_context',principal_id=self.owner.principal_id)[0],400)
        self.assertEqual(self.call('profile_delivery_stage',preset_id=preset,plan_digest='0'*64,reason='Not an administrator',operation_id='forbidden-stage')[0],403)
        status,history=self.call('profile_file_history',file_id=key)
        self.assertEqual(status,200);self.assertEqual(len(history['result']['items']),1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM sources').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)

    def stop(self):
        self.server.shutdown(); self.thread.join(timeout=5); self.server.server_close()

    def test_restore_skill_over_http_keeps_builtin_active_and_does_not_grant_publication(self):
        status,restored=self.call('skill_restore_draft',skill_id='memory.extract',target_revision=0,expected_revision=0,reason='Review builtin as a draft',operation_id='restore-skill')
        self.assertEqual(status,200);self.assertEqual(restored['result']['state'],'draft')
        self.assertEqual(self.call('skill_get',skill_id='memory.extract')[1]['result']['revision'],0)
        self.assertEqual(self.call('skill_publish',skill_id='memory.extract',expected_revision=1,release_version='1.0.0',reason='No admin grant',operation_id='no-publish')[0],403)
        self.assertEqual(self.call('skill_restore_draft',skill_id='memory.extract',target_revision=0,expected_revision=0,reason='Stale restore',operation_id='stale-http')[0],400)

    def request(self, body, *, path='/v1/tools/call', token=None, extra=None, raw=False):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=30 if platform.system() == 'Linux' and 'microsoft' in platform.release().lower() else 5)
        headers={'Authorization':'Bearer '+(self.token if token is None else token),'Content-Type':'application/json'}
        headers.update(extra or {})
        connection.request('POST',path,body=body if raw else json.dumps(body),headers=headers)
        response=connection.getresponse()
        status, data=response.status,json.loads(response.read())
        self.assertEqual(response.getheader('Cache-Control'),'no-store')
        connection.close()
        return status,data

    def call(self,name,**arguments):
        return self.request({'name':name,'arguments':{'scope_id':self.scope,**arguments}})

    def test_real_http_read_write_search_and_correction(self):
        status, value=self.call('source_record',system='fixture',external_id='1',content='Evidence',operation_id='source')
        self.assertEqual(status,200)
        source=value['result']['source_id']
        arguments=dict(body={'text':'memory initial'},source_id=source,source_revision=1,operation_id='fact')
        first=self.call('assertion_create',**arguments)
        self.assertEqual(first,self.call('assertion_create',**arguments))
        fact=first[1]['result']['assertion_id']
        self.assertEqual(self.call('memory_search',query='initial')[1]['result']['total'],1)
        self.assertEqual(self.call('assertion_revise',assertion_id=fact,body={'text':'memory corrected'},source_id=source,source_revision=1,expected_revision=1,reason='Checked',operation_id='correct')[0],200)
        self.assertEqual(self.call('memory_search',query='initial')[1]['result']['total'],0)
        self.assertEqual(self.call('memory_search',query='corrected')[1]['result']['items'][0]['revision'],2)
        self.assertEqual(self.call('assertion_accept',assertion_id=fact,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=0,reason='Self approve',operation_id='accept')[0],404)

    def test_missing_wrong_expired_and_disabled_credentials(self):
        body={'name':'memory_search','arguments':{'scope_id':self.scope,'query':'memory'}}
        self.assertEqual(self.request(body,token='x'*43)[0],401)
        self.now+=3601
        self.assertEqual(self.request(body)[0],401)
        self.now-=3601
        self.store.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(self.agent.principal_id,))
        self.assertEqual(self.request(body)[0],401)

    def test_identity_spoof_scope_ceiling_and_revoked_grant(self):
        self.assertEqual(self.call('memory_search',query='memory',principal_id=self.owner.principal_id)[0],400)
        # Even a later database grant cannot expand this credential's ceiling.
        self.store.set_grants(self.owner,self.agent.principal_id,self.private,['read'])
        self.assertEqual(self.call('memory_search',scope_id=self.private,query='memory')[0],404)
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,[])
        self.assertEqual(self.call('memory_search',query='memory')[0],404)

    def test_browser_origin_rebinding_duplicate_json_and_unknown_tool(self):
        body={'name':'memory_search','arguments':{'scope_id':self.scope,'query':'memory'}}
        self.assertEqual(self.request(body,extra={'Origin':'https://untrusted.invalid'})[0],403)
        self.assertEqual(self.request(body,extra={'Host':'untrusted.invalid'})[0],403)
        self.assertEqual(self.request('{"name":"x","name":"y"}',raw=True)[0],400)
        self.assertEqual(self.request({'name':'not-a-tool','arguments':{}})[0],400)
        self.assertEqual(self.request(body,path='/missing')[0],404)
        self.assertEqual(self.request('x'*262145,raw=True)[0],413)

    def test_tool_descriptions_and_schemas_have_no_client_identity(self):
        status,data=self.request({},path='/v1/tools/list')
        self.assertEqual(status,200)
        tools={t['name']:t for t in data['result']['tools']}
        self.assertIn('memory_search',tools)
        self.assertIn('operation_id',tools['assertion_create']['inputSchema']['required'])
        for tool in tools.values():
            self.assertTrue(tool['description'])
            self.assertFalse(tool['inputSchema']['additionalProperties'])
            self.assertNotIn('session',tool['inputSchema']['properties'])

    def test_conflict_errors_are_safe_and_do_not_echo_private_body(self):
        source=self.call('source_record',system='fixture',external_id='1',content='Private evidence',operation_id='same')
        status,data=self.call('source_record',system='fixture',external_id='1',content='Different private evidence',operation_id='same')
        self.assertEqual((status,data),(400,{'error':'OPERATION_REUSED'}))
        self.assertNotIn('private',json.dumps(data).lower())
        self.assertEqual(source[0],200)

    def test_private_credential_metadata_and_symlink_rejection(self):
        import os
        from seraph_platform.service import load_credentials
        path=Path(self.temp.name)/'credentials.json'
        path.write_text(json.dumps({'credentials':[{'sha256':hashlib.sha256(self.token.encode()).hexdigest(),
            'principal_id':self.agent.principal_id,'scope_ids':[self.scope],'expires_at':self.now+100}]}))
        path.chmod(0o600)
        loaded=load_credentials(path)
        self.assertEqual(loaded[0].scope_ids,frozenset({self.scope}))
        path.chmod(0o644)
        with self.assertRaises(ValueError): load_credentials(path)
        path.chmod(0o600)
        link=path.with_name('link.json'); link.symlink_to(path)
        with self.assertRaises(OSError): load_credentials(link)
        path.write_text('{"credentials":[],"credentials":[]}')
        with self.assertRaises(ValueError): load_credentials(path)
