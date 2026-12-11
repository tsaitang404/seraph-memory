"""Deferred review is a persistent hold, never identity approval or deletion."""
import json
from .core import fail,text,encode,revision,digest
from .decision_executor import DecisionExecutor
from .migration_decisions import entries,fingerprint
from .privacy import credential_like


def source_held(store,scope,source_id):
    if store.db.execute("""SELECT 1 FROM migration_review_holds h
        LEFT JOIN migration_review_resolutions r ON r.batch_id=h.batch_id AND r.review_id=h.review_id
        JOIN sources s ON s.id=h.source_id AND s.scope_id=h.scope_id
        WHERE h.scope_id=? AND h.source_id=? AND
        (r.review_id IS NULL OR r.disposition IN ('historical','retract') OR r.source_revision!=s.current_revision) LIMIT 1""",
            (scope,source_id)).fetchone():return True
    return bool(store.db.execute("""SELECT 1 FROM trilium_sync_sources p
        JOIN trilium_sync_maps m ON m.id=p.mapping_id AND m.scope_id=p.scope_id
        JOIN migration_review_holds h ON h.batch_id=m.batch_id AND h.scope_id=m.scope_id
            AND h.ledger_kind='note' AND h.legacy_id=m.note_id
        LEFT JOIN migration_review_resolutions r ON r.batch_id=h.batch_id AND r.review_id=h.review_id
        LEFT JOIN sources s ON s.id=h.source_id AND s.scope_id=h.scope_id
        WHERE p.scope_id=? AND p.source_id=? AND
        (r.review_id IS NULL OR r.disposition IN ('historical','retract') OR r.source_revision!=s.current_revision) LIMIT 1""",(scope,source_id)).fetchone())


def note_held(store,batch_id,note_id):
    return bool(store.db.execute("""SELECT 1 FROM migration_review_holds h
        LEFT JOIN migration_review_resolutions r ON r.batch_id=h.batch_id AND r.review_id=h.review_id
        LEFT JOIN sources s ON s.id=h.source_id AND s.scope_id=h.scope_id
        WHERE h.batch_id=? AND h.ledger_kind='note' AND h.legacy_id=? AND
        (r.review_id IS NULL OR r.source_revision!=s.current_revision) LIMIT 1""",
        (batch_id,note_id)).fetchone())


