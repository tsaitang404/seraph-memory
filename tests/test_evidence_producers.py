"""New producer bindings match saved decisions; old commands are never adopted."""
from contextlib import closing
from pathlib import Path
import sqlite3,unittest
from unittest.mock import patch
import test_extraction as fixtures
from test_model_transport import configuration
from test_schema_fixture import without_evidence_producers_schema,EVIDENCE_PRODUCER_OBJECTS,pre_v101_extraction_fixture
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_contributions import EvidenceContributions
from seraph_platform.evidence_producers import EvidenceProducers
from seraph_platform.extraction import Extraction
from seraph_platform.models import ModelConfiguration


class ProducerTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExtractionTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
    def entries(self,key,store=None):
        f=self.f;return EvidenceContributions(store or f.store).get(f.admin,f.scope,key,assertion_revision=1)['items']
    def held(self):
        f=self.f
        f.store.create_assertion(f.admin,f.scope,body={'text':'Fictional service uses storage on the primary host.'},source_id=f.source['source_id'],source_revision=1,operation_id='near')
        quote='Fictional service uses storage on the primary hosts.'
        source=f.store.record_source(f.admin,f.scope,system='L1',external_id='held',content=quote,operation_id='held-source')
        job=f.enqueue(source);self.assertEqual(f.process()['state'],'succeeded')
        target=f.store.create_assertion(f.admin,f.scope,body={'text':quote},source_id=f.source['source_id'],source_revision=1,operation_id='target')
        plan=f.extraction.review_preview(f.admin,f.scope,job_id=job['id'],ordinal=0,action='link_existing',assertion_id=target['assertion_id'])
        self.assertEqual(plan['blockers'],[])
        args=dict(job_id=job['id'],ordinal=0,action='link_existing',assertion_id=target['assertion_id'],preview_digest=plan['preview_digest'],reason='Synthetic link',operation_id='resolve-link')
        return job,target,source,args
    def test_shared_edge_impact_changes_preview_without_deleting_evidence(self):
        f=self.f;job,target,source,args=self.held();f.extraction.review_resolve(f.admin,f.scope,**args)
        preview=f.extraction.review_link_correction_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
        impact=preview['shared_evidence_impact'];self.assertEqual(impact['other_contributions'],0)
        self.assertTrue(impact['scan_complete']);self.assertFalse(impact['exclusive_ownership_proven'])
        before=f.store.db.total_changes
        again=f.extraction.review_link_correction_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
        self.assertEqual(preview,again);self.assertEqual(f.store.db.total_changes,before)
        f.store.create_assertion(f.admin,f.scope,body=f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['body'],
            source_id=source['source_id'],source_revision=1,operation_id='shared-support')
        changed=f.extraction.review_link_correction_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
        self.assertEqual(changed['shared_evidence_impact']['other_contributions'],1)
        self.assertNotEqual(changed['preview_digest'],preview['preview_digest'])
        self.assertNotEqual(changed['shared_evidence_impact']['cohort_digest'],impact['cohort_digest'])
        self.assertEqual(changed['shared_evidence_impact']['physical_edges_deleted'],0)
        self.assertFalse(changed['shared_evidence_impact']['withdrawal_available'])
        with self.assertRaises(PlatformError) as error:
            f.extraction.review_link_correction(f.admin,f.scope,job_id=job['id'],ordinal=0,
                preview_digest=preview['preview_digest'],reason='Synthetic stale cohort',operation_id='stale-cohort',confirm_pause=True)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='stale-cohort'").fetchone())

    def test_edge_impact_never_claims_complete_counts_after_scan_limit(self):
        f=self.f;f.enqueue();done=f.process();key=done['result']['ingested'][0]['assertion_id']
        contribution=self.entries(key)[0]['contribution_id']
        body=f.store.get_assertion(f.admin,f.scope,key)['body']
        with f.store.transaction():
            for i in range(500):
                f.store.create_assertion(f.admin,f.scope,body=body,source_id=f.source['source_id'],source_revision=1,operation_id=f'shared-{i}')
        with f.store.transaction(read_only=True):impact=EvidenceContributions(f.store).edge_impact(f.scope,contribution)
        self.assertFalse(impact['scan_complete']);self.assertEqual(len(impact['contributors']),500)
        self.assertIsNone(impact['other_contributions']);self.assertIsNone(impact['has_unknown_attribution'])
        self.assertFalse(impact['withdrawal_available'])

    def test_edge_impact_requires_snapshot_and_scope_match(self):
        f=self.f;f.enqueue();done=f.process();key=done['result']['ingested'][0]['assertion_id']
        contribution=self.entries(key)[0]['contribution_id'];ledger=EvidenceContributions(f.store)
        with self.assertRaises(RuntimeError):ledger.edge_impact(f.scope,contribution)
        with f.store.transaction(read_only=True):
            with self.assertRaises(PlatformError) as error:ledger.edge_impact('unrelated-scope',contribution)
            self.assertEqual(error.exception.code,'NOT_FOUND')

    def test_auto_binding_is_exact_and_repeat_worker_does_not_rebind(self):
        f=self.f;job=f.enqueue();done=f.process();self.assertEqual(done['state'],'succeeded')
        key=done['result']['ingested'][0]['assertion_id'];rows=self.entries(key)
        self.assertEqual(rows[0]['producer'],{'kind':'extraction.auto','job_id':job['id'],'ordinal':0,'decision_revision':None})
        self.assertEqual(f.process(),{'state':'idle'});self.assertEqual(self.entries(key),rows)
        self.assertEqual(f.transport.calls,1)
    def test_distinct_auto_jobs_share_edge_but_have_distinct_contributions(self):
        f=self.f;first=f.enqueue();done=f.process();key=done['result']['ingested'][0]['assertion_id']
        values=configuration();values['language']['model']='synthetic-second-model'
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=values,expected_revision=1,reason='Synthetic second model',operation_id='model-two')
        second=f.extraction.enqueue(f.agent,f.scope,source_id=f.source['source_id'],source_revision=1,model_revision=2)
        self.assertEqual(f.process()['state'],'succeeded');rows=self.entries(key)
        self.assertEqual({r['producer']['job_id'] for r in rows},{first['id'],second['id']})
        self.assertEqual([r['edge_added'] for r in rows],[True,False]);self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_evidence').fetchone()[0],1)
    def test_link_preview_reports_binding_not_exclusive_ownership_and_replay_is_stable(self):
        f=self.f;job,target,source,args=self.held();result=f.extraction.review_resolve(f.admin,f.scope,**args)
        rows=self.entries(target['assertion_id']);self.assertIsNone(rows[0]['producer'])
        self.assertEqual(rows[1]['producer'],{'kind':'extraction.review_link','job_id':job['id'],'ordinal':0,'decision_revision':1})
        plan=f.extraction.review_link_correction_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
        self.assertTrue(plan['contribution_binding_proven']);self.assertEqual(plan['contribution_binding']['contribution_id'],rows[1]['contribution_id'])
        self.assertFalse(plan['evidence_ownership_proven']);self.assertFalse(plan['linked_evidence_removed'])
        self.assertEqual(f.extraction.review_resolve(f.admin,f.scope,**args),result);self.assertEqual(self.entries(target['assertion_id']),rows)
        f.store.create_assertion(f.admin,f.scope,body=f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['body'],source_id=source['source_id'],source_revision=1,operation_id='independent-support')
        current=self.entries(target['assertion_id']);self.assertEqual(len(current),3);self.assertIsNone(current[2]['producer'])
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['evidence']),2)
    def test_link_bind_failure_rolls_back_decision_edge_ledger_and_receipts(self):
        f=self.f;job,target,_,args=self.held();before=self.entries(target['assertion_id']);original=f.extraction.get(f.admin,f.scope,job['id'])
        with patch.object(EvidenceProducers,'bind',side_effect=RuntimeError('Synthetic final bind failure')):
            with self.assertRaises(RuntimeError):f.extraction.review_resolve(f.admin,f.scope,**args)
        self.assertEqual(self.entries(target['assertion_id']),before)
        self.assertEqual(f.extraction.get(f.admin,f.scope,job['id']),original)
        self.assertEqual(f.extraction.review_resolutions(f.admin,f.scope,job_id=job['id'])['items'],[])
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id=?",(args['operation_id'],)).fetchone())
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_producer_bindings').fetchone()[0],0)
        self.assertTrue(f.extraction.review_resolve(f.admin,f.scope,**args)['resolution_applied'])
    def test_auto_bind_failure_keeps_no_partial_claim_or_contribution(self):
        f=self.f;f.enqueue()
        with patch.object(EvidenceProducers,'bind',side_effect=PlatformError('EVIDENCE_PRODUCER_MISMATCH','Synthetic mismatch')):
            result=f.process()
        self.assertEqual(result['state'],'failed')
        for table in ('assertions','assertion_evidence','extraction_claims','evidence_contributions','evidence_producer_bindings'):
            self.assertEqual(f.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id LIKE 'extract:%'").fetchone())
    def test_existing_reserved_command_is_not_adopted_for_a_new_decision(self):
        f=self.f;job,target,source,args=self.held();leaf=f"extraction-review:{job['id']}:0:1"
        f.store.create_assertion(f.admin,f.scope,body=f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['body'],source_id=source['source_id'],source_revision=1,operation_id=leaf)
        before=self.entries(target['assertion_id'])
        with self.assertRaises(PlatformError) as error:f.extraction.review_resolve(f.admin,f.scope,**args)
        self.assertEqual(error.exception.code,'EVIDENCE_PRODUCER_REUSED');self.assertEqual(self.entries(target['assertion_id']),before)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_producer_bindings').fetchone()[0],0)
    def test_binding_validation_and_immutability_do_not_allow_native_or_wrong_context(self):
        f=self.f;job=f.enqueue();done=f.process();key=done['result']['ingested'][0]['assertion_id']
        for sql in ('UPDATE evidence_producer_bindings SET ordinal=2','DELETE FROM evidence_producer_bindings'):
            with self.assertRaises(sqlite3.IntegrityError),f.store.transaction():f.store.db.execute(sql)
        with self.assertRaises(PlatformError),f.store.transaction():
            EvidenceProducers(f.store).bind(f.agent,f.scope,job['id'],0,kind='extraction.auto',decision_revision=0,operation_id='unrelated-command')
        self.assertEqual(len(self.entries(key)),1)
    def test_old57_contexts_stay_unbound_and_receipt_replay_does_not_backfill(self):
        f=self.f
        with pre_v101_extraction_fixture():job,target,_,args=self.held()
        result=f.extraction.review_resolve(f.admin,f.scope,**args)
        path=f.store.path.parent/'historical57.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_evidence_producers_schema(db)
            db.execute("UPDATE platform_meta SET value='57' WHERE key='schema_version'");db.commit()
        with closing(PlatformStore(path)) as upgraded:
            api=Extraction(upgraded);before=EvidenceContributions(upgraded).get(f.admin,f.scope,target['assertion_id'],assertion_revision=1)
            self.assertTrue(all(r['producer'] is None for r in before['items']))
            self.assertEqual(api.review_resolve(f.admin,f.scope,**args),result)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM evidence_producer_bindings').fetchone()[0],0)
            plan=api.review_link_correction_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
            self.assertFalse(plan['contribution_binding_proven']);self.assertFalse(plan['evidence_ownership_proven'])
            self.assertFalse(upgraded.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_existing_auto_leaf_is_not_adopted_and_task_failure_keeps_old_support(self):
        f=self.f;job=f.enqueue();leaf=f"extract:{job['id']}:0"
        native=f.store.create_assertion(f.agent,f.scope,body={'text':'Service uses Host.'},source_id=f.source['source_id'],source_revision=1,operation_id=leaf)
        before=self.entries(native['assertion_id']);result=f.process()
        self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'EVIDENCE_PRODUCER_REUSED')
        self.assertEqual(self.entries(native['assertion_id']),before)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_producer_bindings').fetchone()[0],0)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM extraction_claims').fetchone()[0],0)

    def test_partial58_migration_rolls_back_all_new_schema_and_metadata(self):
        f=self.f
        with pre_v101_extraction_fixture():f.enqueue();f.process()
        path=f.store.path.parent/'failed58.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_evidence_producers_schema(db)
            db.execute("UPDATE platform_meta SET value='57' WHERE key='schema_version'");db.commit()
        def snapshot():
            with closing(sqlite3.connect(path)) as db:
                names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                return list(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name')),{name:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+name+'"')) for name in names}
        before=snapshot();read=Path.read_text
        def broken(p,*a,**kw):return read(p,*a,**kw)+'\nCREATE TABLE incomplete(' if p.name=='migration_v58.sql' else read(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(snapshot(),before)

    def test_link_after_dismiss_reopen_uses_exact_third_decision_revision(self):
        f=self.f;job,target,_,args=self.held()
        dismissed=f.extraction.review_preview(f.admin,f.scope,job_id=job['id'],ordinal=0,action='dismiss')
        f.extraction.review_resolve(f.admin,f.scope,job_id=job['id'],ordinal=0,action='dismiss',preview_digest=dismissed['preview_digest'],reason='Synthetic dismissal',operation_id='dismiss-first')
        reopen=f.extraction.review_reopen_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
        f.extraction.review_reopen(f.admin,f.scope,job_id=job['id'],ordinal=0,preview_digest=reopen['preview_digest'],reason='Synthetic reopened review',operation_id='reopen-second',confirm_reopen=True)
        plan=f.extraction.review_preview(f.admin,f.scope,job_id=job['id'],ordinal=0,action='link_existing',assertion_id=target['assertion_id'])
        args.update(preview_digest=plan['preview_digest'],operation_id='resolve-third')
        f.extraction.review_resolve(f.admin,f.scope,**args)
        rows=self.entries(target['assertion_id']);self.assertEqual(rows[-1]['producer']['decision_revision'],3)
        correction=f.extraction.review_link_correction_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
        self.assertEqual(correction['decision_revision'],3);self.assertEqual(correction['contribution_binding']['decision_revision'],3)
        self.assertTrue(correction['contribution_binding_proven']);self.assertFalse(correction['evidence_ownership_proven'])
