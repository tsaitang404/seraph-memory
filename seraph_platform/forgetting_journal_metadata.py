"""Strict v1 journal snapshot schema: IDs, counts and fixed coverage labels only."""
import uuid


def _id(value):
    if not isinstance(value,str) or str(uuid.UUID(value))!=value:raise ValueError()


def _int(value,minimum=0):
    if type(value) is not int or not minimum<=value<=9223372036854775807:raise ValueError()


def validate(snapshot):
    fields={'scope_id','source_id','targets','lineage','scope_event_watermark','total_assertions','assertions','source_linked_vectors','related_l1_caches','potential_trilium_mappings','blockers','shared_evidence_requires_manual_review','proposed_boundary','entities','unresolved','execution_available','deletion_authorized','physical_deletion_performed'}
    if not isinstance(snapshot,dict) or set(snapshot)!=fields:raise ValueError()
    _id(snapshot['scope_id']);_id(snapshot['source_id'])
    if snapshot['proposed_boundary']!='exact_listed_source_revisions_in_current_core' or snapshot['entities']!='preserve_shared_entities':raise ValueError()
    if snapshot['unresolved']!=['historical_unrecorded_restores','free_text_copies','agent_contexts','external_mirror_contents','backups','provider_retention']:raise ValueError()
    for name in ('execution_available','deletion_authorized','physical_deletion_performed'):
        if snapshot[name] is not False:raise ValueError()
    if snapshot['blockers']!=[] or type(snapshot['shared_evidence_requires_manual_review']) is not bool:raise ValueError()
    for name in ('scope_event_watermark','total_assertions','source_linked_vectors'):_int(snapshot[name])
    arrays=(snapshot['assertions'],snapshot['related_l1_caches'],snapshot['potential_trilium_mappings'])
    if any(not isinstance(rows,list) or len(rows)>500 for rows in arrays) or snapshot['total_assertions']!=len(snapshot['assertions']):raise ValueError()
    for item in snapshot['assertions']:
        if set(item)!={'assertion_id','current_revision','accepted_revision','acceptance_revision','acceptance_status','affected_revisions','affects_current','affects_accepted','other_source_revision_links'}:raise ValueError()
        _id(item['assertion_id']);_int(item['current_revision'],1);_int(item['affected_revisions'],1);_int(item['other_source_revision_links'])
        for field in ('accepted_revision','acceptance_revision'):
            if item[field] is not None:_int(item[field],1)
        if item['acceptance_status'] not in (None,'accepted','disputed','retracted'):raise ValueError()
        for field in ('affects_current','affects_accepted'):
            _int(item[field])
            if item[field] not in (0,1):raise ValueError()
    for item in snapshot['related_l1_caches']:
        if set(item)!={'cache_id','current_revision','affects_current'}:raise ValueError()
        _id(item['cache_id']);_int(item['current_revision'],1);_int(item['affects_current'])
        if item['affects_current'] not in (0,1):raise ValueError()
    for item in snapshot['potential_trilium_mappings']:
        if set(item)!={'mapping_id','revision'}:raise ValueError()
        _id(item['mapping_id']);_int(item['revision'],1)
    if not isinstance(snapshot['targets'],list) or not 1<=len(snapshot['targets'])<=100:raise ValueError()
    for target in snapshot['targets']:
        if set(target)!={'source_id','source_revision'}:raise ValueError()
        _id(target['source_id']);_int(target['source_revision'],1)
    graph=snapshot['lineage']
    if set(graph)!={'schema','source_id','nodes','edges','truncated','truncation_reasons','cycle_detected','cycle_detection_scope','coverage','restore_inventory','history_semantics','snapshot_semantics','deletion_plan','deletion_authorized','writes_performed','network_request_made'}:raise ValueError()
    if graph['schema']!='seraph.source-descendants/1' or graph['source_id']!=snapshot['source_id']:raise ValueError()
    if graph['truncated'] is not False or graph['truncation_reasons']!=[] or type(graph['cycle_detected']) is not bool:raise ValueError()
    if graph['cycle_detection_scope']!='returned_edges_only' or graph['history_semantics']!='any_recorded_parent_link_not_current_validity' or graph['snapshot_semantics']!='single_core_observation':raise ValueError()
    for name in ('deletion_plan','deletion_authorized','writes_performed','network_request_made'):
        if graph[name] is not False:raise ValueError()
    expected={'explicit_attestation_history':True,'l1_archives':True,'l1_compression':True,'legacy_ingress':True,'cache_restore_links':'bounded_current_metadata_scan','historical_unrecorded_restores':'unknown','historical_restore_metadata':'not_inspected','free_text_copies':'unknown','external_copies':'not_inspected'}
    if graph['coverage']!=expected:raise ValueError()
    if any(type(graph['coverage'][key]) is not type(value) for key,value in expected.items()):raise ValueError()
    scan=graph['restore_inventory']
    if set(scan)!={'cache_revisions_scanned','scan_limit','scan_limited','invalid_metadata','metadata_semantics'}:raise ValueError()
    _int(scan['cache_revisions_scanned']);_int(scan['scan_limit'],1)
    if scan['scan_limited'] is not False or scan['invalid_metadata'] is not False or scan['metadata_semantics']!='current_controlled_restore_metadata':raise ValueError()
    if not isinstance(graph['nodes'],list) or not 1<=len(graph['nodes'])<=100 or not isinstance(graph['edges'],list) or len(graph['edges'])>300:raise ValueError()
    pairs=set()
    for node in graph['nodes']:
        if set(node)!={'source_id','source_revision','depth'}:raise ValueError()
        _id(node['source_id']);_int(node['source_revision'],1);_int(node['depth']);pairs.add((node['source_id'],node['source_revision']))
    if pairs!={(t['source_id'],t['source_revision']) for t in snapshot['targets']} or len(pairs)!=len(graph['nodes']):raise ValueError()
    for edge in graph['edges']:
        if set(edge)!={'parent_source_id','parent_source_revision','child_source_id','child_source_revision','kind'}:raise ValueError()
        _id(edge['parent_source_id']);_id(edge['child_source_id']);_int(edge['parent_source_revision'],1);_int(edge['child_source_revision'],1)
        if edge['kind'] not in ('attestation','l1_archive','l1_compression','legacy_ingress','l1_restore','l1_append'):raise ValueError()
        if (edge['parent_source_id'],edge['parent_source_revision']) not in pairs or (edge['child_source_id'],edge['child_source_revision']) not in pairs:raise ValueError()
