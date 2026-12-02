"""Guarded automatic L3 acceptance from explicit reviewed provenance, never model self-scores."""
import json
import math
from datetime import datetime,timezone
from .core import fail,text,revision,encode,digest,identifier
from .trust import EvidenceTrust
from .queue import JobQueue

DEFAULTS={'enabled':True,'min_confidence':.95,'min_independent_sources':2,'require_structured':True}


class _AssertionReads:
    """Canonical parent rows may be borrowed only in this unchanged transaction.

    Any scoped source-stop marker retains get_assertion's content suppression
    path. The fast path is deliberately conservative, including unrelated stops.
    """
    def __init__(self,store,session,scope):
        store._authorize(session,scope,'read')
        self.store=store;self.session=session;self.scope=scope
        self.token=store._transaction_token;self.changes=store.db.total_changes
        self.unblocked=not store.db.execute('SELECT 1 FROM forgetting_source_blocks WHERE scope_id=? LIMIT 1',(scope,)).fetchone()

    def valid(self):
        return (self.unblocked and self.token is not None and self.store.db.in_transaction
            and self.store._transaction_token is self.token and self.store.db.total_changes==self.changes)

    def capture(self,row,body,edges):
        if not self.valid():return None
        refs=sorted({(edge['source_id'],edge['source_revision']) for edge in edges})
        review_loaded='review_evidence_json' in row.keys()
        review=({'revision':row['review_revision'],'status':row['review_status'],
                 'confidence':row['confidence'],'evidence_json':row['review_evidence_json']}
                if review_loaded and row['review_revision'] is not None else None)
        return _AssertionRead(self,{'assertion_id':row['id'],'revision':row['revision'],
            'current_revision':row['current_revision'],'body':body,
            'evidence':[{'source_id':source,'source_revision':version} for source,version in refs]},review=review,review_loaded=review_loaded)


class _AssertionRead:
    """Private promotion input, not a public assertion-detail response."""
    def __init__(self,context,record,*,review=None,review_loaded=False):
        self.context=context;self.record=record;self.review=review;self.review_loaded=review_loaded

    def resolve(self,store,session,scope,assertion,revision):
        owner=self.context
        if (owner.store is store and owner.session is session and owner.scope==scope and owner.valid()
            and type(revision) is int and revision==self.record['revision'] and assertion==self.record['assertion_id']):
            return self.record
        return None


