"""Trusted plugin-side imported note mappings, immutable baselines and plans.

 No network or note creation lives here. L3 edits require explicit privileged apply.
"""
import hashlib
import json
from .core import fail, identifier, text, revision, digest, encode, PlatformError
from .legacy_access import LegacyAccess
from .retrieval import Retrieval
from .trilium_merge import plan
from .client import ClientError


class TriliumMapping:
    def __init__(self, store):
        self.store = store
        self.legacy = LegacyAccess(store)

    def snapshot(self, session, scope_id, entity_id):
        with self.store.transaction(read_only=True):
            entity = self.store.get_entity(session,scope_id,entity_id)
            eligible = {x['assertion_id'] for x in Retrieval(self.store)._eligible(session,scope_id,'L3',None)}
            assertions = {}
            for row in self.store.db.execute('''SELECT a.id,c.status,r.body_json FROM assertions a
                JOIN acceptances c ON c.assertion_id=a.id AND c.scope_id=a.scope_id
                JOIN assertion_revisions r ON r.assertion_id=a.id AND r.revision=c.accepted_revision
                WHERE a.scope_id=?''',(scope_id,)):
                body = json.loads(row['body_json'])
                if entity_id not in (body.get('subject_id'),body.get('object_entity_id')):
                    continue
                from .source_blocks import assertion_blocked
                if assertion_blocked(self.store,scope_id,row['id'],self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,row['id'])).fetchone()[0]):fail('FORGETTING_SYNC_BLOCKED','Managed content needs explicit forgetting reconciliation; do not send retained content')
                status = 'disputed' if row['status']=='accepted' and row['id'] not in eligible else row['status']
                assertions[row['id']] = {'body':body,'status':status}
            document = {'schema':'seraph.trilium/1','entity_id':entity_id,
                'entity':{'name':entity['name'],'description':entity['description'],'type_key':entity['type_key']},
                'assertions':assertions}
            # Same bounded wire contract as the planner; never silently paginate or truncate.
            self._plan(document,document,document,'')
            # Transport echoes must not invalidate their own CAS confirmation.
            watermark = self.store.db.execute("""SELECT COALESCE(MAX(o.sequence),0) FROM outbox o WHERE o.scope_id=?
                AND o.aggregate_type NOT IN ('profile_preset','profile_file','profile_selection','profile_delivery','skill_git','forgetting_request','context_pins','resident_summary','resident_policy') AND o.event_type NOT IN ('legacy.http_received','vector.indexed','knowledge.adjustment_planned','knowledge.adjustment_assessed') AND NOT(o.event_type='source.recorded' AND EXISTS
                (SELECT 1 FROM sources s WHERE s.id=o.aggregate_id AND s.scope_id=o.scope_id AND s.system IN ('trilium.notification/1','platform.entity-tags/1','platform.entity-aliases/1','platform.graph-view/1','platform.cache-processing/1','platform.cache-lineage/1','platform.cache-compression-policy/1','platform.adjustment-policy/1','platform.knowledge-lock/1','platform.cache-append-spans/1','platform.reviewed-evidence-spans/1')))""",(scope_id,)).fetchone()[0]
            result={'document':document,'version':{'entity_revision':entity['current_revision'],
                'watermark':watermark,'document_hash':digest(document)}}
            from .trilium_identity import identity_status
            identity=identity_status(self.store,scope_id,entity_id,session=session);resolution=identity['resolution']
            if resolution['path']:
                result['version']['entity_identity_path']=resolution['path']
            if identity['blocked']:result.update(entity_resolution=resolution,requires_identity_review=True,sync_write_blocked=True,identity_component_size=identity['component_size'])
            if 'admission' in identity:result.update(sync_identity_admission=identity['admission'],sync_write_blocked=identity['blocked'])
            if 'sync_suspension' in identity:result['sync_suspension']=identity['sync_suspension']
            return result

    def _plan(self, base, platform, note, manual):
        try:
            return plan(base,platform,note,manual_html=manual)
        except ClientError as exc:
            fail(exc.code,'Invalid Trilium managed document.')

    def _get(self, session, scope, mapping_id):
        self.store._authorize(session,scope,'read')
        row = self.store.db.execute('SELECT * FROM trilium_sync_maps WHERE id=? AND scope_id=?',(mapping_id,scope)).fetchone()
        if row is None:
            fail('NOT_FOUND','Trilium mapping is unavailable.')
        binding = self.legacy.note_targets(session,scope,instance_id=row['instance_id'],note_id=row['note_id'])
        if binding['entity_ids'] != [row['entity_id']]:
            fail('TRILIUM_MAPPING_STALE','Imported identity disposition changed or is ambiguous.')
        return row

    def _writable(self,scope,row,*,session=None,mapping_id=None):
        from .trilium_identity import writable_identity
        return writable_identity(self.store,scope,row['entity_id'],row['instance_id'],session=session,mapping_id=mapping_id)

    def _append(self, session, scope, mapping_id, rev, document, remote, manual, operation):
        self.store.db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',
            (mapping_id,rev,scope,encode(document),remote,hashlib.sha256(manual.encode()).hexdigest(),
             session.principal_id,operation,self.store.clock()))
        self.store.db.execute('UPDATE trilium_sync_maps SET revision=? WHERE id=?',(rev,mapping_id))
        self.store._event(scope,'trilium_mapping',mapping_id,rev,'trilium.baseline.changed',operation)

    def _manual_source(self, session, scope, row, prepared, operation):
        # Only the HTML observation path can assert a parsed manual region. A
        # normalized prototype document alone is not a full rich-text observation.
        observed = self.store.db.execute('SELECT 1 FROM trilium_sync_html_observations WHERE plan_id=? AND scope_id=?',
                                         (prepared['id'],scope)).fetchone()
        if not observed:
            return None
        self.get_html_observation(session,scope,plan_id=prepared['id'])
        previous = self.store.db.execute('SELECT manual_hash FROM trilium_sync_baselines WHERE mapping_id=? AND revision=?',
                                         (row['id'],row['revision'])).fetchone()[0]
        manual = prepared['manual_html']
        if hashlib.sha256(manual.encode()).hexdigest() == previous:
            return None
        if len(manual.encode())>500000:
            fail('TRILIUM_OBSERVATION_TOO_LARGE','Retain the complete manual region without truncation.')
        source = self.store.record_source(session,scope,system='trilium.manual/1',
            external_id=digest([row['instance_id'],row['note_id'],prepared['remote_revision']]),
            external_revision=prepared['remote_revision'],content=manual,
            operation_id='trilium-manual:'+digest(operation))
        self.store.db.execute('INSERT OR IGNORE INTO trilium_sync_sources VALUES (?,?,?,?)',
            (source['source_id'],scope,row['id'],prepared['id']))
        return source['source_id']

    def bind(self, session, scope_id, *, instance_id, entity_id, note_id, note_document,
             manual_html, remote_revision, operation_id):
        instance_id,note_id = text(instance_id,'instance_id'),text(note_id,'note_id')
        remote_revision = text(remote_revision,'remote_revision',200)
        payload = dict(instance_id=instance_id,entity_id=entity_id,note_id=note_id,note_document=note_document,
                       manual_html=manual_html,remote_revision=remote_revision)
        def action():
            self._writable(scope_id,{'entity_id':entity_id,'instance_id':instance_id},session=session)
            binding = self.legacy.note_targets(session,scope_id,instance_id=instance_id,note_id=note_id)
            if binding['entity_ids'] != [entity_id]:
                fail('TRILIUM_MAPPING_UNRESOLVED','Use one existing, unambiguous imported identity.')
            # Profile documents are instance-private and use the same Trilium
            # note namespace. A note already bound to a Hermes profile cannot
            # become a shared knowledge mapping through a second entry point.
            if self.store.db.execute('SELECT 1 FROM plugin_documents WHERE scope_id=? AND note_id=? LIMIT 1',(scope_id,note_id)).fetchone():
                fail('TRILIUM_NOTE_ROLE_CONFLICT','An instance profile note cannot be used as a shared knowledge note.')
            existing = self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND instance_id=? AND (entity_id=? OR note_id=?)',
                                            (scope_id,instance_id,entity_id,note_id)).fetchall()
            if existing:
                fail('TRILIUM_MAPPING_EXISTS','Reuse the existing mapping ID; do not create another mapping.')
            snapshot = self.snapshot(session,scope_id,entity_id)
            comparison = self._plan(snapshot['document'],snapshot['document'],note_document,manual_html)
            if comparison['status'] != 'unchanged':
                fail('TRILIUM_BASELINE_MISMATCH','Initial managed contents must agree before binding.')
            batch = self.legacy._batch(session,scope_id,instance_id)
            key = identifier()
            self.store.db.execute('INSERT INTO trilium_sync_maps VALUES (?,?,?,?,?,?,1)',
                (key,scope_id,batch['id'],instance_id,entity_id,note_id))
            self._append(session,scope_id,key,1,snapshot['document'],remote_revision,manual_html,operation_id)
            return {'mapping_id':key,'revision':1}
        return self.store._command(session,scope_id,'admin',operation_id,'trilium.bind',payload,action)

    def get(self, session, scope_id, *, mapping_id):
        with self.store.transaction(read_only=True):
            row = self._get(session,scope_id,mapping_id)
            baseline = self.store.db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=? AND revision=?',
                                            (mapping_id,row['revision'])).fetchone()
            result={**dict(row),'baseline':json.loads(baseline['document_json']),
                    'remote_revision':baseline['remote_revision'],'manual_hash':baseline['manual_hash']}
            from .trilium_identity import identity_status
            identity=identity_status(self.store,scope_id,row['entity_id'],session=session,instance=row['instance_id'],mapping_id=mapping_id);resolution=identity['resolution']
            if identity['blocked']:result.update(entity_resolution=resolution,requires_identity_review=True,sync_write_blocked=True,identity_component_size=identity['component_size'])
            if 'admission' in identity:result.update(sync_identity_admission=identity['admission'],sync_write_blocked=identity['blocked'])
            if 'sync_suspension' in identity:result['sync_suspension']=identity['sync_suspension']
            return result

    def prepare(self, session, scope_id, *, mapping_id, expected_revision, note_document,
                manual_html, remote_revision, operation_id):
        revision(expected_revision)
        remote_revision = text(remote_revision,'remote_revision',200)
        payload = dict(mapping_id=mapping_id,expected_revision=expected_revision,note_document=note_document,
                       manual_html=manual_html,remote_revision=remote_revision)
        def action():
            row = self.get(session,scope_id,mapping_id=mapping_id)
            self._writable(scope_id,row,session=session,mapping_id=row['id'])
            if row['revision'] != expected_revision:
                fail('REVISION_CONFLICT','Mapping baseline changed.')
            snapshot = self.snapshot(session,scope_id,row['entity_id'])
            result = self._plan(row['baseline'],snapshot['document'],note_document,manual_html)
            key = identifier()
            self.store.db.execute('INSERT INTO trilium_sync_plans VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (key,mapping_id,expected_revision,scope_id,encode(snapshot['version']),encode(note_document),manual_html,
                 remote_revision,encode(result),session.principal_id,operation_id,self.store.clock()))
            return {'plan_id':key,'mapping_revision':expected_revision,'platform_version':snapshot['version'],'plan':result}
        return self.store._command(session,scope_id,'write',operation_id,'trilium.prepare',payload,action)

    def acknowledge(self, session, scope_id, *, plan_id, expected_revision, operation_id):
        revision(expected_revision)
        def action():
            prepared = self.store.db.execute('SELECT * FROM trilium_sync_plans WHERE id=? AND scope_id=?',(plan_id,scope_id)).fetchone()
            if prepared is None:
                fail('NOT_FOUND','Trilium plan is unavailable.')
            row = self._get(session,scope_id,prepared['mapping_id'])
            self._writable(scope_id,row,session=session,mapping_id=row['id'])
            if row['revision'] != expected_revision or prepared['mapping_revision'] != expected_revision:
                fail('REVISION_CONFLICT','Mapping baseline changed.')
            snapshot = self.snapshot(session,scope_id,row['entity_id'])
            if digest(snapshot['version']) != digest(json.loads(prepared['platform_version_json'])):
                fail('TRILIUM_PLAN_STALE','Platform knowledge changed after observation.')
            result = json.loads(prepared['plan_json'])
            note = json.loads(prepared['note_document_json'])
            if result['status'] != 'unchanged' or digest(note) != digest(snapshot['document']):
                fail('TRILIUM_NOT_CONVERGED','Confirm equal documents; a plan is not a completed synchronization.')
            from .trilium_note_role_steps import begin_step,finish_step
            role_context=begin_step(self.store,session,scope_id,row['id'])
            manual_source = self._manual_source(session,scope_id,row,prepared,operation_id)
            self._append(session,scope_id,row['id'],expected_revision+1,note,
                         prepared['remote_revision'],prepared['manual_html'],operation_id)
            finish_step(self.store,session,scope_id,role_context,kind='trilium.acknowledge',payload={'plan_id':plan_id,'expected_revision':expected_revision},operation_id=operation_id)
            return {'mapping_id':row['id'],'revision':expected_revision+1,'manual_source_id':manual_source}
        return self.store._command(session,scope_id,'admin',operation_id,'trilium.acknowledge',
                                   {'plan_id':plan_id,'expected_revision':expected_revision},action)

    def prepare_html(self, session, scope_id, *, mapping_id, expected_revision,
                     raw_content, remote_revision, operation_id):
        """Parse an exact host-observed HTML body and retain it with its plan."""
        revision(expected_revision)
        remote_revision = text(remote_revision,'remote_revision',200)
        try:
            if not isinstance(raw_content,str) or len(raw_content.encode())>4194304:
                raise ValueError('content')
        except (ValueError,UnicodeError):
            fail('TRILIUM_HTML_INVALID','Supply a bounded complete UTF-8 HTML observation.')
        def action():
            row = self._get(session,scope_id,mapping_id)
            self._writable(scope_id,row,session=session,mapping_id=row['id'])
            if row['revision'] != expected_revision:
                fail('REVISION_CONFLICT','Mapping baseline changed.')
            # Links resolve only through current exact imported note identities in
            # this scope/instance. Never infer an entity from a link caption.
            entities = {}
            others = self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND instance_id=?',
                                           (scope_id,row['instance_id'])).fetchall()
            for other in others:
                try:
                    target = self._get(session,scope_id,other['id'])
                except PlatformError as exc:
                    if exc.code == 'TRILIUM_MAPPING_STALE':
                        continue
                    raise
                entities[target['note_id']] = target['entity_id']
            from .trilium_html import decode
            try:
                decoded = decode(raw_content,note_entities=entities)
            except ClientError as exc:
                fail(exc.code,'Trilium managed HTML needs review.')
            result = self.prepare(session,scope_id,mapping_id=mapping_id,expected_revision=expected_revision,
                note_document=decoded.document,manual_html=decoded.manual_html,remote_revision=remote_revision,
                operation_id='trilium-html-plan:'+digest(operation_id))
            self.store.db.execute('INSERT INTO trilium_sync_html_observations VALUES (?,?,?,?,?)',
                (result['plan_id'],scope_id,raw_content,decoded.content_hash,'seraph.trilium-html/1'))
            return {**result,'observed_content_hash':decoded.content_hash}
        return self.store._command(session,scope_id,'write',operation_id,'trilium.prepare_html',
            dict(mapping_id=mapping_id,expected_revision=expected_revision,raw_content=raw_content,remote_revision=remote_revision),action)

    def get_html_observation(self, session, scope_id, *, plan_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            row = self.store.db.execute('''SELECT o.*,p.mapping_id FROM trilium_sync_html_observations o
                JOIN trilium_sync_plans p ON p.id=o.plan_id AND p.scope_id=o.scope_id
                WHERE o.plan_id=? AND o.scope_id=?''',(plan_id,scope_id)).fetchone()
            if row is None:
                fail('NOT_FOUND','HTML observation is unavailable.')
            self._get(session,scope_id,row['mapping_id'])
            if row['codec_schema'] != 'seraph.trilium-html/1' or hashlib.sha256(row['content'].encode()).hexdigest() != row['content_hash']:
                fail('TRILIUM_OBSERVATION_CORRUPT','Observation integrity check failed.')
            return dict(row)

    def apply_pull(self, session, scope_id, *, plan_id, expected_revision,
                   expected_remote_revision, reason, operation_id):
        """Explicitly apply one conflict-free observed L3 correction atomically.

        Trusted host must verify remote observations; this is not an Agent tool
        that accepts arbitrary alleged Trilium content or raises confidence.
        """
        revision(expected_revision)
        reason = text(reason,'reason',1500)
        expected_remote_revision = text(expected_remote_revision,'expected_remote_revision',200)
        def action():
            self.store._authorize(session,scope_id,'write')
            prepared = self.store.db.execute('SELECT * FROM trilium_sync_plans WHERE id=? AND scope_id=?',(plan_id,scope_id)).fetchone()
            if prepared is None:
                fail('NOT_FOUND','Trilium plan is unavailable.')
            row = self._get(session,scope_id,prepared['mapping_id'])
            self._writable(scope_id,row,session=session,mapping_id=row['id'])
            if row['revision'] != expected_revision or prepared['mapping_revision'] != expected_revision:
                fail('REVISION_CONFLICT','Mapping baseline changed.')
            if prepared['remote_revision'] != expected_remote_revision:
                fail('TRILIUM_REMOTE_STALE','Observed note version changed.')
            snapshot = self.snapshot(session,scope_id,row['entity_id'])
            if digest(snapshot['version']) != digest(json.loads(prepared['platform_version_json'])):
                fail('TRILIUM_PLAN_STALE','Platform knowledge changed after observation.')
            proposal = json.loads(prepared['plan_json'])
            if proposal['status'] != 'proposal' or proposal['direction'] != 'pull' or proposal['push_required']:
                fail('TRILIUM_PULL_REVIEW_REQUIRED','Only conflict-free note-only corrections can apply.')
            from .trilium_note_role_steps import begin_step,finish_step
            role_context=begin_step(self.store,session,scope_id,row['id'])
            target = proposal['merged']
            current = snapshot['document']
            if set(target['assertions']) != set(current['assertions']):
                fail('TRILIUM_PULL_REVIEW_REQUIRED','Assertion membership cannot change implicitly.')
            changes = []
            for key,claim in target['assertions'].items():
                old = current['assertions'][key]
                if claim['status'] != old['status']:
                    fail('TRILIUM_PULL_REVIEW_REQUIRED','Status changes require separate adjudication.')
                if digest(claim['body']) == digest(old['body']):
                    continue
                head = self.store.get_assertion(session,scope_id,key)
                acceptance = self.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=? AND scope_id=?',(key,scope_id)).fetchone()
                if head['current_revision'] != acceptance['accepted_revision']:
                    fail('TRILIUM_PENDING_L2','Resolve the existing L2 candidate before editing its L3 revision.')
                body,_ = self.store._body(scope_id,claim['body'])
                if digest(body) != digest(claim['body']):
                    fail('TRILIUM_NONCANONICAL_BODY','Preserve the complete typed assertion fields.')
                if row['entity_id'] not in (body.get('subject_id'),body.get('object_entity_id')):
                    fail('TRILIUM_RELATION_MOVED','Relationship membership changes need explicit review.')
                changes.append((key,body,head['current_revision'],acceptance['revision'],claim['status']))
            html = self.store.db.execute('SELECT 1 FROM trilium_sync_html_observations WHERE plan_id=? AND scope_id=?',
                                         (plan_id,scope_id)).fetchone()
            observed = (self.get_html_observation(session,scope_id,plan_id=plan_id)['content'] if html else
                encode({'schema':'seraph.trilium-observation/1','instance_id':row['instance_id'],
                    'note_id':row['note_id'],'remote_revision':prepared['remote_revision'],
                    'managed':json.loads(prepared['note_document_json']),'manual_html':prepared['manual_html']}))
            if len(observed.encode())>500000:
                fail('TRILIUM_OBSERVATION_TOO_LARGE','Preserve the complete observation; do not truncate evidence.')
            source = self.store.record_source(session,scope_id,system='trilium.observation/1',
                external_id=digest([row['instance_id'],row['note_id'],prepared['remote_revision']]),
                external_revision=prepared['remote_revision'],content=observed,
                operation_id='trilium-source:'+digest(operation_id))
            self.store.db.execute('INSERT OR IGNORE INTO trilium_sync_sources VALUES (?,?,?,?)',
                (source['source_id'],scope_id,row['id'],plan_id))
            audit_reason = reason+' [Trilium plan '+plan_id+']'
            if target['entity'] != current['entity']:
                self.store.revise_entity(session,scope_id,row['entity_id'],name=target['entity']['name'],
                    description=target['entity']['description'],expected_revision=snapshot['version']['entity_revision'],
                    reason=audit_reason,operation_id='trilium-entity:'+digest(operation_id))
            for key,body,head,accepted,status in changes:
                revised = self.store.revise_assertion(session,scope_id,key,body=body,source_id=source['source_id'],
                    source_revision=source['revision'],expected_revision=head,reason=audit_reason,
                    operation_id='trilium-assertion:'+digest([operation_id,key]))
                self.store.accept(session,scope_id,key,assertion_revision=revised['revision'],
                    expected_assertion_revision=revised['revision'],expected_acceptance_revision=accepted,
                    reason=audit_reason,status=status,operation_id='trilium-accept:'+digest([operation_id,key]))
            after = self.snapshot(session,scope_id,row['entity_id'])
            if digest(after['document']) != digest(target):
                fail('TRILIUM_PULL_NOT_CONVERGED','Core validation changed the proposed document; nothing committed.')
            manual_source = self._manual_source(session,scope_id,row,prepared,operation_id)
            self._append(session,scope_id,row['id'],expected_revision+1,target,prepared['remote_revision'],
                         prepared['manual_html'],operation_id)
            role_outcome=finish_step(self.store,session,scope_id,role_context,kind='trilium.apply_pull',payload=dict(plan_id=plan_id,expected_revision=expected_revision,expected_remote_revision=expected_remote_revision,reason=reason),operation_id=operation_id)
            result={'mapping_id':row['id'],'revision':expected_revision+1,'source_id':source['source_id'],
                    'manual_source_id':manual_source,'assertions_revised':[key for key,*_ in changes],'applied':True}
            if role_outcome is not None:result['note_role_continuation']=role_outcome
            return result
        return self.store._command(session,scope_id,'accept',operation_id,'trilium.apply_pull',
            dict(plan_id=plan_id,expected_revision=expected_revision,expected_remote_revision=expected_remote_revision,reason=reason),action)
