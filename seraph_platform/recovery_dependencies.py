"""Deterministic Core-only recovery inventory. Never opens external credentials.

This report describes the verified snapshot, not current remote state, account
validity, executor ownership, or permission to activate a restored service.
"""

SCHEMA='seraph.recovery-dependencies/1'


def inventory(connection):
    tables={row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    def count(table):
        # Identifiers are internal constants, never caller-supplied SQL.
        return connection.execute('SELECT count(*) FROM '+table).fetchone()[0] if table in tables else None
    bindings=count('gateway_authorization_bindings')
    oauth={'history_rows':bindings,'current_active':None,'current_suspended':None,
           'history_without_current_binding':None,'private_vault_included':False,
           'original_guard_files_included':False,'current_private_grants_verified':False}
    if bindings is not None:
        columns={row[1] for row in connection.execute('PRAGMA table_info(gateway_authorization_bindings)')}
        current=' FROM gateway_authorization_bindings b JOIN gateway_upstream_heads h ON h.scope_id=b.scope_id AND h.upstream_id=b.upstream_id AND h.revision=b.upstream_revision'
        oauth['current_active']=connection.execute('SELECT count(*)'+current+(" WHERE b.state='active'" if 'state' in columns else '')).fetchone()[0]
        oauth['current_suspended']=connection.execute('SELECT count(*)'+current+" WHERE b.state='suspended'").fetchone()[0] if 'state' in columns else 0
        # Configuration changes can leave a head without a binding. Historical
        # key OR reference still forbids static fallback in the live resolver.
        oauth['history_without_current_binding']=connection.execute('''SELECT count(*) FROM gateway_upstream_heads h JOIN gateway_upstream_revisions r USING(scope_id,upstream_id,revision)
          WHERE NOT EXISTS(SELECT 1 FROM gateway_authorization_bindings b WHERE b.scope_id=h.scope_id AND b.upstream_id=h.upstream_id AND b.upstream_revision=h.revision)
          AND EXISTS(SELECT 1 FROM gateway_authorization_bindings b WHERE (b.scope_id=h.scope_id AND b.upstream_id=h.upstream_id) OR b.reference=json_extract(r.config_json,'$.credential_ref'))''').fetchone()[0]
    gateway={'connections':count('gateway_upstream_heads'),'unresolved_calls':None,
             'unresolved_issued_calls':None,'unknown_results':None,
             'recorded_executor_identities':count('gateway_call_executors'),
             'original_executor_files_included':False,'executor_ownership_verified':False}
    if {'gateway_calls','gateway_call_results','gateway_call_attempts'}<=tables:
        gateway['unresolved_calls']=connection.execute('SELECT count(*) FROM gateway_calls c WHERE NOT EXISTS(SELECT 1 FROM gateway_call_results r WHERE r.call_id=c.id)').fetchone()[0]
        gateway['unresolved_issued_calls']=connection.execute('SELECT count(*) FROM gateway_calls c JOIN gateway_call_attempts a ON a.call_id=c.id WHERE NOT EXISTS(SELECT 1 FROM gateway_call_results r WHERE r.call_id=c.id)').fetchone()[0]
        gateway['unknown_results']=connection.execute("SELECT count(*) FROM gateway_call_results WHERE outcome='unknown'").fetchone()[0]
    observations={'keyed_runs':None,'private_key_included':False,
                  'private_key_verified':False,'required_before_new_recording':None,
                  'historical_metadata_read_requires_key':False}
    if {'recall_observation_runs','operations','principals'}<=tables:
        observations['keyed_runs']=connection.execute('''SELECT count(*)
            FROM recall_observation_runs r JOIN principals p ON p.id=r.principal_id
            JOIN operations o ON o.workspace_id=p.workspace_id AND o.principal_id=r.principal_id
                             AND o.operation_id=r.operation_id
            WHERE r.origin='workbench' AND json_extract(o.result_json,'$._observation_key_id') IS NOT NULL''').fetchone()[0]
        observations['required_before_new_recording']=observations['keyed_runs']>0
    return {'schema':SCHEMA,'coverage':'core_snapshot_only','upstream_oauth':oauth,'gateway':gateway,
            'query_observations':observations,
            'external_configuration':{
                'trilium_connections':count('trilium_connection_heads'),
                'plugin_configurations':count('plugin_heads'),
                'accounts_and_sessions_included':False,'model_etapi_git_credentials_included':False,
                'agent_files_and_delivery_queues_included':False,'service_proxy_configuration_included':False},
            'required_checks':['original_host_database_and_guard_identity','upstream_grant_and_refresh_state',
                'unresolved_remote_operations_without_replay','existing_accounts_sessions_and_permissions',
                'existing_model_trilium_git_and_agent_dependencies','all_old_processes_stopped',
                'post_snapshot_changes_reconciled','explicit_service_and_scope_resume']
                +(['original_query_observation_private_key_before_recording']
                  if observations['required_before_new_recording'] else []),
            'credentials_read':False,'external_state_verified':False,
            'snapshot_age_proves_remote_state':False,'ready_for_service_resume':False}