class Promotion:
    def __init__(self,store):self.store=store;self.trust=EvidenceTrust(store);self.queue=JobQueue(store)

    def _policy(self,scope):
        row=self.store.db.execute('SELECT p.* FROM promotion_policy_heads h JOIN promotion_policy_revisions p ON p.scope_id=h.scope_id AND p.revision=h.revision WHERE h.scope_id=?',(scope,)).fetchone()
        return {'revision':row['revision'],'values':json.loads(row['policy_json'])} if row else {'revision':0,'values':dict(DEFAULTS)}

    def policy_get(self,session,scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');return self._policy(scope_id)

    def policy_configure(self,session,scope_id,*,values,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',2000)
        if not isinstance(values,dict) or set(values)!=set(DEFAULTS):fail('INPUT_INVALID','Supply the complete promotion policy.')
        if (type(values['enabled']) is not bool or type(values['require_structured']) is not bool
            or type(values['min_confidence']) not in (float,int) or not math.isfinite(values['min_confidence']) or not 0<=values['min_confidence']<=1
            or type(values['min_independent_sources']) is not int or not 1<=values['min_independent_sources']<=10):fail('INPUT_INVALID','Invalid promotion thresholds.')
        values=json.loads(encode(values));payload=dict(values=values,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                old=self._policy(scope_id)
                if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Promotion policy changed.')
                rev=expected_revision+1
                self.store.db.execute('INSERT INTO promotion_policy_revisions VALUES (?,?,?,?,?,?,?)',(scope_id,rev,encode(values),session.principal_id,operation_id,reason,self.store.clock()))
                self.store.db.execute('INSERT INTO promotion_policy_heads VALUES (?,?) ON CONFLICT(scope_id) DO UPDATE SET revision=excluded.revision',(scope_id,rev))
                self.store._event(scope_id,'promotion_policy',scope_id,rev,'promotion.policy_changed',operation_id)
                self.queue._enqueue(scope_id,kind='promotion.scope',dedupe_key=f'promotion-policy:{rev}',payload={'after':''},input_versions=[{'type':'promotion_policy','id':scope_id,'revision':rev}])
                return self._policy(scope_id)
            return self.store._command(session,scope_id,'write',operation_id,'promotion.configure',payload,action)

    def _source_candidate(self,scope_id,sid,ver):
        """Source-only facts; review membership and all claim gates stay per record.

        The caller may memoize this result only inside its current read snapshot.
        It contains no time-dependent or principal-dependent acceptance decision.
        """
        current=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(sid,scope_id)).fetchone()
        att=self.trust._head('source',scope_id,sid)
        if not current or current[0]!=ver:return 'STALE_SOURCE',None
        if not att or att['source_revision']!=ver or att['status']!='verified':return 'SOURCE_UNVERIFIED',None
        if self.store.db.execute("""SELECT 1 FROM trilium_notes n JOIN migration_decision_heads h ON h.batch_id=n.batch_id AND (h.review_id='note:'||n.note_id OR h.review_id='invalid:note:'||n.note_id) JOIN migration_decision_events e ON e.id=h.event_id WHERE n.scope_id=? AND n.source_id=? AND e.action IN ('historical','retract') LIMIT 1""",(scope_id,sid)).fetchone():return 'MIGRATION_SOURCE_WITHDRAWN',None
        lineage=self.trust.lineage(scope_id,sid,ver)
        if lineage['derived']:return 'MODEL_DERIVED_SOURCE',None
        if lineage['invalid_ancestor']:return 'INVALID_SOURCE_ANCESTRY',None
        source=self.store._source(scope_id,sid,ver)
        return None,{'source_id':sid,'source_revision':ver,'attestation_revision':att['revision'],
            'family':att['origin_family'],'origin_ref':att['origin_ref'],'content_hash':source['content_hash'],
            'roots':sorted(lineage['roots']),'ancestor_families':sorted(lineage['families'])}

    def check(self,session,scope_id,assertion_id,*,assertion_revision=None,_source_checks=None,_source_provenance=None,_policy_snapshot=None,_structural_rows=None,_read_record=None):
        with self.store.transaction():
            record=(_read_record.resolve(self.store,session,scope_id,assertion_id,assertion_revision)
                    if isinstance(_read_record,_AssertionRead) else None)
            review_loaded=record is not None and _read_record.review_loaded
            if record is None:record=self.store.get_assertion(session,scope_id,assertion_id,assertion_revision)
            else:self.store._authorize(session,scope_id,'read')
            target=record['revision'];key=('promotion',scope_id)
            if _policy_snapshot is not None and key in _policy_snapshot:policy=_policy_snapshot[key]
            else:
                policy=self._policy(scope_id)
                if _policy_snapshot is not None:_policy_snapshot[key]=policy
            rules=policy['values'];reasons=[]
            review=_read_record.review if review_loaded else self.store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',(scope_id,assertion_id,target)).fetchone()
            from .automation import AutomationPolicy
            key=('automation',scope_id)
            if _policy_snapshot is not None and key in _policy_snapshot:verification_policy=_policy_snapshot[key]
            else:
                verification_policy=AutomationPolicy(self.store)._read(scope_id)
                if _policy_snapshot is not None:_policy_snapshot[key]=verification_policy
            verify=verification_policy['values']
            threshold=max(rules['min_confidence'],verify['verify_below'] if verify['auto_verify'] else 0)
            if not review or review['status']!='verified':reasons.append('REVIEW_REQUIRED')
            if not review or review['confidence'] is None or review['confidence']<threshold:reasons.append('CONFIDENCE_BELOW_THRESHOLD')
            body=record['body'];now=datetime.fromtimestamp(self.store.clock(),timezone.utc)
            if body.get('valid_from') and datetime.fromisoformat(body['valid_from'].replace('Z','+00:00'))>now:reasons.append('NOT_YET_VALID')
            if body.get('valid_until') and datetime.fromisoformat(body['valid_until'].replace('Z','+00:00'))<=now:reasons.append('EXPIRED')
            if rules['require_structured'] and not body.get('subject_id'):reasons.append('STRUCTURE_REQUIRED')
            identities=[]
            for key in sorted({body[k] for k in ('subject_id','object_entity_id') if k in body}):
                identity=self.trust._identity_state(session,scope_id,key)
                if identity['status']!='verified':reasons.append('ENTITY_IDENTITY_UNVERIFIED')
                identities.append({'entity_id':key,'attestation_revision':identity['attestation_revision'],'status':identity['status']})
            reviewed=set() if not review else {(r['source_id'],r['source_revision']) for r in json.loads(review['evidence_json'])}
            eligible=[];excluded=[]
            for ref in record['evidence']:
                sid,ver=ref['source_id'],ref['source_revision']
                if (sid,ver) not in reviewed:
                    excluded.append({'source_id':sid,'reason':'NOT_REVIEWED_EVIDENCE'});continue
                key=(scope_id,sid,ver)
                if _source_provenance is not None and key in _source_provenance:
                    reason,candidate=_source_provenance[key]
                else:
                    reason,candidate=self._source_candidate(scope_id,sid,ver)
                    # Bound both entry count and ancestry retained in memory.
                    # Large/distinct provenance simply uses canonical reads.
                    if (_source_provenance is not None and len(_source_provenance)<256
                        and (candidate is None or len(candidate['roots'])+len(candidate['ancestor_families'])<=64)):
                        _source_provenance[key]=(reason,candidate)
                if reason:
                    excluded.append({'source_id':sid,'reason':reason});continue
                eligible.append(candidate)
            # Connected components coalesce copies, same-family claims and canonical ancestors.
            groups=[]
            for candidate in eligible:
                tokens={('family',candidate['family']),('hash',candidate['content_hash'])}|{('family',family) for family in candidate['ancestor_families']}|{('root',root) for root in candidate['roots']}
                merged={candidate['source_id']};remaining=[]
                for members,keys in groups:
                    if keys&tokens:merged|=members;tokens|=keys
                    else:remaining.append((members,keys))
                # A new bridge may join groups inspected before its tokens expanded.
                changed=True
                while changed:
                    changed=False;next_groups=[]
                    for members,keys in remaining:
                        if keys&tokens:merged|=members;tokens|=keys;changed=True
                        else:next_groups.append((members,keys))
                    remaining=next_groups
                groups=remaining+[(merged,tokens)]
            if len(groups)<rules['min_independent_sources']:reasons.append('INDEPENDENT_EVIDENCE_REQUIRED')
            from .promotion_conflicts import PromotionConflicts,REASON
            structural=PromotionConflicts(self.store).check(session,scope_id,record,_source_checks=_source_checks,_policy_snapshot=_policy_snapshot,_structural_rows=_structural_rows)
            if not structural['complete']:reasons.append('CONFLICT_CHECK_INCOMPLETE')
            elif structural['conflicting_counterpart_count']:reasons.append(REASON)
            return {'assertion_id':assertion_id,'assertion_revision':target,'current_revision':record['current_revision'],'policy_revision':policy['revision'],
                    'engine':'guarded-promotion-v2','structural_conflicts':structural,'policy_values':rules,'verification_policy_revision':verification_policy['revision'],
                    'enabled':rules['enabled'],'ready':not reasons,'reasons':sorted(set(reasons)),
                    'review_revision':review['revision'] if review else 0,'effective_min_confidence':threshold,
                    'independent_sources':len(groups),'groups':sorted(sorted(members) for members,_ in groups),
                    'eligible_sources':eligible,'excluded_sources':excluded,'identities':identities}

    def apply(self,session,scope_id,assertion_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'accept')
            report=self.check(session,scope_id,assertion_id)
            old=self.store.db.execute('SELECT * FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,assertion_id)).fetchone()
            managed=None if not old else self.store.db.execute('SELECT action FROM promotion_records WHERE scope_id=? AND assertion_id=? AND acceptance_revision=?',(scope_id,assertion_id,old['revision'])).fetchone()
            if not report['enabled']:return {'action':'disabled','report':report,'verification':{'state':'not_requested','reason':'PROMOTION_DISABLED'}}
            if old and (old['status']=='retracted' or (old['status']=='disputed' and not managed)):
                return {'action':'manual_hold','report':report,'verification':{'state':'not_requested','reason':'MANUAL_HOLD'}}
            from .verification import Verification
            verification=Verification(self.store)._enqueue_structural(session,scope_id,report)
            target=report['assertion_revision'];action=None
            if report['ready']:
                if old and old['status']=='accepted' and old['accepted_revision']==target:return {'action':'unchanged','report':report,'verification':verification}
                action='accepted'
            elif old and old['status']=='accepted' and managed:
                accepted=self.check(session,scope_id,assertion_id,assertion_revision=old['accepted_revision'])
                if not accepted['ready']:report=accepted;target=old['accepted_revision'];action='disputed'
            if action is None:return {'action':'blocked','report':report,'verification':verification}
            operation='auto-promotion:'+digest([report,action,old['revision'] if old else 0])
            result=self.store.accept(session,scope_id,assertion_id,assertion_revision=target,expected_assertion_revision=report['current_revision'],
                expected_acceptance_revision=old['revision'] if old else 0,status=action,reason='Versioned automatic promotion policy: '+(','.join(report['reasons']) or 'reviewed independent evidence'),operation_id=operation)
            self.store.db.execute('INSERT INTO promotion_records VALUES (?,?,?,?,?,?,?,?,?)',
                (identifier(),scope_id,assertion_id,target,result['acceptance_revision'],action,report['policy_revision'],encode(report),self.store.clock()))
            return {'action':action,'acceptance':result,'report':report,'verification':verification}

    def dispatch(self,session,scope_id,*,limit=100):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Dispatch at most 100 knowledge events')
        with self.store.transaction():
            for permission in ('read','accept','work'):self.store._authorize(session,scope_id,permission)
            consumer='promotion-conflicts/v1'
            cursor=self.store.db.execute('SELECT last_sequence FROM pipeline_cursors WHERE scope_id=? AND consumer=?',(scope_id,consumer)).fetchone()
            after=cursor[0] if cursor else 0
            events=self.store.db.execute('SELECT sequence,aggregate_type FROM outbox WHERE scope_id=? AND sequence>? ORDER BY sequence LIMIT ?',(scope_id,after,limit)).fetchall()
            relevant=any(row['aggregate_type'] in ('assertion','acceptance','review','source','predicate_policy','automation_policy') for row in events)
            job=None
            if events:
                end=events[-1]['sequence']
                if relevant:job=self.queue._enqueue(scope_id,kind='promotion.scope',dedupe_key='promotion-events:'+str(after)+':'+str(end),payload={'after':''},input_versions=[])
                self.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?) ON CONFLICT(scope_id,consumer) DO UPDATE SET last_sequence=excluded.last_sequence',(scope_id,consumer,end))
            return {'processed':len(events),'job_id':None if job is None else job['id'],'page_full':len(events)==limit,'model_required':False}

    def run_one(self,session,scope_id,*,limit=100):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Promotion page size must be 1 to 100.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'accept')
            self.dispatch(session,scope_id)
            job=self.queue.claim(session,scope_id,kinds=['promotion.source','promotion.entity','promotion.scope'])
            if job is None:return {'state':'idle'}
            payload=job['payload']
            def effect():
                rows=self.store.db.execute('SELECT id FROM assertions WHERE scope_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,payload['after'],limit+1)).fetchall()
                results=[]
                for row in rows[:limit]:
                    if job['kind']=='promotion.source':
                        current=self.store.get_assertion(session,scope_id,row['id'])
                        evidence=list(current['evidence'])
                        accepted=self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,row['id'])).fetchone()
                        if accepted:evidence+=self.store.get_assertion(session,scope_id,row['id'],accepted[0])['evidence']
                        if not any(payload['source_id']==ref['source_id'] or payload['source_id'] in self.trust.lineage(scope_id,ref['source_id'],ref['source_revision'])['visited'] for ref in evidence):continue
                    if job['kind']=='promotion.entity':
                        body=self.store.get_assertion(session,scope_id,row['id'])['body']
                        accepted=self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,row['id'])).fetchone()
                        oldbody={} if not accepted else self.store.get_assertion(session,scope_id,row['id'],accepted[0])['body']
                        if payload['entity_id'] not in [body.get('subject_id'),body.get('object_entity_id'),oldbody.get('subject_id'),oldbody.get('object_entity_id')]:continue
                    results.append(self.apply(session,scope_id,row['id']))
                if len(rows)>limit:
                    next_payload={**payload,'after':rows[limit-1]['id']}
                    self.queue._enqueue(scope_id,kind=job['kind'],dedupe_key='promotion-next:'+digest([job['kind'],next_payload,job['input_versions']]),payload=next_payload,input_versions=job['input_versions'])
                return {'processed':len(rows[:limit]),'actions':[r['action'] for r in results],'verification':[{'assertion_id':r['report']['assertion_id'],**r['verification']} for r in results],'has_more':len(rows)>limit}
            return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=payload,effect=effect)
