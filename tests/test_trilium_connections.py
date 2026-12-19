from test_schema_fixture import without_forgetting_schema
import sqlite3
import unittest
from seraph_platform import PlatformStore,PlatformError,Session
from seraph_platform.trilium_connections import TriliumConnections
import test_trilium_connector as transport
import test_trilium_html_observation as fixtures


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        server=transport.ConnectorTests()
        server.setUp()
        self.addCleanup(server.tearDown)
        self.endpoint,self.reply,self.calls,self.token=server.endpoint,server.reply,server.calls,server.token
        self.fixture=fixtures.HTMLObservationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.registry=TriliumConnections(self.fixture.store)
        self.current=self.fixture.sync.get(self.fixture.session,self.fixture.scope,mapping_id=self.fixture.mapping)
        self.reply.update(note_id=self.current['note_id'],content=self.fixture.html())

    def configure(self,**changes):
        args=dict(instance_id=self.current['instance_id'],endpoint=self.endpoint,credential_ref='secret://trilium',
            expected_revision=0,reason='Fixture configuration',operation_id='configure')
        args.update(changes)
        return self.registry.configure(self.fixture.session,self.fixture.scope,**args)

    def prepare(self,resolver=None,**changes):
        args=dict(instance_id=self.current['instance_id'],configuration_revision=1,mapping=self.fixture.sync,
            mapping_id=self.fixture.mapping,expected_revision=self.current['revision'],operation_id='configured-observe',
            resolver=resolver or (lambda _:self.token))
        args.update(changes)
        return self.registry.prepare(self.fixture.session,self.fixture.scope,**args)

    def test_disabled_default_replay_restart_and_immutable_history(self):
        first=self.configure()
        self.assertEqual(first,self.configure())
        self.assertFalse(first['values']['enabled'])
        with self.assertRaises(PlatformError):self.prepare()
        self.assertEqual(self.calls,[])
        reopened=PlatformStore(self.fixture.path)
        try:
            self.assertEqual(TriliumConnections(reopened).get(self.fixture.session,self.fixture.scope,
                instance_id=self.current['instance_id']),first)
        finally:reopened.close()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.fixture.store.transaction():self.fixture.store.db.execute('DELETE FROM trilium_connection_revisions')
        with self.assertRaises(PlatformError):self.configure(operation_id='stale',enabled=True)

    def test_enabled_read_prepares_plan_without_acceptance(self):
        self.configure(enabled=True)
        before=self.fixture.store.get_accepted(self.fixture.session,self.fixture.scope,self.fixture.fact)
        prepared=self.prepare()
        self.assertEqual(prepared,self.prepare())
        self.assertEqual(before,self.fixture.store.get_accepted(self.fixture.session,self.fixture.scope,self.fixture.fact))

    def test_schema17_upgrade_preserves_existing_mapping(self):
        # Reverse the parent rebuild before the existing historical fixture's
        # transaction, never as a supported runtime downgrade operation.
        from test_schema_fixture import without_mapping_multiplicity_schema
        self.fixture.store.db.execute('PRAGMA foreign_keys=OFF')
        try:without_mapping_multiplicity_schema(self.fixture.store.db)
        finally:self.fixture.store.db.execute('PRAGMA foreign_keys=ON')
        with self.fixture.store.transaction():
            self.fixture.store.db.execute('DROP TABLE trilium_adoption_cancellations');self.fixture.store.db.execute('DROP TABLE trilium_adoption_confirmations');self.fixture.store.db.execute('DROP TABLE trilium_adoption_attempts');self.fixture.store.db.execute('DROP TABLE trilium_adoptions')
            for plugin_table in ('plugin_sync_results', 'plugin_sync_attempts', 'plugin_document_baselines', 'plugin_documents', 'plugin_runtime_state', 'plugin_heads', 'plugin_revisions'):
                self.fixture.store.db.execute('DROP TABLE '+plugin_table)
            for delivery_table in ('gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_approval_reconciliations','gateway_call_reconciliations','gateway_call_results','gateway_approval_uses','gateway_call_attempts','gateway_calls','gateway_call_approvals','gateway_route_heads','gateway_route_revisions','gateway_verifications','gateway_observations','gateway_requests','gateway_upstream_heads','gateway_upstream_revisions','plugin_state_heads','plugin_state_revisions','skill_git_publication_links','git_publication_confirmations','git_publication_check_results','git_publication_attempt_results','git_publication_attempts','git_publication_approvals','git_publication_preparations','git_publication_tasks','git_publications','skill_git_link_observations','git_repository_observations','git_repository_requests','skill_git_links','profile_binding_heads','profile_binding_revisions','profile_delivery_requests'):
                self.fixture.store.db.execute('DROP TABLE '+delivery_table)
            without_forgetting_schema(self.fixture.store.db);self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_39_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_38_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_37_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_36_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_35_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_34_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_33_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_32_digest'")
            for profile_table in ('profile_selection_revisions','profile_selections','profile_file_revisions','profile_files','profile_preset_revisions','profile_presets'):
                self.fixture.store.db.execute('DROP TABLE '+profile_table)
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_31_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_30_digest'")
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_29_digest'")
            self.fixture.store.db.execute('DROP TABLE legacy_http_heads');self.fixture.store.db.execute('DROP TABLE legacy_http_revisions')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_28_digest'")
            self.fixture.store.db.execute('DROP TABLE migration_review_resolutions')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_27_digest'")
            self.fixture.store.db.execute('DROP TABLE migration_review_holds')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_26_digest'")
            self.fixture.store.db.execute('DROP TABLE entity_type_revisions')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_25_digest'")
            self.fixture.store.db.execute('DROP TABLE scope_maintenance_heads')
            self.fixture.store.db.execute('DROP TABLE scope_maintenance_revisions')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_24_digest'")
            # This fixture intentionally replays the schema-17 upgrade path.
            # Remove the later multi-instance tables and their migration markers
            # so current schema additions are rebuilt in order on reopen.
            for instance_table in ('hermes_instance_migrations','hermes_memory_projections','hermes_instance_revisions','hermes_instance_events','hermes_instance_runtime_state','hermes_instances'):
                self.fixture.store.db.execute('DROP TABLE IF EXISTS '+instance_table)
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key LIKE 'migration_95_%' OR key LIKE 'migration_96_%' OR key LIKE 'migration_97_%' OR key LIKE 'migration_98_%' OR key LIKE 'migration_99_%'")
            self.fixture.store.db.execute('DROP TABLE legacy_fact_superseded_sources')
            self.fixture.store.db.execute('DROP TABLE legacy_fact_edit_parts')
            self.fixture.store.db.execute('DROP TABLE legacy_fact_edits')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_23_digest'")
            self.fixture.store.db.execute('DROP TABLE legacy_fact_withdrawal_sources')
            self.fixture.store.db.execute('DROP TABLE legacy_fact_withdrawals')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_22_digest'")
            self.fixture.store.db.execute('DROP TABLE legacy_tool_fact_parts')
            self.fixture.store.db.execute('DROP TABLE legacy_tool_facts')
            self.fixture.store.db.execute('DROP INDEX import_batch_scope_instance')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_21_digest'")
            self.fixture.store.db.execute('DROP TABLE trilium_push_observations')
            self.fixture.store.db.execute('DROP TABLE trilium_push_attempts')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_20_digest'")
            self.fixture.store.db.execute('DROP TABLE trilium_write_intents')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_19_digest'")
            self.fixture.store.db.execute('DROP TABLE trilium_connection_heads')
            self.fixture.store.db.execute('DROP TABLE trilium_connection_revisions')
            self.fixture.store.db.execute("DELETE FROM platform_meta WHERE key='migration_18_digest'")
            self.fixture.store.db.execute("UPDATE platform_meta SET value='17' WHERE key='schema_version'")
        self.fixture.store.close()
        reopened=PlatformStore(self.fixture.path)
        try:
            from seraph_platform.trilium_mapping import TriliumMapping
            self.assertEqual(TriliumMapping(reopened).get(self.fixture.session,self.fixture.scope,
                mapping_id=self.fixture.mapping),self.current)
            self.assertEqual(TriliumConnections(reopened).get(self.fixture.session,self.fixture.scope,
                instance_id=self.current['instance_id'])['revision'],0)
            self.assertEqual(reopened.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],reopened.SCHEMA_VERSION)
        finally:reopened.close()

    def test_configuration_change_during_io_prevents_plan_commit(self):
        self.configure(enabled=True)
        count=self.fixture.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0]
        def resolve(_):
            self.configure(expected_revision=1,enabled=False,operation_id='disable')
            return self.token
        with self.assertRaises(PlatformError) as caught:self.prepare(resolver=resolve)
        self.assertEqual(caught.exception.code,'REVISION_CONFLICT')
        self.assertEqual(count,self.fixture.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0])

    def test_no_credentials_or_unknown_instance_and_nonadmin_changes(self):
        for changes in [dict(credential_ref='Bearer synthetic-secret'),dict(endpoint=self.endpoint+'?token=secret'),
                        dict(instance_id='unknown-instance')]:
            with self.assertRaises(PlatformError):self.configure(**changes)
        principal=self.fixture.store.provision_principal(self.fixture.session,'Fixture nonadmin')
        self.fixture.store.set_grants(self.fixture.session,principal,self.fixture.scope,['read','write'])
        with self.assertRaises(PlatformError):
            self.registry.configure(Session(principal),self.fixture.scope,instance_id=self.current['instance_id'],
                endpoint=self.endpoint,credential_ref='secret://ref',expected_revision=0,reason='Fixture',operation_id='nonadmin')
        self.assertEqual(self.calls,[])

    def test_service_configuration_and_mapping_are_local_scoped_and_versioned(self):
        from seraph_platform.service import ToolService,Credential
        import hashlib
        f=self.fixture
        credential=Credential(hashlib.sha256(b'synthetic-fixture-token').hexdigest(),f.session.principal_id,
                              frozenset([f.scope]),f.store.clock()+3600)
        service=ToolService(f.store,[credential])
        def call(name,**args):return service.call(credential,name,dict(scope_id=f.scope,**args))
        config=call('trilium_connection_configure',instance_id=self.current['instance_id'],
            endpoint=self.endpoint,credential_ref='secret://trilium',expected_revision=0,
            reason='Synthetic local configuration',operation_id='service-config')
        self.assertFalse(config['values']['enabled'])
        self.assertEqual(config['values']['mode'],'read_only')
        self.assertEqual(config,call('trilium_connection_get',instance_id=self.current['instance_id']))
        self.assertEqual(self.current,call('trilium_mapping_get',mapping_id=f.mapping))
        self.assertIn('document',call('trilium_entity_snapshot',entity_id=f.entity))
        descriptors={item['name']:item for item in service.descriptors()}
        schema=descriptors['trilium_connection_configure']['inputSchema']['properties']
        self.assertEqual(schema['expected_revision']['minimum'],0)
        self.assertEqual(schema['enabled']['type'],'boolean')
        self.assertEqual(schema['timeout']['maximum'],300)
        self.assertEqual(schema['mode']['enum'],['read_only','read_write'])
        for unsafe in ('trilium_bind','trilium_acknowledge','trilium_prepare_html'):
            self.assertNotIn(unsafe,service.tools)
        with self.assertRaises(PlatformError):
            service.call(credential,'trilium_connection_get',dict(scope_id='outside',instance_id='fixture'))
        with self.assertRaises(PlatformError):
            call('trilium_connection_configure',instance_id=self.current['instance_id'],
                endpoint=self.endpoint,credential_ref='secret://trilium',expected_revision=0,
                reason='Stale revision',operation_id='stale-service-config')
        self.assertEqual(self.calls,[])

    def test_reader_cannot_observe_remote_before_write_permission(self):
        self.configure(enabled=True)
        f=self.fixture
        principal=f.store.provision_principal(f.session,'Read-only observer')
        f.store.set_grants(f.session,principal,f.scope,['read'])
        resolved=[]
        with self.assertRaises(PlatformError):
            self.registry.prepare(Session(principal),f.scope,instance_id=self.current['instance_id'],
                configuration_revision=1,mapping=f.sync,mapping_id=f.mapping,
                expected_revision=self.current['revision'],operation_id='reader-observe',
                resolver=lambda ref:resolved.append(ref) or self.token)
        self.assertEqual(resolved,[])
        self.assertEqual(self.calls,[])

    def test_authenticated_host_observation_default_gate_and_remote_plan(self):
        from seraph_platform.service import ToolService,Credential
        import hashlib
        f=self.fixture
        credential=Credential(hashlib.sha256(b'synthetic-fixture-token').hexdigest(),f.session.principal_id,
                              frozenset([f.scope]),f.store.clock()+3600)
        self.configure(enabled=True)
        args=dict(scope_id=f.scope,instance_id=self.current['instance_id'],configuration_revision=1,
                  mapping_id=f.mapping,expected_revision=self.current['revision'],operation_id='host-observe')
        resolved=[]
        def resolver(ref):resolved.append(ref);return self.token
        disabled=ToolService(f.store,[credential],trilium_resolver=resolver)
        with self.assertRaises(PlatformError) as caught:
            disabled.call(credential,'trilium_note_observe',args)
        self.assertEqual(caught.exception.code,'TRILIUM_HOST_READ_DISABLED')
        self.assertEqual(resolved,[])
        service=ToolService(f.store,[credential],trilium_resolver=resolver,trilium_read_enabled=True)
        before=f.store.get_accepted(f.session,f.scope,f.fact)
        prepared=service.call(credential,'trilium_note_observe',args)
        self.assertIn('plan_id',prepared)
        self.assertEqual(resolved,['secret://trilium'])
        self.assertEqual(before,f.store.get_accepted(f.session,f.scope,f.fact))
        self.assertEqual(len(self.calls),1)
        with self.assertRaises(PlatformError):
            service.call(credential,'trilium_note_observe',dict(args,raw_content='untrusted'))
        self.assertEqual(len(self.calls),1)
        schema={item['name']:item for item in service.descriptors()}['trilium_note_observe']['inputSchema']
        self.assertEqual(schema['properties']['configuration_revision'],{'type':'integer','minimum':1})
        with self.assertRaises(ValueError):ToolService(f.store,[credential],trilium_read_enabled=True)

    def test_host_observation_rejects_reader_and_stale_config_before_network(self):
        from seraph_platform.trilium_tools import TriliumTools
        self.configure(enabled=True)
        f=self.fixture
        host=TriliumTools(f.store,resolver=lambda _:self.token,read_enabled=True)
        args=dict(instance_id=self.current['instance_id'],configuration_revision=2,
                  mapping_id=f.mapping,expected_revision=self.current['revision'],operation_id='stale-host-observe')
        with self.assertRaises(PlatformError):host.observe(f.session,f.scope,**args)
        principal=f.store.provision_principal(f.session,'Unprivileged observer')
        f.store.set_grants(f.session,principal,f.scope,['read','write'])
        with self.assertRaises(PlatformError):host.observe(Session(principal),f.scope,**dict(args,configuration_revision=1))
        self.assertEqual(self.calls,[])

    def test_host_observation_sanitizes_missing_secret(self):
        from seraph_platform.trilium_tools import TriliumTools
        self.configure(enabled=True)
        host=TriliumTools(self.fixture.store,resolver=lambda _:None,read_enabled=True)
        with self.assertRaises(PlatformError) as caught:
            host.observe(self.fixture.session,self.fixture.scope,instance_id=self.current['instance_id'],
                configuration_revision=1,mapping_id=self.fixture.mapping,
                expected_revision=self.current['revision'],operation_id='missing-secret')
        self.assertEqual(caught.exception.code,'TRILIUM_CREDENTIAL_UNAVAILABLE')
        self.assertEqual(self.calls,[])

    def test_observation_through_authenticated_mcp_http(self):
        from seraph_platform.service import ToolService,Credential,local_server
        import hashlib,http.client,json,threading
        f=self.fixture
        token='synthetic-mcp-fixture-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),f.session.principal_id,
                              frozenset([f.scope]),f.store.clock()+3600)
        self.configure(enabled=True)
        service=ToolService(f.store,[credential],trilium_resolver=lambda _:self.token,trilium_read_enabled=True)
        server=local_server(service)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        thread.start()
        def stop():server.shutdown();thread.join(5);server.server_close()
        self.addCleanup(stop)
        args=dict(scope_id=f.scope,instance_id=self.current['instance_id'],configuration_revision=1,
                  mapping_id=f.mapping,expected_revision=self.current['revision'],operation_id='mcp-observe')
        def rpc(arguments,bearer,name='trilium_note_observe'):
            connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call',
                    'params':{'name':name,'arguments':arguments}}),
                    {'Authorization':'Bearer '+bearer,'Content-Type':'application/json',
                     'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
                response=connection.getresponse()
                return response.status,json.loads(response.read())
            finally:connection.close()
        self.assertEqual(rpc(args,'wrong')[0],401)
        self.assertEqual(self.calls,[])
        status,value=rpc(args,token)
        self.assertEqual(status,200)
        self.assertFalse(value['result']['isError'])
        prepared=json.loads(value['result']['content'][0]['text'])
        self.assertIn('plan_id',prepared)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.calls[0][3]['action'],'observe')
        apply_args=dict(scope_id=f.scope,plan_id=prepared['plan_id'],configuration_revision=1,
                        expected_revision=self.current['revision'],reason='MCP reviewed note correction',
                        operation_id='mcp-pull-apply')
        status,applied=rpc(apply_args,token,'trilium_pull_apply')
        self.assertEqual(status,200)
        self.assertFalse(applied['result']['isError'])
        self.assertTrue(json.loads(applied['result']['content'][0]['text'])['applied'])
        self.assertEqual(len(self.calls),2)
        self.assertEqual(rpc(apply_args,token,'trilium_pull_apply')[1],applied)
        self.assertEqual(len(self.calls),2)

    def test_host_admin_revocation_during_observation_creates_no_plan(self):
        from seraph_platform.trilium_tools import TriliumTools
        self.configure(enabled=True)
        f=self.fixture
        count=f.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0]
        def resolver(ref):
            f.store.db.execute('UPDATE principals SET admin=0 WHERE id=?',(f.session.principal_id,))
            return self.token
        host=TriliumTools(f.store,resolver=resolver,read_enabled=True)
        with self.assertRaises(PlatformError):
            host.observe(f.session,f.scope,instance_id=self.current['instance_id'],configuration_revision=1,
                mapping_id=f.mapping,expected_revision=self.current['revision'],operation_id='revoked-observe')
        self.assertEqual(count,f.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0])
        self.assertEqual(len(self.calls),1)

    def test_cli_read_gate_requires_explicit_private_secret_map(self):
        from seraph_platform.service import main
        from unittest.mock import patch
        import contextlib,io
        with contextlib.redirect_stderr(io.StringIO()),patch('seraph_platform.service.load_credentials') as load:
            self.assertEqual(main(['--database',str(self.fixture.path),'--credentials','missing',
                                   '--enable-trilium-read']),1)
        load.assert_not_called()

    def host_pull(self):
        from seraph_platform.trilium_tools import TriliumTools
        self.configure(enabled=True)
        host=TriliumTools(self.fixture.store,resolver=lambda _:self.token,read_enabled=True)
        plan=host.observe(self.fixture.session,self.fixture.scope,instance_id=self.current['instance_id'],
            configuration_revision=1,mapping_id=self.fixture.mapping,
            expected_revision=self.current['revision'],operation_id='host-pull-observe')
        args=dict(plan_id=plan['plan_id'],configuration_revision=1,expected_revision=self.current['revision'],
                  reason='Reviewed synthetic note correction',operation_id='host-pull-apply')
        return host,args

    def test_host_pull_reobserves_applies_and_replays_without_network(self):
        host,args=self.host_pull()
        f=self.fixture
        result=host.apply_pull(f.session,f.scope,**args)
        self.assertTrue(result['applied'])
        self.assertEqual(len(self.calls),2)
        self.assertEqual(f.store.get_accepted(f.session,f.scope,f.fact)['body']['text'],'Corrected relation')
        self.assertEqual(result,host.apply_pull(f.session,f.scope,**args))
        self.assertEqual(len(self.calls),2)
        with self.assertRaises(PlatformError) as caught:
            host.apply_pull(f.session,f.scope,**dict(args,reason='Different input'))
        self.assertEqual(caught.exception.code,'OPERATION_REUSED')
        self.assertEqual(len(self.calls),2)

    def test_host_pull_rejects_changed_remote_content_or_blob(self):
        host,args=self.host_pull()
        f=self.fixture
        before=f.store.get_accepted(f.session,f.scope,f.fact)
        original=self.reply['content']
        for changes in (dict(content=original+' '),dict(content=original,blob_id='changed-blob')):
            self.reply.update(changes)
            with self.assertRaises(PlatformError) as caught:host.apply_pull(f.session,f.scope,**args)
            self.assertEqual(caught.exception.code,'TRILIUM_REMOTE_STALE')
            self.assertEqual(before,f.store.get_accepted(f.session,f.scope,f.fact))
        self.assertEqual(self.current['revision'],f.sync.get(f.session,f.scope,mapping_id=f.mapping)['revision'])

    def test_host_pull_config_change_during_network_rolls_back(self):
        host,args=self.host_pull()
        f=self.fixture
        before=f.store.get_accepted(f.session,f.scope,f.fact)
        def resolver(ref):
            self.configure(expected_revision=1,enabled=False,operation_id='disable-pull-during-read')
            return self.token
        host._resolver=resolver
        with self.assertRaises(PlatformError):host.apply_pull(f.session,f.scope,**args)
        self.assertEqual(before,f.store.get_accepted(f.session,f.scope,f.fact))
        self.assertEqual(self.current['revision'],f.sync.get(f.session,f.scope,mapping_id=f.mapping)['revision'])

    def test_host_pull_receipt_survives_reopen_with_network_disabled(self):
        from seraph_platform.trilium_tools import TriliumTools
        host,args=self.host_pull()
        f=self.fixture
        applied=host.apply_pull(f.session,f.scope,**args)
        reopened=PlatformStore(f.path)
        try:
            disabled=TriliumTools(reopened)
            self.assertEqual(applied,disabled.apply_pull(f.session,f.scope,**args))
            self.assertEqual(len(self.calls),2)
            self.assertEqual(reopened.get_accepted(f.session,f.scope,f.fact)['body']['text'],'Corrected relation')
        finally:reopened.close()
