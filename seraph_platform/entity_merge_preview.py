"""Privileged, revision-bound merge impact inventory. No merge authorization."""
import json
from .core import fail,text,revision,digest,PlatformError
from .privacy import credential_like
from .entity_identity import domain_key
from .entity_reference_inventory import EntityReferenceInventory,quoted
from .entity_merge_handling import merge_handling


class EntityMergePreview:
    MAX_KEYS=64

    def __init__(self,store):self.store=store

    def _keys(self,scope,entity):
        rows=self.store.db.execute('SELECT namespace,external_key FROM entity_keys WHERE scope_id=? AND entity_id=? ORDER BY namespace,external_key LIMIT ?',
                                  (scope,entity,self.MAX_KEYS+1)).fetchall()
        if len(rows)>self.MAX_KEYS:fail('MERGE_PREVIEW_LIMIT','Entity key inventory exceeds the preview budget.')
        result=[];normalized={};invalid=False
        for namespace,key in rows:
            value=key
            if namespace=='domain':
                try:value=domain_key(key)
                except PlatformError as error:
                    if error.code!='IDENTITY_KEY_INVALID':raise
                    invalid=True;value=None
            if value is not None:normalized.setdefault(namespace,set()).add(value)
            result.append({'namespace':'[redacted]' if credential_like(namespace) else namespace,
                           'key_fingerprint':digest([namespace,key]),'normalization_valid':value is not None})
        return result,normalized,invalid

    def _typed_references(self,scope,source_members,target_members,catalogue):
        known=catalogue.entity_columns();columns=catalogue.columns
        result=[]
        for table,column in sorted(known):
            where=' AND scope_id=?' if 'scope_id' in columns[table] else ''
            counts=[]
            for members in (source_members,target_members):
                encoded=json.dumps(sorted(members));args=(encoded,scope) if where else (encoded,)
                counts.append(self.store.db.execute('SELECT COUNT(*) FROM '+quoted(table)+' WHERE '+quoted(column)+' IN (SELECT value FROM json_each(?))'+where,args).fetchone()[0])
            if any(counts):result.append({'table':table,'column':column,'source_rows':counts[0],'target_rows':counts[1]})
        return result

    def preview(self,session,scope_id,*,source_entity_id,target_entity_id,
                expected_source_revision,expected_target_revision,max_revisions=1000,endpoint_reviews=None):
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read');self.store._admin(session)
            if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:
                fail('MERGE_PREVIEW_CONTEXT','Use an independent read-only preview context.')
            source=text(source_entity_id,'source_entity_id');target=text(target_entity_id,'target_entity_id')
            left_revision=revision(expected_source_revision);right_revision=revision(expected_target_revision)
            if source==target:fail('INPUT_INVALID','Choose two distinct existing entities.')
            if type(max_revisions) is not int or not 1<=max_revisions<=2000:fail('INPUT_INVALID','Use a preview revision budget from 1 to 2000.')
            left=self.store.get_entity(session,scope_id,source);right=self.store.get_entity(session,scope_id,target)
            if left['current_revision']!=left_revision or right['current_revision']!=right_revision:
                fail('REVISION_CONFLICT','Entity changed; read current revisions and preview again.')
            keys_left,normalized_left,invalid_left=self._keys(scope_id,source)
            keys_right,normalized_right,invalid_right=self._keys(scope_id,target)
            from .trust import EvidenceTrust
            trust=EvidenceTrust(self.store)
            identity_left=trust._identity_state(session,scope_id,source);identity_right=trust._identity_state(session,scope_id,target)
            blockers={'MERGE_APPLY_NOT_IMPLEMENTED','REFERENCE_CATALOG_INCOMPLETE'}
            if any(state['status']!='verified' for state in (identity_left,identity_right)):blockers.add('IDENTITY_PROOF_REVIEW_REQUIRED')
            if left['type_key']!=right['type_key']:blockers.add('ENTITY_TYPE_MISMATCH')
            if invalid_left or invalid_right:blockers.add('INVALID_DOMAIN_KEY')
            different={key for key in normalized_left.keys()&normalized_right.keys() if normalized_left[key]!=normalized_right[key]}
            # A registration key (especially a legacy integer ID) is not proof
            # that two real-world objects differ. Other namespaces need review.
            if 'domain' in different:blockers.add('DOMAIN_IDENTITY_REVIEW_REQUIRED')
            if different-{'domain'}:blockers.add('KEY_NAMESPACE_REVIEW_REQUIRED')
            from .entity_merge_components import component_inventory,projected_key_owners
            key_cache={source:(keys_left,normalized_left,invalid_left),target:(keys_right,normalized_right,invalid_right)}
            def component_keys(entity):
                if entity not in key_cache:key_cache[entity]=self._keys(scope_id,entity)
                return key_cache[entity]
            components=component_inventory(self.store,session,scope_id,source,target,component_keys)
            source_members={item['entity_id'] for item in components['source']['members']};target_members={item['entity_id'] for item in components['target']['members']}
            members=source_members|target_members;destination=components['target']['canonical_id']
            if not components['disjoint']:blockers.add('SAME_CANONICAL_IDENTITY')
            if components['source']['canonical_id']!=source or destination!=target:blockers.add('CANONICAL_ENDPOINT_REQUIRED')
            for side in ('source','target'):
                if not components[side]['type_consistent']:blockers.add('COMPONENT_TYPE_REVIEW_REQUIRED')
                if len(components[side]['members'])>1 and not components[side]['identities_verified']:blockers.add('COMPONENT_IDENTITY_PROOF_REVIEW_REQUIRED')
            if components['distinct_normalized_domains']>1:blockers.add('COMPONENT_DOMAIN_IDENTITY_REVIEW_REQUIRED')
            if any(item['invalid_domain_key'] for side in ('source','target') for item in components[side]['members']):blockers.add('INVALID_DOMAIN_KEY')
            source_json=json.dumps(sorted(members))

            if self.store.db.execute("SELECT 1 FROM assertion_revisions WHERE scope_id=? AND (NOT json_valid(body_json) OR json_type(CASE WHEN json_valid(body_json) THEN body_json ELSE '{}' END)!='object') LIMIT 1",(scope_id,)).fetchone():
                fail('MAPPING_INTEGRITY','Assertion body inventory is invalid; do not infer an empty impact.')
            rows=self.store.db.execute('''SELECT r.assertion_id,r.revision,length(CAST(r.body_json AS BLOB)) body_bytes,a.current_revision,
                c.accepted_revision,c.revision AS acceptance_revision,c.status AS acceptance_status
                FROM assertion_revisions r JOIN assertions a ON a.id=r.assertion_id AND a.scope_id=r.scope_id
                LEFT JOIN acceptances c ON c.assertion_id=a.id
                WHERE r.scope_id=? AND (json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?))
                    OR json_extract(r.body_json,'$.object_entity_id') IN (SELECT value FROM json_each(?))
                    OR EXISTS(SELECT 1 FROM assertion_interpretations i WHERE i.scope_id=r.scope_id AND i.assertion_id=r.assertion_id
                        AND i.assertion_revision=r.revision AND i.retained_entity_id IN (SELECT value FROM json_each(?))))
                ORDER BY r.assertion_id,r.revision LIMIT ?''',(scope_id,source_json,source_json,source_json,max_revisions+1)).fetchall()
            if len(rows)>max_revisions or sum(r['body_bytes'] for r in rows)>800000:fail('MERGE_PREVIEW_LIMIT','Affected revision inventory exceeds the preview budget; no partial plan is returned.')
            from .identity_fact_retention import prepare as retain_identity_facts
            identity_keys,identity_retention=retain_identity_facts(self.store,scope_id,rows,members)
            retained_identity_ids={item[0] for item in identity_keys}
            key_owners,key_inventory=projected_key_owners(self.store,scope_id,members,destination,max_revisions,retained_identity_keys=identity_keys)
            impacts=[];collisions=[];proposed={}
            collision_pairs=set()
            def collision(left_id,right_id):
                pair=tuple(sorted((left_id,right_id)))
                if pair in collision_pairs:return
                collision_pairs.add(pair)
                if len(collision_pairs)>1000:fail('MERGE_PREVIEW_LIMIT','Identity collision inventory exceeds its complete-response budget.')
                collisions.append({'assertion_id':left_id,'other_assertion_id':right_id});blockers.add('ASSERTION_IDENTITY_COLLISION')
            from .assertion_interpretation import AssertionInterpretation
            interpretation_api=AssertionInterpretation(self.store);resolution_cache={}
            for row in rows:
                body=interpretation_api._body(scope_id,row['assertion_id'],row['revision'])
                meaning=interpretation_api._interpret_in_snapshot(scope_id,row['assertion_id'],row['revision'],resolution_cache=resolution_cache)
                pinned={field:endpoint for field,endpoint in meaning['endpoints'].items() if endpoint['pinned']}
                effective=dict(body)
                for field,endpoint in pinned.items():effective[field]=endpoint['interpreted_entity_id']
                if any(field in body and not isinstance(body[field],str) for field in ('subject_id','object_entity_id')):fail('MAPPING_INTEGRITY','Assertion endpoint inventory is invalid.')
                roles={entity:[field for field in ('subject_id','object_entity_id') if body.get(field)==entity] for entity in (source,target)}
                component_roles={side:[field for field in ('subject_id','object_entity_id') if effective.get(field) in values] for side,values in (('source',source_members),('target',target_members))}
                projection_roles=[field for field in ('subject_id','object_entity_id') if field not in pinned and body.get(field) in members and body.get(field)!=destination]
                if row['assertion_id'] in retained_identity_ids:projection_roles=[]
                current=row['revision']==row['current_revision'];accepted=row['revision']==row['accepted_revision'] and row['acceptance_status']=='accepted'
                impacts.append({'assertion_id':row['assertion_id'],'revision':row['revision'],'current':current,'accepted':accepted,
                                'acceptance_revision':row['acceptance_revision'],'source_roles':roles[source],'target_roles':roles[target],
                                'component_source_roles':component_roles['source'],'component_target_roles':component_roles['target'],
                                'projection_roles':projection_roles,'retained_endpoints':pinned,
                                'fixed_counterpart_copy_ready':current and bool(pinned) and all(endpoint['interpreted_entity_id'] not in members for endpoint in pinned.values()),
                                'retained_endpoints_implicitly_projected':False})
                if current and any(endpoint['interpreted_entity_id'] in members for endpoint in pinned.values()):
                    blockers.add('CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED')
                if accepted and projection_roles:blockers.add('ACCEPTED_KNOWLEDGE_REVIEW_REQUIRED')
                if current and projection_roles:
                    replacement=dict(effective)
                    for field in ('subject_id','object_entity_id'):
                        if field not in pinned and replacement.get(field) in members:replacement[field]=destination
                    if replacement.get('subject_id')==replacement.get('object_entity_id') and body.get('subject_id')!=body.get('object_entity_id'):
                        blockers.add('SELF_RELATION_REVIEW_REQUIRED')
                    try:_,key=self.store._body(scope_id,replacement)
                    except PlatformError:
                        blockers.add('ASSERTION_BODY_REVIEW_REQUIRED');continue
                    reserved=self.store.db.execute('SELECT assertion_id FROM assertion_keys WHERE scope_id=? AND identity_key=?',(scope_id,key)).fetchone()
                    others=set(key_owners.get(key,set()))
                    if reserved:others.add(reserved[0])
                    if key in proposed:others.add(proposed[key])
                    for other in sorted(others-{row['assertion_id']}):
                        collision(row['assertion_id'],other)
                    proposed[key]=row['assertion_id']
            for owners in key_owners.values():
                ordered=sorted(owners)
                for i,left_owner in enumerate(ordered):
                    for right_owner in ordered[i+1:]:
                        collision(left_owner,right_owner)
            unique_collisions={}
            for collision in collisions:
                key=tuple(sorted((collision['assertion_id'],collision['other_assertion_id'])))
                unique_collisions.setdefault(key,collision)
            collisions=list(unique_collisions.values())
            retained_keys=any(endpoint['interpreted_entity_id'] in members for impact in impacts for endpoint in impact['retained_endpoints'].values())
            if retained_keys:blockers.add('RETAINED_KEY_OWNERSHIP_REVIEW_REQUIRED')
            mappings=self.store.db.execute('SELECT id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY instance_id,entity_id',(scope_id,source_json)).fetchall()
            if len(mappings)>128:fail('MERGE_PREVIEW_LIMIT','Synchronization mapping inventory exceeds the preview budget.')
            instances={}
            for row in mappings:instances.setdefault(row['instance_id'],set()).add(row['entity_id'])
            if any(len(values)>1 for values in instances.values()):blockers.add('TRILIUM_MAPPING_CONFLICT')
            catalogue=EntityReferenceInventory(self.store)
            roots=[('entities',{'id':entity},({'source'} if entity in source_members else set())|({'target'} if entity in target_members else set())) for entity in sorted(members)]
            origins={}
            for impact in impacts:
                values=origins.setdefault(impact['assertion_id'],set())
                if impact['component_source_roles']:values.add('source')
                if impact['component_target_roles']:values.add('target')
            roots.extend(('assertions',{'id':key},values) for key,values in sorted(origins.items()))
            dependencies=catalogue.census(scope_id,roots)
            from .sync_identity_interlock import inspect_sync_interlock
            sync_interlock=inspect_sync_interlock(self.store,scope_id,[source,target])
            if sync_interlock['blocked']:blockers.add('SYNCHRONIZATION_IN_FLIGHT')
            handling=merge_handling(dependencies)
            if handling['unclassified_tables']:blockers.add('UNCLASSIFIED_REFERENCE_REVIEW_REQUIRED')
            if any(row['table'] in ('trilium_write_intents','trilium_push_attempts','trilium_adoptions','trilium_adoption_attempts') and row['rows'] for row in dependencies['tables']):
                blockers.add('TRILIUM_WRITE_HISTORY_REVIEW_REQUIRED')
            from .entity_merge_imports import import_reference_guard
            import_guard=import_reference_guard(self.store,scope_id)
            if not import_guard['plugin_reference_contract']['supported']:blockers.add('PLUGIN_REFERENCE_REVIEW_REQUIRED')
            if not import_guard['review_reference_contract']['supported']:blockers.add('IDENTITY_REVIEW_RETENTION_REQUIRED')
            if not import_guard['extraction_reference_contract']['supported']:blockers.add('EXTRACTION_HISTORY_RETENTION_REQUIRED')
            if not import_guard['note_selection_contract']['supported']:blockers.add('NOTE_SELECTION_RETENTION_REQUIRED')
            from .entity_merge_scope import scope_reference_contract
            scope_contract=scope_reference_contract(self.store,scope_id,plugin=import_guard['plugin_reference_contract'],reviews=import_guard['review_reference_contract'],extraction=import_guard['extraction_reference_contract'],choices=import_guard['note_selection_contract'])
            interpretation_audit=scope_contract['interpretation_reference_contract']
            if not scope_contract['supported']:blockers.add('SCOPE_REFERENCE_REVIEW_REQUIRED')
            result={'schema':'seraph.entity-merge-preview/1' ,'scope_id':scope_id,
                'source':{'entity_id':source,'revision':left_revision,'type_key':'[redacted]' if credential_like(left['type_key']) else left['type_key'],'keys':keys_left,'identity':identity_left},
                'target':{'entity_id':target,'revision':right_revision,'type_key':'[redacted]' if credential_like(right['type_key']) else right['type_key'],'keys':keys_right,'identity':identity_right},
                'typed_references':self._typed_references(scope_id,source_members,target_members,catalogue),'assertion_revisions':impacts,'identity_collisions':collisions,
                'sync_mapping_counts':{'source':sum(r['entity_id'] in source_members for r in mappings),'target':sum(r['entity_id'] in target_members for r in mappings)},
                'dependent_references':dependencies,'reference_handling':handling,'sync_interlock':sync_interlock,
                'scope_reference_contract':scope_contract,'import_reference_guard':import_guard,'identity_components':components,'projected_reserved_keys':key_inventory,'typed_reference_scope':'identity_components',
                'coverage':{'declared_fk_descendants':True,'typed_entity_columns':True,'assertion_revision_endpoints':True,
                    'retained_interpretation_endpoints':interpretation_audit['records_intact'],
                    'reserved_key_interpretation_projection':key_inventory['retained_projection']['complete'] and interpretation_audit['schema_supported'] and interpretation_audit['records_intact'],
                    'indirect_mapping_children':True,'untyped_payloads':False,'external_plugins':False,'audited_builtin_plugin_graph_state':import_guard['plugin_reference_contract']['supported'] and import_guard['plugin_reference_contract']['configured_plugins']>0},
                'blockers':sorted(blockers),'execution_available':False,'fresh_revalidation_required':True}
            if identity_retention is not None:result['identity_fact_retention']=identity_retention
            from .entity_merge_reviewed_plan import prepare as prepare_reviewed_plan
            prepare_reviewed_plan(self.store,session,scope_id,result,endpoint_reviews,max_revisions)
            try:result['plan_digest']=digest(result)
            except PlatformError as error:
                if error.code!='INPUT_TOO_LARGE':raise
                fail('MERGE_PREVIEW_LIMIT','Preview exceeds the bounded response size; no partial plan is returned.')
            return result
