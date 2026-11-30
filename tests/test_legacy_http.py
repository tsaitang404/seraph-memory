"""Actual old HTTP envelope, durable receipts and native pipeline provenance."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
import unittest
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.service import Credential,ToolService,local_server,load_legacy_http_bindings
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_http import LegacyHTTP
from seraph_platform.retrieval import Retrieval
from seraph_platform.trust import EvidenceTrust
from seraph_platform.migration_quarantine import MigrationQuarantine
import test_platform_core as fixtures


class LegacyHTTPTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.agent,self.scope=self.f.store,self.f.agent,self.f.scope
        OfflineImporter(self.store).import_data(self.f.admin,self.scope,instance_id='fixture',data={'entities':[],'facts':[]})
        self.token=secrets.token_urlsafe(40)
        self.credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.agent.principal_id,
            frozenset({self.scope}),self.store.clock()+3600)
        self.binding={'credential_sha256':self.credential.digest,'scope_id':self.scope,'instance_id':'fixture'}
        self.service=ToolService(self.store,[self.credential],legacy_http_bindings=[self.binding])
        self.bridge=self.service.legacy_http
        self.server=local_server(self.service)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):self.server.shutdown();self.thread.join(5);self.server.server_close()

    def request(self,path='/v1/memories',body=None,method='POST',headers=None,token=True):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        try:
            selected={'Content-Type':'application/json'}
            if token:selected['Authorization']='Bearer '+self.token
            selected.update(headers or {})
            connection.request(method,path,None if body is None else json.dumps(body),selected)
            response=connection.getresponse();raw=response.read()
            self.assertEqual(response.getheader('Cache-Control'),'no-store')
            return response.status,json.loads(raw) if raw else None
        finally:connection.close()

    def ingest(self,content='First memory',**changes):
        payload={'note_id':'n1','content':content,'title':'Title','tags':'tag'};payload.update(changes)
        return self.bridge.ingest(self.credential,payload)

    def test_202_has_json_body_and_duplicate_does_not_create_facts(self):
        status,first=self.request(body={'note_id':'n1','content':'First memory'})
        self.assertEqual(status,202);self.assertTrue(first['inserted']);self.assertFalse(first['processed'])
        _,repeat=self.request(body={'note_id':'n1','content':'First memory'})
        self.assertFalse(repeat['inserted']);self.assertEqual(repeat['revision'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_http_revisions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)
        _,state=self.request('/v1/queue/status',method='GET')
        self.assertEqual(state['queue'],{'pending':1});self.assertEqual(state['blocked'],{'MODEL_UNCONFIGURED':1})

    def test_arrival_order_reversion_and_metadata_only_source_reuse(self):
        self.ingest();second=self.ingest(title='New title')
        self.assertEqual(second['revision'],2)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0],1)
        self.ingest('Changed content');self.ingest('First memory')
        self.assertEqual(self.store.db.execute('SELECT MAX(revision) FROM legacy_http_revisions').fetchone()[0],4)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0],3)

    def test_explicit_idempotency_survives_later_content_and_reopen(self):
        body={'note_id':'n1','content':'First memory'}
        _,first=self.request(body=body,headers={'Idempotency-Key':'stable-first'})
        self.ingest('Newer content')
        _,replay=self.request(body=body,headers={'Idempotency-Key':'stable-first'})
        self.assertEqual(first,replay)
        reopened=PlatformStore(self.f.path)
        try:
            bridge=LegacyHTTP(reopened,[self.credential],[self.binding])
            self.assertEqual(first,bridge.ingest(self.credential,body,idempotency_key='stable-first'))
            head=bridge._head(self.scope,'fixture','n1')
            self.assertEqual(reopened.get_source(self.agent,self.scope,head['source_id'],head['source_revision'])['content'],'Newer content')
        finally:reopened.close()
        status,_=self.request(body={'note_id':'n1','content':'Other'},headers={'Idempotency-Key':'stable-first'})
        self.assertEqual(status,400)

    def test_current_note_replacement_invalidates_old_evidence_and_archives(self):
        self.ingest();row=self.bridge._head(self.scope,'fixture','n1')
        claim=self.store.create_assertion(self.agent,self.scope,body={'text':'First memory'},source_id=row['source_id'],
            source_revision=row['source_revision'],operation_id='claim')['assertion_id']
        from seraph_platform.archives import SourceArchives
        archive=SourceArchives(self.store).ensure(self.agent,self.scope,row['source_id'],row['source_revision'])
        self.assertEqual(Retrieval(self.store).search(self.agent,self.scope,query='First')['total'],1)
        self.ingest('Replacement memory')
        self.assertEqual(Retrieval(self.store).search(self.agent,self.scope,query='First')['total'],0)
        self.assertTrue(EvidenceTrust(self.store).lineage(self.scope,archive,1)['invalid_ancestor'])
        self.assertTrue(self.store.get_assertion(self.agent,self.scope,claim,1)['body']['text'])

    def test_defaults_extra_fields_credentials_and_origin_are_bounded(self):
        self.assertEqual(self.request(body={'note_id':'empty'})[0],202)
        self.assertEqual(self.request('/v1/queue/status',method='GET')[1]['queue'],{'done':1})
        for body in ({'content':'Missing ID'},{'note_id':'n','scope_id':self.scope},{'note_id':'n','content':42},
                {'note_id':'n','content':'x'*200001},{'note_id':'n','title':'x'*1001},{'note_id':' n '},
                {'note_id':'n','content':'\ud800'}):
            self.assertEqual(self.request(body=body)[0],400)
        self.assertEqual(self.request(body={'note_id':'n'},token=False)[0],401)
        self.assertEqual(self.request(body={'note_id':'n'},headers={'Origin':'https://example.invalid'})[0],403)
        self.assertEqual(self.request('/health',method='GET',token=False)[0],200)
        self.assertNotIn('db',self.request('/health',method='GET',token=False)[1])

    def test_concurrent_same_note_delivery_has_one_source_and_one_revision(self):
        other=PlatformStore(self.f.path,clock=self.f.clock);self.addCleanup(other.close)
        bridge=LegacyHTTP(other,[self.credential],[self.binding]);barrier=threading.Barrier(2)
        def deliver(target):
            barrier.wait();return target.ingest(self.credential,{'note_id':'same','content':'Concurrent memory'})
        with ThreadPoolExecutor(max_workers=2) as pool:
            left=pool.submit(deliver,self.bridge);right=pool.submit(deliver,bridge)
            self.assertCountEqual([left.result()['inserted'],right.result()['inserted']],[True,False])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_http_revisions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],1)

    def test_readonly_or_revoked_grants_and_freeze_block_ingress(self):
        self.ingest()
        from seraph_platform.maintenance import ScopeMaintenance
        ScopeMaintenance(self.store).configure(self.f.admin,self.scope,frozen=True,expected_revision=0,
            reason='Freeze',operation_id='freeze')
        self.assertEqual(self.request(body={'note_id':'n1','content':'First memory'})[0],400)
        self.assertEqual(self.request('/v1/queue/status',method='GET')[0],200)
        ScopeMaintenance(self.store).configure(self.f.admin,self.scope,frozen=False,expected_revision=1,
            reason='Resume',operation_id='resume')
        self.store.set_grants(self.f.admin,self.agent.principal_id,self.scope,['read'])
        self.assertEqual(self.request(body={'note_id':'new'})[0],404)

    def test_host_binding_must_be_existing_known_and_unique(self):
        for bindings in ([{**self.binding,'credential_sha256':'unknown'}],[{**self.binding,'scope_id':self.f.private}],
                [{**self.binding,'instance_id':'missing'}],[self.binding,self.binding]):
            with self.assertRaises((ValueError,PlatformError)):LegacyHTTP(self.store,[self.credential],bindings)
        with self.assertRaises(PlatformError):self.bridge.status(Credential('a'*64,self.agent.principal_id,frozenset({self.scope}),2000))

    def test_native_source_tool_cannot_overwrite_ingress_owned_source(self):
        self.ingest();row=self.bridge._head(self.scope,'fixture','n1')
        source=self.store.db.execute('SELECT * FROM sources WHERE id=?',(row['source_id'],)).fetchone()
        with self.assertRaises(PlatformError) as caught:
            self.service._record_source(self.agent,self.scope,system=source['system'],
                external_id=source['external_id'],content='Bypass',expected_revision=1,operation_id='bypass')
        self.assertEqual(caught.exception.code,'CACHE_MANAGED')

    def test_legacy_transport_token_cannot_gain_native_mcp_permissions(self):
        self.assertEqual(self.request('/v1/tools/list',{})[0],403)
        self.assertEqual(self.request('/mcp',{'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}})[0],403)
        with self.assertRaises(PlatformError) as caught:
            self.service.call(self.credential,'memory_search',{'scope_id':self.scope,'query':'anything'})
        self.assertEqual(caught.exception.code,'FORBIDDEN')

    def test_private_binding_file_validation(self):
        path=Path(self.f.temp.name)/'bindings.json'
        path.write_text(json.dumps({'bindings':[self.binding]}));path.chmod(0o600)
        self.assertEqual(load_legacy_http_bindings(path),[self.binding])
        path.chmod(0o644)
        with self.assertRaises(ValueError):load_legacy_http_bindings(path)

    def test_incoming_quarantined_note_inherits_existing_hold(self):
        import test_migration_quarantine as quarantine
        f=quarantine.QuarantineTests();f.setUp();self.addCleanup(f.doCleanups)
        f.apply()
        credential=Credential('b'*64,f.owner.principal_id,frozenset({f.scope}),f.store.clock()+3600)
        bridge=LegacyHTTP(f.store,[credential],[{'credential_sha256':credential.digest,'scope_id':f.scope,'instance_id':'fixture'}])
        bridge.ingest(credential,{'note_id':'unbound','content':'Incoming unreviewed note revision'})
        row=bridge._head(f.scope,'fixture','unbound')
        self.assertTrue(EvidenceTrust(f.store).lineage(f.scope,row['source_id'],row['source_revision'])['invalid_ancestor'])
        self.assertEqual(bridge.status(credential)['blocked'],{'SOURCE_REVIEW_REQUIRED':1})

    def test_real_pipeline_state_moves_pending_processing_done_without_l3_acceptance(self):
        from test_model_transport import configuration
        from test_pipeline_worker import PipelineTransport
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.worker import PipelineWorker
        ModelConfiguration(self.store).configure(self.f.admin,self.scope,values=configuration(),
            expected_revision=0,reason='Synthetic model only',operation_id='model')
        self.request(body={'note_id':'n1','content':'Verbatim pipeline evidence'})
        transport=PipelineTransport();worker=PipelineWorker(self.store,transport=transport)
        worker.dispatch(self.agent,self.scope,limit=1000)
        self.assertEqual(self.bridge.status(self.credential)['queue'],{'pending':1})
        transport.hook=lambda:self.assertEqual(self.bridge.status(self.credential)['queue'],{'processing':1})
        self.assertEqual(worker.extraction.run_one(self.agent,self.scope)['state'],'succeeded')
        self.assertEqual(self.request('/v1/queue/status',method='GET')[1]['queue'],{'done':1})
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_empty_notes_do_not_invoke_a_model_when_dispatcher_runs(self):
        from test_model_transport import configuration
        from test_pipeline_worker import PipelineTransport
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.worker import PipelineWorker
        ModelConfiguration(self.store).configure(self.f.admin,self.scope,values=configuration(),
            expected_revision=0,reason='Synthetic model only',operation_id='model')
        self.ingest('  ')
        transport=PipelineTransport();worker=PipelineWorker(self.store,transport=transport)
        worker.dispatch(self.agent,self.scope,limit=1000)
        self.assertEqual(worker.extraction.run_one(self.agent,self.scope),{'state':'idle'})
        self.assertEqual(transport.calls,0)
        self.assertEqual(self.bridge.status(self.credential)['queue'],{'done':1})

    def test_cli_binding_and_idempotent_http_ingress_survive_sigterm_restart(self):
        import os
        from seraph_platform.service import load_credentials
        folder=Path(self.f.temp.name);credentials=folder/'process-credentials.json';bindings=folder/'process-bindings.json'
        credentials.write_text(json.dumps({'credentials':[{'sha256':self.credential.digest,
            'principal_id':self.agent.principal_id,'scope_ids':[self.scope],'expires_at':time.time()+120}]}));credentials.chmod(0o600)
        bindings.write_text(json.dumps({'bindings':[self.binding]}));bindings.chmod(0o600)
        self.assertEqual(load_credentials(credentials)[0].digest,self.credential.digest)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        site=os.environ.get('SERAPH_PLATFORM_TEST_SITE',str(fixtures.ROOT))
        code='import sys;sys.path.insert(0,sys.argv.pop(1));from seraph_platform.service import main;raise SystemExit(main())'
        children=[];first=None
        def request(method,path,body=None):
            connection=http.client.HTTPConnection('127.0.0.1',port,timeout=3)
            try:
                connection.request(method,path,None if body is None else json.dumps(body),
                    {'Content-Type':'application/json','Authorization':'Bearer '+self.token,'Idempotency-Key':'process-stable'})
                response=connection.getresponse();raw=response.read();return response.status,json.loads(raw)
            finally:connection.close()
        try:
            for _ in range(2):
                child=subprocess.Popen([sys.executable,'-I','-c',code,site,'--database',str(self.f.path),
                    '--credentials',str(credentials),'--legacy-http-bindings',str(bindings),'--port',str(port)],
                    cwd=folder,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                children.append(child);deadline=time.monotonic()+8
                while True:
                    self.assertIsNone(child.poll())
                    try:
                        if request('GET','/health')[0]==200:break
                    except OSError:pass
                    self.assertLess(time.monotonic(),deadline);time.sleep(.02)
                status,result=request('POST','/v1/memories',{'note_id':'process-note','content':'Durable process memory'})
                self.assertEqual(status,202)
                if first is None:first=result
                else:self.assertEqual(first,result)
                self.assertEqual(request('GET','/v1/queue/status')[1]['queue'],{'pending':1})
                child.terminate();out,err=child.communicate(timeout=5)
                self.assertEqual(child.returncode,0);self.assertEqual(out,b'');self.assertEqual(err,b'')
        finally:
            for child in children:
                if child.poll() is None:child.kill()
                child.communicate(timeout=10)


class PluginIngressTests(LegacyHTTPTests):
    def test_configuration_notifications_do_not_extract_skills_as_knowledge(self):
        from seraph_platform.plugins import PluginRegistry
        from seraph_platform.config_sync import ConfigDocuments
        from seraph_platform.worker import PipelineWorker
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        registry=PluginRegistry(self.store)
        registry.configure(self.f.admin,self.scope,plugin_id='hermes',enabled=True,grants=['files.read'],config={'home':'/nonexistent/explicit-hermes','profile_id':'fixture'},expected_revision=0,reason='Metadata only fixture',operation_id='plugin-hermes')
        registry.configure(self.f.admin,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read'],config={'endpoint':'http://127.0.0.1:9/custom/seraph-memory','instance_id':'fixture','credential_ref':'secret://fixture'},expected_revision=0,reason='Metadata only fixture',operation_id='plugin-trilium')
        self.bridge.ingest(self.credential,{'note_id':'configNote','content':'Original config.'})
        ConfigDocuments(self.store).bind(self.f.admin,self.scope,profile_id='fixture',relative_path='SOUL.md',note_id='configNote',local_content='Original config.',remote_content='Original config.',remote_blob_id='fixture',reason='Explicit existing note',operation_id='bind-config')
        response=self.bridge.ingest(self.credential,{'note_id':'configNote','content':'Configuration instructions updated.'})
        self.assertEqual(response['stored_as'],'plugin_notification')
        ModelConfiguration(self.store).configure(self.f.admin,self.scope,values=configuration(),expected_revision=0,reason='Fixture',operation_id='model-plugin')
        PipelineWorker(self.store).dispatch(self.f.admin,self.scope,limit=1000)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],0)
        self.assertEqual(self.bridge.status(self.credential)['queue']['delegated_to_plugin'],1)
