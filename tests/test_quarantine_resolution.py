"""Explicit manual identity review cannot implicitly verify knowledge or send old intents."""
import copy
import hashlib
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
import unittest
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.migration_quarantine import MigrationQuarantine,source_held
from seraph_platform.retrieval import Retrieval
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.review import KnowledgeReview
from seraph_platform.migration_decisions import template
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.client import PlatformClient
import test_decision_executor as fixtures


class QuarantineResolutionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExecutorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.owner,self.scope=self.f.store,self.f.session,self.f.scope
        self.q=MigrationQuarantine(self.store)
        self.source=self.store.db.execute('SELECT source_id FROM trilium_notes').fetchone()[0]
        self.hold()

    def hold(self):
        return self.q.apply(self.owner,self.f.batch,self.f.report,reviewer='User',reason='Deferred review',
            evidence_ref='user:policy',operation_id='hold')

    def args(self,**changes):
        row=self.store.db.execute('SELECT * FROM migration_review_holds').fetchone()
        args=dict(instance_id='fixture',review_id='note:unbound',report=self.f.report,document=self.f.doc,
            expected_record_digest=row['record_digest'],expected_hold_operation_id='hold',
            reviewed_source_revision=1,expected_head=None,operation_id='resolve')
        args.update(changes);return args

    def resolve(self,**changes):return self.q.resolve(self.owner,self.scope,**self.args(**changes))

    def test_atomic_existing_binding_replay_listing_and_reopen(self):
        first=self.resolve();self.assertEqual(first,self.resolve())
        self.assertEqual(first['disposition'],'bind_entity');self.assertFalse(first['knowledge_accepted'])
        binding=LegacyAccess(self.store).note_targets(self.owner,self.scope,instance_id='fixture',note_id='unbound')
        self.assertEqual(len(binding['entity_ids']),1);self.assertFalse(source_held(self.store,self.scope,self.source))
        page=self.q.list(self.owner,self.scope,instance_id='fixture')
        self.assertEqual((page['unresolved_total'],page['resolved_total']),(0,1))
        self.assertEqual(page['items'][0]['resolution'],'bind_entity')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)
        reopened=PlatformStore(self.f.path)
        try:self.assertEqual(MigrationQuarantine(reopened).list(self.owner,self.scope,instance_id='fixture'),page)
        finally:reopened.close()
        for sql in ('DELETE FROM migration_review_resolutions',"UPDATE migration_review_resolutions SET disposition='historical'"):
            with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute(sql)

    def test_candidate_revision_requires_separate_knowledge_verification_after_release(self):
        # Even claims manually created after the initial hold must not spring
        # into recall when an administrator reviews only the note's identity.
        fact=self.store.create_assertion(self.owner,self.scope,body={'text':'Held claim'},source_id=self.source,
            source_revision=1,operation_id='claim')['assertion_id']
        result=self.resolve();self.assertEqual(result['paused_claim_revisions'],1)
        for layer in ('L2','L3'):
            self.assertEqual(Retrieval(self.store).search(self.owner,self.scope,query='Held',layer=layer)['total'],0)
        self.assertEqual(KnowledgeReview(self.store).get(self.owner,self.scope,fact)['status'],'needs_review')
        with self.assertRaises(PlatformError) as caught:
            self.store.accept(self.owner,self.scope,fact,assertion_revision=1,expected_assertion_revision=1,
                expected_acceptance_revision=0,reason='Not yet verified',operation_id='accept')
        self.assertEqual(caught.exception.code,'REVIEW_REQUIRED')

    def test_historical_l3_stays_paused_while_independent_current_l2_is_preserved(self):
        f=fixtures.ExecutorTests();f.setUp();self.addCleanup(f.doCleanups)
        s=f.store;source=s.db.execute('SELECT source_id FROM trilium_notes').fetchone()[0]
        fact=s.create_assertion(f.session,f.scope,body={'text':'Reviewed original claim'},source_id=source,
            source_revision=1,operation_id='claim')['assertion_id']
        s.accept(f.session,f.scope,fact,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Before quarantine',operation_id='accept')
        independent=s.record_source(f.session,f.scope,system='independent',external_id='current',
            content='Independent current claim',operation_id='independent')
        s.revise_assertion(f.session,f.scope,fact,body={'text':'Independent current claim'},
            source_id=independent['source_id'],source_revision=1,expected_revision=1,
            reason='Independent current evidence',operation_id='revise')
        q=MigrationQuarantine(s);q.apply(f.session,f.batch,f.report,reviewer='User',reason='Defer',
            evidence_ref='user:policy',operation_id='hold')
        hold=s.db.execute('SELECT * FROM migration_review_holds').fetchone()
        result=q.resolve(f.session,f.scope,instance_id='fixture',review_id='note:unbound',report=f.report,document=f.doc,
            expected_record_digest=hold['record_digest'],expected_hold_operation_id='hold',
            reviewed_source_revision=1,operation_id='resolve')
        self.assertEqual(result['paused_claim_revisions'],1)
        self.assertEqual(Retrieval(s).search(f.session,f.scope,query='current')['total'],1)
        self.assertEqual(Retrieval(s).search(f.session,f.scope,query='original',layer='L3')['total'],0)
        self.assertEqual(KnowledgeReview(s).get(f.session,f.scope,fact)['status'],'unassessed')
        with self.assertRaises(PlatformError):s.accept(f.session,f.scope,fact,assertion_revision=1,
            expected_assertion_revision=2,expected_acceptance_revision=1,reason='Still held',operation_id='old-accept')

    def test_new_source_version_does_not_inherit_old_review(self):
        self.resolve()
        source=self.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(self.source,)).fetchone()
        self.store.record_source(self.owner,self.scope,system=source['system'],external_id=source['external_id'],
            content='New unreviewed note content',expected_revision=1,operation_id='new-content')
        self.assertTrue(source_held(self.store,self.scope,self.source))
        page=self.q.list(self.owner,self.scope,instance_id='fixture')
        self.assertEqual(page['unresolved_total'],1)
        self.assertEqual(page['items'][0]['reviewed_source_revision'],1)
        self.assertEqual(page['items'][0]['current_source_revision'],2)
        self.assertEqual(LegacyAccess(self.store).note_targets(self.owner,self.scope,
            instance_id='fixture',note_id='unbound')['disposition'],'quarantined')

    def test_historical_disposition_keeps_source_blocked(self):
        self.f.doc['decisions'][0].update(action='historical',target=None)
        self.assertEqual(self.resolve()['disposition'],'historical')
        self.assertTrue(source_held(self.store,self.scope,self.source))
        binding=LegacyAccess(self.store).note_targets(self.owner,self.scope,instance_id='fixture',note_id='unbound')
        self.assertEqual(binding['disposition'],'historical');self.assertEqual(binding['entity_ids'],[])

    def test_stale_hold_source_and_decision_head_roll_back_resolution(self):
        for changes in ({'expected_record_digest':'wrong'},{'expected_hold_operation_id':'wrong'},
                {'reviewed_source_revision':2},{'expected_head':'wrong'}):
            with self.assertRaises(PlatformError):self.resolve(**changes)
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM migration_review_resolutions').fetchone()[0],0)
            self.assertTrue(source_held(self.store,self.scope,self.source))

    def test_missing_or_pending_decision_does_not_release(self):
        doc=template(self.f.report)
        with self.assertRaises(PlatformError):self.resolve(document=doc)
        self.assertTrue(source_held(self.store,self.scope,self.source))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM migration_review_resolutions').fetchone()[0],0)

    def test_independent_creation_still_requires_separate_explicit_flag(self):
        import test_note_registration as registration
        f=registration.RegistrationTests();f.setUp();self.addCleanup(f.doCleanups)
        q=MigrationQuarantine(f.store)
        q.apply(f.session,f.batch,f.report,reviewer='User',reason='Defer',evidence_ref='user:policy',operation_id='hold')
        hold=f.store.db.execute('SELECT * FROM migration_review_holds').fetchone()
        args=dict(instance_id='fixture',review_id='note:asset-note',report=f.report,document=f.doc,
            expected_record_digest=hold['record_digest'],expected_hold_operation_id='hold',
            reviewed_source_revision=1,operation_id='resolve')
        with self.assertRaises(PlatformError) as caught:q.resolve(f.session,f.scope,**args)
        self.assertEqual(caught.exception.code,'ENTITY_CREATION_CONFIRMATION_REQUIRED')
        self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)
        result=q.resolve(f.session,f.scope,**args,allow_create=True)
        self.assertTrue(result['decision']['created']);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)

    def test_permission_and_maintenance_are_rechecked_before_receipt_replay(self):
        self.resolve()
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=True,expected_revision=0,
            reason='Freeze',operation_id='freeze')
        with self.assertRaises(PlatformError):self.resolve()
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=False,expected_revision=1,
            reason='Resume',operation_id='resume')
        self.store.db.execute('UPDATE principals SET admin=0 WHERE id=?',(self.owner.principal_id,))
        with self.assertRaises(PlatformError):self.resolve()

    def test_competing_reviews_cannot_resolve_twice(self):
        other=PlatformStore(self.f.path);self.addCleanup(other.close);barrier=threading.Barrier(2)
        args=self.args()
        def run(q,key):
            barrier.wait()
            try:q.resolve(self.owner,self.scope,**{**args,'operation_id':key});return 'resolved'
            except PlatformError as exc:return exc.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            left=pool.submit(run,self.q,'review-one');right=pool.submit(run,MigrationQuarantine(other),'review-two')
            self.assertCountEqual([left.result(),right.result()],['resolved','REVIEW_ALREADY_RESOLVED'])

    def test_old_queued_write_remains_stale_after_explicit_review(self):
        import test_trilium_push_queue as queue
        f=queue.PushQueueTests();f.setUp();self.addCleanup(f.doCleanups)
        f.enqueue();mapping=f.fixture.base.f;q=MigrationQuarantine(f.store)
        head=mapping.executor._head(mapping.batch,'note:unbound')['id']
        q.apply(f.session,mapping.batch,mapping.report,reviewer='User',reason='Defer',evidence_ref='user:policy',operation_id='hold')
        hold=f.store.db.execute('SELECT * FROM migration_review_holds').fetchone()
        q.resolve(f.session,f.scope,instance_id='fixture',review_id='note:unbound',report=mapping.report,document=mapping.doc,
            expected_record_digest=hold['record_digest'],expected_hold_operation_id='hold',reviewed_source_revision=1,
            expected_head=head,operation_id='resolve')
        calls=len(f.fixture.remote.calls);done=f.lane.process_one(f.session,f.scope)
        self.assertEqual(done['error_code'],'TRILIUM_INTENT_STALE')
        self.assertEqual(calls,len(f.fixture.remote.calls));self.assertEqual(f.fixture.writes(),0)

    def test_authenticated_tool_has_object_documents_and_explicit_review_parameters(self):
        token='synthetic-resolution-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.owner.principal_id,
            frozenset({self.scope}),self.store.clock()+3600)
        server=local_server(ToolService(self.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient(f'http://127.0.0.1:{server.server_port}',self.scope,'secret://fixture',lambda _:token)
            schema=next(item for item in client.tools()['tools'] if item['name']=='migration_quarantine_resolve')['inputSchema']
            self.assertEqual(schema['properties']['report']['type'],'object')
            self.assertEqual(schema['properties']['allow_create']['type'],'boolean')
            self.assertEqual(schema['properties']['reviewed_source_revision']['type'],['integer','null'])
            item=client.call('migration_quarantine_get',{'instance_id':'fixture','review_id':'note:unbound'})
            self.assertEqual(item['document']['decisions'][0]['action'],'pending')
            self.assertEqual(client.call('migration_quarantine_resolve',self.args())['disposition'],'bind_entity')
        finally:server.shutdown();thread.join(5);server.server_close()

    def test_large_inventory_can_be_reviewed_through_compact_single_item_evidence(self):
        f=fixtures.ExecutorTests();f.setUp();self.addCleanup(f.doCleanups)
        f.report['audit']['large_inventory_context']='x'*300000
        q=MigrationQuarantine(f.store);q.apply(f.session,f.batch,f.report,reviewer='User',reason='Defer',
            evidence_ref='user:policy',operation_id='hold')
        item=q.get(f.session,f.scope,instance_id='fixture',review_id='note:unbound')
        import json
        self.assertLess(len(json.dumps(item).encode()),8192)
        item['document']['decisions'][0].update(action='bind_entity',target={'legacy_entity_id':'1'},
            reviewer='Owner',reason='Reviewed exact source and target identity',evidence_refs=['inventory:checked'])
        args={key:item[key] for key in ('report','document','expected_record_digest','expected_hold_operation_id',
            'reviewed_source_revision','expected_head')}
        result=q.resolve(f.session,f.scope,instance_id='fixture',review_id='note:unbound',operation_id='resolve',**args)
        self.assertEqual(result['disposition'],'bind_entity')
