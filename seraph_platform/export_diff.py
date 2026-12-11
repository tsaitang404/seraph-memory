"""Read-only recovery accounting between two verified frozen snapshots.

Row payloads and primary-key values never leave this module. Classification is
for review, not authority to replay SQL, reset grants or downgrade the engine.
"""
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .core import fail
from .frozen_export import verify,file_sha,sha,DB,MANIFEST

SCHEMA='seraph.frozen-export-diff/1'
SECURITY={'workspaces','principals','scopes','scope_grants'}
RUNTIME={'read_mutation_events','jobs','outbox','outbox_deliveries','pipeline_cursors','scope_maintenance_heads','scope_maintenance_revisions','sqlite_sequence','sqlite_stat1','sqlite_stat4','operations'}
CONFIG={'model_configurations','model_configuration_heads','skill_heads','skill_revisions','automation_policy_heads','automation_policy_revisions','promotion_policy_heads','promotion_policy_revisions'}
PROVENANCE={'sources','source_revisions','l1_archives','session_snapshots','session_snapshot_parts','import_batches','import_items','trilium_notes'}
LEGACY={'legacy_refs','legacy_fact_entity_links','trilium_bindings','legacy_tool_facts','legacy_tool_fact_parts','legacy_fact_edits','legacy_fact_edit_parts','legacy_fact_withdrawals','legacy_fact_withdrawal_sources','legacy_fact_superseded_sources','legacy_http_revisions','legacy_http_heads'}
KNOWLEDGE={'evidence_contributions','evidence_producer_bindings','evidence_contribution_withdrawals','acceptance_history','acceptances','assertion_evidence','assertion_keys','assertion_revisions','assertion_vectors','assertions','cache_compressions','cache_revisions','entities','entity_keys','entity_revisions','entity_type_revisions','extraction_claims','identity_attestation_heads','identity_attestations','knowledge_feedback','memory_caches','migration_decision_events','migration_decision_heads','migration_review_holds','migration_review_resolutions','promotion_records','review_heads','review_revisions','source_attestation_heads','source_attestations'}
SYNC={'trilium_adoption_cancellations','trilium_adoptions','trilium_adoption_attempts','trilium_adoption_confirmations','trilium_connection_heads','trilium_connection_revisions','trilium_push_attempts','trilium_push_observations','trilium_sync_baselines','trilium_sync_html_observations','trilium_sync_maps','trilium_sync_plans','trilium_sync_sources','trilium_write_intents'}
SYNC.update({'trilium_identity_reviews','trilium_identity_review_attempts','trilium_identity_review_observations','trilium_identity_review_confirmations','trilium_identity_review_cancellations'})
# Original import rows are immutable after a completed import even when the
# construction phase did not enforce that with SQL triggers.
IMPORT_HISTORY={'import_items','legacy_refs','trilium_notes','trilium_bindings','legacy_fact_entity_links'}


def category(table):
    if table in SECURITY:return 'security_and_scope'
    if table in RUNTIME:return 'runtime_and_audit'
    if table in CONFIG:return 'processing_configuration'
    if table in PROVENANCE:return 'source_provenance'
    if table in LEGACY:return 'legacy_identity_and_history'
    if table in SYNC:return 'external_sync_state'
    if table=='platform_meta':return 'platform_metadata'
    if table in KNOWLEDGE:return 'knowledge_and_review'
    return 'unclassified'


def _value(value):
    if isinstance(value,bytes):return {'$blob_sha256':hashlib.sha256(value).hexdigest(),'bytes':len(value)}
    return value


def _index(connection,table):
    if not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',table):fail('DIFF_SCHEMA_UNSUPPORTED','Unexpected table identifier.')
    columns=connection.execute('PRAGMA table_info("'+table+'")').fetchall()
    keys=[row['name'] for row in sorted(columns,key=lambda row:row['pk']) if row['pk']]
    if table=='sqlite_sequence' and not keys:keys=['name']
    rows={};bag=Counter()
    for row in connection.execute('SELECT * FROM "'+table+'"'):
        fingerprint=sha({key:_value(value) for key,value in dict(row).items()})
        if not keys:bag[fingerprint]+=1;continue
        raw_key=tuple(row[key] for key in keys);key=sha([table,[_value(value) for value in raw_key]])
        if key in rows:fail('DIFF_ROW_IDENTITY_AMBIGUOUS','A table has repeated or ambiguous primary-key identities.')
        rows[key]=(fingerprint,raw_key)
    return keys,rows,bag


def _row(connection,table,keys,values):
    identifiers=['"'+key.replace('"','""')+'" IS ?' for key in keys]
    return dict(connection.execute('SELECT * FROM "'+table+'" WHERE '+' AND '.join(identifiers),values).fetchone())


def _append_only(connection):
    flags={}
    for row in connection.execute("SELECT tbl_name,sql FROM sqlite_master WHERE type='trigger'"):
        for action in ('UPDATE','DELETE'):
            expression=r'BEFORE\s+'+action+r'\s+ON\s+"?'+re.escape(row['tbl_name'])+r'"?\s+BEGIN\s+SELECT\s+RAISE\s*\(\s*ABORT'
            if re.search(expression,row['sql'] or '',re.I):flags.setdefault(row['tbl_name'],set()).add(action)
    return IMPORT_HISTORY|{table for table,actions in flags.items() if actions=={'UPDATE','DELETE'}}