class MigrationQuarantine:
    def __init__(self,store):self.store=store

    def get(self,session,scope_id,*,instance_id,review_id,include_record=False):
        from .legacy_access import LegacyAccess
        from .migration_decisions import template
        instance_id=text(instance_id,'instance_id');review_id=text(review_id,'review_id',500)
        if type(include_record) is not bool:fail('INPUT_INVALID','Use an explicit evidence inclusion flag.')
        with self.store.transaction(read_only=True):
            batch=LegacyAccess(self.store)._batch(session,scope_id,instance_id)
            hold=self.store.db.execute('SELECT * FROM migration_review_holds WHERE batch_id=? AND review_id=?',(batch['id'],review_id)).fetchone()
            if not hold:fail('NOT_FOUND','Migration review hold is unavailable.')
            size=self.store.db.execute('SELECT length(CAST(record_json AS BLOB)) FROM import_items WHERE batch_id=? AND ordinal=?',
                (batch['id'],hold['ledger_ordinal'])).fetchone()
            if size and size[0]>900000:fail('QUARANTINE_VIEW_LIMIT','The complete archived review record exceeds its response budget.')
            ledger=self.store.db.execute('SELECT * FROM import_items WHERE batch_id=? AND ordinal=?',
                (batch['id'],hold['ledger_ordinal'])).fetchone()
            try:record=json.loads(ledger['record_json']) if ledger else None;record_digest=fingerprint(record)
            except (ValueError,TypeError,RecursionError):fail('DECISION_EVIDENCE','Retained review evidence is invalid.')
            if (not ledger or ledger['record_digest']!=hold['record_digest']
                    or record_digest!=hold['record_digest']):
                fail('DECISION_EVIDENCE','Retained review evidence differs from its ledger.')
            report={'audit':{'instance':instance_id},'identity_candidates':[],'invalid_references':[]}
            if review_id.startswith('note:'):
                report['identity_candidates']=[{'review_id':review_id,'note_id':hold['legacy_id'],
                    'source':{'ledger_ordinal':hold['ledger_ordinal'],'note_record_sha256':hold['record_digest']}}]
            else:
                report['invalid_references']=[{'review_id':review_id,'kind':hold['ledger_kind'],'legacy_id':hold['legacy_id'],
                    'ledger_ordinal':hold['ledger_ordinal'],'record_sha256':hold['record_digest'],'reason':ledger['reason_code']}]
            source=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',
                (hold['source_id'],scope_id)).fetchone() if hold['source_id'] else None
            head=DecisionExecutor(self.store)._head(batch['id'],review_id)
            resolved=self.store.db.execute('SELECT disposition FROM migration_review_resolutions WHERE batch_id=? AND review_id=?',
                (batch['id'],review_id)).fetchone()
            from .quarantine_views import resolution_status
            status=resolution_status(self.store,batch,hold,source,head)
            result=dict(review_id=review_id,source_id=hold['source_id'],expected_record_digest=hold['record_digest'],
                expected_hold_operation_id=hold['operation_id'],reviewed_source_revision=source[0] if source else None,
                expected_head=head['id'] if head else None,report=report,document=template(report),
                resolution=resolved['disposition'] if resolved else None,template_approved=False,source_inspection_required=True,
                instance_id=instance_id,scope_id=scope_id,resolution_status=status,ledger_kind=hold['ledger_kind'],legacy_id=hold['legacy_id'])
            if include_record:result['ledger_record']=record
            return result

    def _pause_claims(self,session,scope,origins,operation):
        from .trust import EvidenceTrust
        from .retrieval import Retrieval
        from .review import KnowledgeReview
        if not origins:return 0
        trust=EvidenceTrust(self.store);groups={}
        for evidence in self.store.db.execute('''SELECT e.*,s.current_revision FROM active_assertion_evidence e
            JOIN sources s ON s.id=e.source_id AND s.scope_id=e.scope_id WHERE e.scope_id=?''',(scope,)).fetchall():
            lineage=trust.lineage(scope,evidence['source_id'],evidence['source_revision'])
            state=groups.setdefault((evidence['assertion_id'],evidence['assertion_revision']),[False,False])
            state[0]=state[0] or bool(origins & lineage['visited'])
            state[1]=state[1] or Retrieval(self.store)._source_eligible(scope,evidence['source_id'],evidence['source_revision'],evidence['current_revision'],trust)
        held=0
        for (assertion,version),(affected,valid) in sorted(groups.items()):
            if not affected or valid:continue
            prior=self.store.db.execute('SELECT status FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',
                (scope,assertion,version)).fetchone()
            if prior and prior[0] in ('needs_review','rejected'):continue
            from .endpoint_review_lifecycle import pause_for_quarantine
            if pause_for_quarantine(self.store,session,scope,assertion,version,operation_id=operation) is not None:
                held+=1;continue
            KnowledgeReview(self.store)._write(session,scope,assertion,version,'needs_review',None,
                'Migration quarantine resolution requires separate knowledge verification.',[],operation)
            held+=1
        return held

    def resolve(self,session,scope_id,*,instance_id,review_id,report,document,expected_record_digest,
                expected_hold_operation_id,operation_id,reviewed_source_revision=None,expected_head=None,allow_create=False):
        from .legacy_access import LegacyAccess
        from .migration_decisions import validate
        report,document=json.loads(encode([report,document]))
        review_id=text(review_id,'review_id',500);instance_id=text(instance_id,'instance_id')
        expected_record_digest=text(expected_record_digest,'expected_record_digest',100)
        expected_hold_operation_id=text(expected_hold_operation_id,'expected_hold_operation_id',200)
        if reviewed_source_revision is not None:revision(reviewed_source_revision)
        if type(allow_create) is not bool:fail('INPUT_INVALID','Explicit boolean creation mode is required.')
        with self.store.transaction():
            self.store._admin(session)
            batch=LegacyAccess(self.store)._batch(session,scope_id,instance_id)
            payload=dict(instance_id=instance_id,review_id=review_id,report=report,document=document,
                expected_record_digest=expected_record_digest,expected_hold_operation_id=expected_hold_operation_id,
                reviewed_source_revision=reviewed_source_revision,expected_head=expected_head,allow_create=allow_create)
            def apply():
                from .maintenance import ScopeMaintenance
                ScopeMaintenance(self.store)._remote_quiet(scope_id)
                hold=self.store.db.execute('SELECT * FROM migration_review_holds WHERE batch_id=? AND review_id=?',(batch['id'],review_id)).fetchone()
                if not hold:fail('NOT_FOUND','Migration review hold is unavailable.')
                if (hold['record_digest'],hold['operation_id'])!=(expected_record_digest,expected_hold_operation_id):
                    fail('REVISION_CONFLICT','The reviewed hold differs from the current record.')
                if self.store.db.execute('SELECT 1 FROM migration_review_resolutions WHERE batch_id=? AND review_id=?',(batch['id'],review_id)).fetchone():
                    fail('REVIEW_ALREADY_RESOLVED','Preserve the existing review resolution and inspect its receipt.')
                if hold['source_id']:
                    current=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(hold['source_id'],scope_id)).fetchone()
                    if not current or current[0]!=reviewed_source_revision:
                        fail('REVISION_CONFLICT','Review the current source revision before resolving quarantine.')
                elif reviewed_source_revision is not None:
                    fail('INPUT_INVALID','A ledger-only record has no source revision.')
                def resolve_entity(instance,key):
                    targets=LegacyAccess(self.store).resolve(session,scope_id,instance_id=instance,kind='entity',legacy_id=key)['targets']
                    if len(targets)!=1 or targets[0]['kind']!='entity':fail('MAPPING_INTEGRITY','Use one exact existing entity mapping.')
                    return targets[0]['id']
                try:plan=validate(report,document,resolve_entity)
                except (KeyError,TypeError,ValueError):fail('DECISION_EVIDENCE','Use an exact evidence-bound decision document.')
                active=[item for item in plan['items'] if item['action']!='pending']
                if len(active)!=1 or active[0]['review_id']!=review_id:
                    fail('REVIEW_RESOLUTION_SCOPE','Resolve exactly one selected hold; all other decisions must remain pending.')
                decision=next(item for item in document['decisions'] if item['review_id']==review_id)
                if credential_like(json.dumps([decision['reviewer'],decision['reason'],decision['evidence_refs']])):
                    fail('CREDENTIAL_CONTENT','Do not put credentials in review evidence.')
                if hold['ledger_kind']=='note' and hold['legacy_id']!=entries(report)[review_id].get('note_id',hold['legacy_id']):
                    fail('DECISION_EVIDENCE','Review identity differs from the held note.')
                if active[0]['action']=='independent_entity' and allow_create is not True:
                    fail('ENTITY_CREATION_CONFIRMATION_REQUIRED','A reviewed proposal still requires explicit creation authorization.')
                origins={hold['source_id']} if hold['source_id'] else set()
                if hold['ledger_kind']=='note':
                    origins.update(row[0] for row in self.store.db.execute('''SELECT p.source_id FROM trilium_sync_sources p
                        JOIN trilium_sync_maps m ON m.id=p.mapping_id AND m.scope_id=p.scope_id
                        WHERE m.batch_id=? AND m.note_id=?''',(batch['id'],hold['legacy_id'])))
                paused=self._pause_claims(session,scope_id,origins,operation_id)
                self.store.db.execute('INSERT INTO migration_review_resolutions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (batch['id'],scope_id,review_id,active[0]['action'],hold['record_digest'],hold['source_id'],
                     reviewed_source_revision,plan['decision_sha256'],decision['reviewer'],decision['reason'],
                     encode(decision['evidence_refs']),operation_id,session.principal_id,self.store.clock()))
                if active[0]['action']=='independent_entity':
                    from .note_registration import NoteIdentityRegistration
                    decided=NoteIdentityRegistration(self.store).register(session,batch['id'],report,document,
                        review_id=review_id,expected_head=expected_head,allow_create=True,
                        operation_id='quarantine-register:'+digest(operation_id))
                else:
                    decided=DecisionExecutor(self.store).apply(session,batch['id'],report,document,
                        expected_heads={review_id:expected_head},operation_id='quarantine-decision:'+digest(operation_id))
                self.store._event(scope_id,'migration_quarantine',batch['id'],1,'migration.review_resolved',operation_id)
                return dict(review_id=review_id,disposition=active[0]['action'],decision=decided,
                    paused_claim_revisions=paused,knowledge_accepted=False,automatic_processing_started=False,
                    old_sync_intents_reusable=False,fresh_read_required=True)
            return self.store._command(session,scope_id,'write',operation_id,'migration.quarantine.resolve',payload,apply)

    def apply(self,session,batch_id,report,*,reviewer,reason,evidence_ref,operation_id):
        report=json.loads(encode(report))
        reviewer=text(reviewer,'reviewer',200);reason=text(reason,'reason',2000)
        evidence_ref=text(evidence_ref,'evidence_ref',1000)
        if credential_like(json.dumps([reviewer,reason,evidence_ref])):
            fail('CREDENTIAL_CONTENT','Do not put credentials in review metadata.')
        with self.store.transaction():
            batch=DecisionExecutor(self.store)._batch(session,batch_id)
            payload=dict(batch_id=batch_id,report=report,reviewer=reviewer,reason=reason,evidence_ref=evidence_ref)
            def apply():
                from .maintenance import ScopeMaintenance
                ScopeMaintenance(self.store)._remote_quiet(batch['scope_id'])
                if report.get('audit',{}).get('instance')!=batch['instance_id']:
                    fail('DECISION_SOURCE','Review report belongs to another source instance.')
                try:rows=entries(report)
                except (KeyError,TypeError,ValueError):fail('DECISION_EVIDENCE','Use a complete valid review report.')
                added=existing=0;report_digest=fingerprint(report)
                for key,row in sorted(rows.items()):
                    kind=row.get('kind','note');legacy=str(row.get('legacy_id',row.get('note_id')))
                    ordinal=row.get('ledger_ordinal',row.get('source',{}).get('ledger_ordinal'))
                    expected=row.get('record_sha256',row.get('source',{}).get('note_record_sha256'))
                    correct=('note:'+legacy) if key.startswith('note:') else ('invalid:'+kind+':'+legacy)
                    ledger=self.store.db.execute('SELECT * FROM import_items WHERE batch_id=? AND kind=? AND legacy_id=? AND ordinal=?',
                        (batch_id,kind,legacy,ordinal)).fetchone()
                    if (key!=correct or not ledger or ledger['record_digest']!=expected
                            or fingerprint(json.loads(ledger['record_json']))!=expected):
                        fail('DECISION_EVIDENCE','Hold does not match the exact imported record.')
                    if key.startswith('note:') and ledger['status']!='imported':
                        fail('DECISION_EVIDENCE','Use the invalid-reference review identity for an unresolved record.')
                    if key.startswith('invalid:') and (ledger['status']!='review' or ledger['reason_code']!=row.get('reason')):
                        fail('DECISION_EVIDENCE','Invalid reference differs from its retained evidence.')
                    source=self.store.db.execute('SELECT source_id FROM trilium_notes WHERE batch_id=? AND note_id=?',
                        (batch_id,legacy)).fetchone() if kind=='note' else None
                    sid=source[0] if source else None
                    if sid and self.store.db.execute('SELECT current_revision FROM sources WHERE id=?',(sid,)).fetchone()[0]!=1:
                        fail('DECISION_SOURCE_CHANGED','Review the changed note before applying a snapshot hold.')
                    old=self.store.db.execute('SELECT * FROM migration_review_holds WHERE batch_id=? AND review_id=?',(batch_id,key)).fetchone()
                    if old:
                        if (old['record_digest'],old['source_id'])!=(expected,sid):
                            fail('DECISION_EVIDENCE','Existing hold has different source evidence.')
                        existing+=1;continue
                    self.store.db.execute('INSERT INTO migration_review_holds VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (batch_id,batch['scope_id'],key,kind,legacy,ordinal,expected,sid,report_digest,
                         reviewer,reason,evidence_ref,operation_id,session.principal_id,self.store.clock()))
                    added+=1
                self.store._event(batch['scope_id'],'migration_quarantine',batch_id,1,'migration.review_held',operation_id)
                return dict(held=len(rows),added=added,existing=existing,report_digest=report_digest,
                    identity_approved=False,entities_created=0,automatic_promotion=False,writeback_allowed=False)
            return self.store._command(session,batch['scope_id'],'write',operation_id,'migration.quarantine',payload,apply)

    def list(self,session,scope_id,*,instance_id,limit=20,after=None):
        from .legacy_access import LegacyAccess
        instance_id=text(instance_id,'instance_id')
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Limit must be 1–100.')
        if after is not None:after=text(after,'after',500)
        with self.store.transaction():
            batch=LegacyAccess(self.store)._batch(session,scope_id,instance_id)
            rows=self.store.db.execute('''SELECT h.review_id,h.ledger_kind,h.legacy_id,h.source_id,h.record_digest,
                h.reviewer,h.reason,h.evidence_ref,h.operation_id AS hold_operation_id,r.disposition AS resolution,
                r.source_revision AS reviewed_source_revision,s.current_revision AS current_source_revision
                FROM migration_review_holds h LEFT JOIN migration_review_resolutions r
                ON r.batch_id=h.batch_id AND r.review_id=h.review_id
                LEFT JOIN sources s ON s.id=h.source_id AND s.scope_id=h.scope_id
                WHERE h.batch_id=? AND h.review_id>? ORDER BY h.review_id LIMIT ?''',
                (batch['id'],after or '',limit+1)).fetchall()
            items=[dict(row) for row in rows[:limit]]
            total=self.store.db.execute('SELECT COUNT(*) FROM migration_review_holds WHERE batch_id=?',(batch['id'],)).fetchone()[0]
            resolved=self.store.db.execute('''SELECT COUNT(*) FROM migration_review_resolutions r
                LEFT JOIN sources s ON s.id=r.source_id AND s.scope_id=r.scope_id
                WHERE r.batch_id=? AND (r.source_id IS NULL OR r.source_revision=s.current_revision)''',(batch['id'],)).fetchone()[0]
            return dict(items=items,next_after=items[-1]['review_id'] if len(rows)>limit else None,
                total=total,unresolved_total=total-resolved,resolved_total=resolved,
                status='held_for_review' if total>resolved else 'reviewed',automatic_release=False)