def compare(baseline,current):
    baseline,current=Path(baseline).absolute(),Path(current).absolute()
    before=verify(baseline);after=verify(current)
    manifests=[json.loads((path/MANIFEST).read_bytes()) for path in (baseline,current)]
    if any(file_sha(path/MANIFEST)!=verified['manifest_sha256'] for path,verified in zip((baseline,current),(before,after))):
        fail('DIFF_SOURCE_CHANGED','A source manifest changed after verification.')
    left,right=manifests
    if left['workspace_id']!=right['workspace_id']:fail('DIFF_WORKSPACE_MISMATCH','Snapshots belong to different workspaces.')
    if left['schema_version']!=right['schema_version'] or left['inventory']['schema_sha256']!=right['inventory']['schema_sha256']:
        fail('DIFF_SCHEMA_DIVERGED','Schema changes require a separate recovery compatibility review.')
    if set(left['inventory']['tables'])!=set(right['inventory']['tables']):fail('DIFF_SCHEMA_DIVERGED','Table coverage differs.')
    tables=[];violations=[];totals=Counter();categories={}
    with closing(sqlite3.connect((baseline/DB).as_uri()+'?mode=ro&immutable=1',uri=True)) as old,closing(sqlite3.connect((current/DB).as_uri()+'?mode=ro&immutable=1',uri=True)) as new:
        old.row_factory=new.row_factory=sqlite3.Row;immutable=_append_only(old)
        for name in sorted(left['inventory']['tables']):
            first,last=left['inventory']['tables'][name],right['inventory']['tables'][name]
            changes=[];counts=Counter()
            if first!=last:
                keys,a,bag_a=_index(old,name);other_keys,b,bag_b=_index(new,name)
                if keys!=other_keys:fail('DIFF_SCHEMA_DIVERGED','Primary-key definitions differ.')
                if not keys:
                    for fingerprint in sorted(set(bag_a)|set(bag_b)):
                        delta=bag_b[fingerprint]-bag_a[fingerprint]
                        if delta:
                            action='added' if delta>0 else 'removed';counts[action]+=abs(delta)
                            changes.append({'action':action,'row_sha256':fingerprint,'count':abs(delta)})
                else:
                    for key in sorted(set(a)|set(b)):
                        if key not in a:action='added'
                        elif key not in b:action='removed'
                        elif a[key][0]!=b[key][0]:action='modified'
                        else:continue
                        counts[action]+=1
                        change={'action':action,'key_sha256':key,'before_row_sha256':a[key][0] if key in a else None,
                            'after_row_sha256':b[key][0] if key in b else None}
                        if action=='modified':
                            old_row,new_row=_row(old,name,keys,a[key][1]),_row(new,name,keys,b[key][1])
                            change['changed_columns']=[column for column in old_row if sha(_value(old_row[column]))!=sha(_value(new_row[column]))]
                        changes.append(change)
            counts={action:counts[action] for action in ('added','modified','removed')}
            kind=category(name)
            if any(counts.values()):
                totals.update(counts);group=categories.setdefault(kind,Counter());group.update(counts)
            if name in immutable and (counts['modified'] or counts['removed']):
                violations.append({'table':name,'modified':counts['modified'],'removed':counts['removed']})
            tables.append({'table':name,'category':kind,'before_rows':first['rows'],'after_rows':last['rows'],
                'append_only_history':name in immutable,'counts':counts,'changes':changes})
    # Verify both sources again, not just their saved summaries. Their original
    # timestamps are retained; this does not observe an online database.
    for path,original in ((baseline,before),(current,after)):
        final=verify(path)
        if (final['manifest_sha256'],final['database_sha256'])!=(original['manifest_sha256'],original['database_sha256']):
            fail('DIFF_SOURCE_CHANGED','A frozen source changed while comparing it.')
    summary={'tables_compared':len(tables),'changed_tables':sum(any(row['counts'].values()) for row in tables),
        'added_rows':totals['added'],'modified_rows':totals['modified'],'removed_rows':totals['removed'],
        'logical_data_identical':not any(totals.values()),'append_only_history_preserved':not violations,
        'security_changes_present':bool(categories.get('security_and_scope')),
        'external_sync_changes_present':bool(categories.get('external_sync_state')),
        'platform_metadata_changes_present':bool(categories.get('platform_metadata')),
        'unclassified_changes_present':bool(categories.get('unclassified'))}
    return {'schema':SCHEMA,'workspace_id':left['workspace_id'],'schema_version':left['schema_version'],
        'baseline_manifest_sha256':before['manifest_sha256'],'current_manifest_sha256':after['manifest_sha256'],
        'baseline_database_sha256':before['database_sha256'],'current_database_sha256':after['database_sha256'],
        'summary':summary,'categories':{name:dict(values) for name,values in sorted(categories.items())},
        'lineage_violations':violations,'tables':tables,'automatic_merge_performed':False,
        'ready_for_rollback':False,'online_accessed':False,'payloads_included':False,
        'interpretation':'Row differences are recovery evidence, not SQL replay or semantic merge approval.'}
