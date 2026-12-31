"""Withdrawal changes eligibility, never erases shared provenance or old receipts."""
from test_schema_fixture import assert_current_schema
from contextlib import closing
from pathlib import Path
import sqlite3,unittest
from unittest.mock import patch
import test_extraction as fixtures
import test_evidence_producers as producers
from test_model_transport import configuration
from test_schema_fixture import without_evidence_withdrawals_schema,EVIDENCE_WITHDRAWAL_OBJECTS,pre_v101_extraction_fixture
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_contributions import EvidenceContributions
from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
from seraph_platform.models import ModelConfiguration
from seraph_platform.retrieval import Retrieval
from seraph_platform.review import KnowledgeReview


class WithdrawalTests(unittest.TestCase):
    held=producers.ProducerTests.held
    def setUp(self):
        self.f=fixtures.ExtractionTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.api=EvidenceWithdrawals(self.f.store)
    def auto(self):
        f=self.f;job=f.enqueue();done=f.process();key=done['result']['ingested'][0]['assertion_id']
        c=EvidenceContributions(f.store).get(f.admin,f.scope,key,assertion_revision=1)['items'][0]
        return job,key,c['contribution_id']
    def plan(self,c):return self.api.preview(self.f.admin,self.f.scope,contribution_id=c)
    def apply(self,c,plan=None,**kw):
        args=dict(contribution_id=c,preview_digest=(plan or self.plan(c))['preview_digest'],reason='Synthetic erroneous contribution',operation_id='withdraw',confirm_withdraw=True);args.update(kw)
        return self.api.apply(self.f.admin,self.f.scope,**args)
    def test_last_contribution_retires_active_edge_preserves_report_and_replays(self):
        f=self.f;job,key,c=self.auto();report=f.extraction.get(f.admin,f.scope,job['id']);before=f.store.db.total_changes
        plan=self.plan(c);self.assertTrue(plan['executable']);self.assertFalse(plan['edge_active_after']);self.assertEqual(f.store.db.total_changes,before)
        self.assertEqual(Retrieval(f.store).search(f.agent,f.scope,query='Service',layer='L2')['total'],1)
        result=self.apply(c,plan);self.assertTrue(result['withdrawn']);self.assertFalse(result['edge_active'])
        self.assertEqual(result['feedback']['review']['status'],'needs_review');self.assertEqual(f.store.get_assertion(f.admin,f.scope,key)['evidence'],[])
        self.assertEqual(Retrieval(f.store).search(f.agent,f.scope,query='Service',layer='L2')['total'],0)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_evidence').fetchone()[0],1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0],1)
        self.assertEqual(f.extraction.get(f.admin,f.scope,job['id']),report);self.assertEqual(f.transport.calls,1)
        before=f.store.db.total_changes;self.assertEqual(self.apply(c,plan),result);self.assertEqual(f.store.db.total_changes,before)
        self.assertIn('CONTRIBUTION_WITHDRAWN',self.plan(c)['blockers'])
        with self.assertRaises(PlatformError):self.apply(c,operation_id='withdraw-again')
        self.assertTrue(EvidenceContributions(f.store).get(f.admin,f.scope,key,assertion_revision=1)['items'][0]['withdrawn'])
    def test_shared_auto_contributions_keep_edge_until_last_withdrawal(self):
        f=self.f;_,key,c=self.auto();values=configuration();values['language']['model']='synthetic-other'
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=values,expected_revision=1,reason='Synthetic other model',operation_id='model-other')
        f.extraction.enqueue(f.agent,f.scope,source_id=f.source['source_id'],source_revision=1,model_revision=2);f.process()
        items=EvidenceContributions(f.store).get(f.admin,f.scope,key,assertion_revision=1)['items'];second=items[1]['contribution_id']
        self.assertTrue(self.plan(c)['edge_active_after']);self.assertTrue(self.apply(c)['edge_active'])
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,key)['evidence']),1)
        self.assertFalse(self.plan(second)['edge_active_after']);self.assertFalse(self.apply(second,operation_id='withdraw-second')['edge_active'])
        self.assertEqual(f.store.get_assertion(f.admin,f.scope,key)['evidence'],[])
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],2)
    def test_review_link_withdrawal_retains_other_source_and_disputes_acceptance(self):
        f=self.f;job,target,source,args=self.held();f.extraction.review_resolve(f.admin,f.scope,**args)
        f.store.accept(f.admin,f.scope,target['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accepted')
        c=next(r['contribution_id'] for r in EvidenceContributions(f.store).get(f.admin,f.scope,target['assertion_id'],assertion_revision=1)['items'] if r['producer'])
        result=self.apply(c);self.assertEqual(result['acceptance_disputed']['status'],'disputed')
        self.assertEqual(f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['evidence'],[{'source_id':f.source['source_id'],'source_revision':1}])
        self.assertEqual(f.extraction._decision(f.scope,job['id'],0)['action'],'link_existing')
        self.assertEqual(Retrieval(f.store).search(f.agent,f.scope,query='Fictional',layer='L3')['total'],0)
    def test_fresh_native_contribution_reactivates_but_old_receipt_replay_does_not(self):
        f=self.f;job,key,c=self.auto();plan=self.plan(c);self.apply(c,plan)
        # A completed producer remains a completed receipt, not a fresh contribution.
        self.assertEqual(f.process(),{'state':'idle'});self.assertEqual(f.store.get_assertion(f.admin,f.scope,key)['evidence'],[])
        body=f.store.get_assertion(f.admin,f.scope,key)['body'];events=f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        f.store.create_assertion(f.admin,f.scope,body=body,source_id=f.source['source_id'],source_revision=1,operation_id='new-support')
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,key)['evidence']),1)
        self.assertGreater(f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],events)
        rows=EvidenceContributions(f.store).get(f.admin,f.scope,key,assertion_revision=1)['items'];self.assertFalse(rows[-1]['edge_added']);self.assertFalse(rows[-1]['withdrawn'])
        self.assertEqual(KnowledgeReview(f.store).get(f.admin,f.scope,key)['status'],'needs_review')
    def test_stale_cohort_review_and_source_head_previews_are_rejected(self):
        f=self.f;_,key,c=self.auto();old=self.plan(c)
        f.store.create_assertion(f.admin,f.scope,body=f.store.get_assertion(f.admin,f.scope,key)['body'],source_id=f.source['source_id'],source_revision=1,operation_id='independent')
        with self.assertRaises(PlatformError) as error:self.apply(c,old)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        old=self.plan(c);KnowledgeReview(f.store).feedback(f.admin,f.scope,key,assertion_revision=1,kind='uncertain',reason='Synthetic review',operation_id='feedback')
        with self.assertRaises(PlatformError) as error:self.apply(c,old)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        old=self.plan(c);f.store.record_source(f.admin,f.scope,system='L1',external_id='file',content='New synthetic source',expected_revision=1,operation_id='source-new')
        with self.assertRaises(PlatformError) as error:self.apply(c,old)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],0)
    def test_historical_unbound_and_newer_target_revision_block(self):
        f=self.f;_,key,c=self.auto();body=f.store.get_assertion(f.admin,f.scope,key)['body']
        f.store.create_assertion(f.admin,f.scope,body=body,source_id=f.source['source_id'],source_revision=1,operation_id='manual')
        unbound=EvidenceContributions(f.store).get(f.admin,f.scope,key,assertion_revision=1)['items'][-1]['contribution_id']
        self.assertIn('PRODUCER_UNPROVEN',self.plan(unbound)['blockers'])
        f.store.revise_assertion(f.admin,f.scope,key,body={'text':'Independent changed claim'},source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='revise')
        self.assertIn('TARGET_REVISION_CHANGED',self.plan(c)['blockers'])
        with self.assertRaises(PlatformError):self.apply(c)
    def test_permissions_confirmation_and_credentials_are_checked(self):
        f=self.f;_,_,c=self.auto();plan=self.plan(c)
        with self.assertRaises(PlatformError):self.apply(c,plan,confirm_withdraw=False)
        with self.assertRaises(PlatformError):self.apply(c,plan,reason='password=synthetic-sensitive')
        with self.assertRaises(PlatformError):self.api.preview(f.agent,f.scope,contribution_id=c)
        with self.assertRaises(PlatformError):self.api.apply(f.agent,f.scope,contribution_id=c,preview_digest=plan['preview_digest'],reason='Synthetic',operation_id='agent-withdraw',confirm_withdraw=True)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],0)
    def test_final_event_failure_rolls_back_every_effect_and_receipt(self):
        f=self.f;_,_,c=self.auto();plan=self.plan(c);original=f.store._event
        def event(*a,**kw):
            if a[4]=='evidence.contribution_withdrawn':raise RuntimeError('Synthetic final event failure')
            return original(*a,**kw)
        with patch.object(f.store,'_event',side_effect=event):
            with self.assertRaises(RuntimeError):self.apply(c,plan)
        for table in ('evidence_contribution_withdrawals','knowledge_feedback','review_revisions'):
            self.assertEqual(f.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='withdraw'").fetchone())
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM active_assertion_evidence').fetchone()[0],1)
        self.assertTrue(self.apply(c,plan)['withdrawn'])
    def test_reserved_effect_receipt_is_not_adopted_and_old_create_does_not_reactivate(self):
        from seraph_platform.core import digest
        f=self.f;job,key,c=self.auto()
        # The exact producer receipt is preserved and must not reactivate an edge.
        body=f.store.get_assertion(f.admin,f.scope,key)['body']
        plan=self.plan(c);self.apply(c,plan)
        f.store.create_assertion(f.agent,f.scope,body=body,source_id=f.source['source_id'],source_revision=1,operation_id=f"extract:{job['id']}:0")
        self.assertEqual(f.store.get_assertion(f.admin,f.scope,key)['evidence'],[])
        # A reserved nested receipt must never stand in for a fresh effect.
        other=f.store.record_source(f.admin,f.scope,system='L1',external_id='another',content='Independent synthetic sentence.',operation_id='another-source')
        f.enqueue(other);done=f.process();second=done['result']['ingested'][0]['assertion_id']
        c2=EvidenceContributions(f.store).get(f.admin,f.scope,second,assertion_revision=1)['items'][0]['contribution_id']
        KnowledgeReview(f.store).feedback(f.admin,f.scope,second,assertion_revision=1,kind='uncertain',reason='Synthetic erroneous contribution',operation_id='evidence-withdraw:'+digest('reserved-withdraw')+':feedback')
        with self.assertRaises(PlatformError) as error:self.apply(c2,operation_id='reserved-withdraw')
        self.assertEqual(error.exception.code,'EVIDENCE_WITHDRAWAL_REUSED')
        self.assertNotIn('CONTRIBUTION_WITHDRAWN',self.plan(c2)['blockers'])

    def test_withdrawal_rows_are_immutable_and_projection_is_required(self):
        f=self.f;_,_,c=self.auto();self.apply(c)
        for sql in ('UPDATE evidence_contribution_withdrawals SET reason=reason','DELETE FROM evidence_contribution_withdrawals'):
            with self.assertRaises(sqlite3.IntegrityError),f.store.transaction():f.store.db.execute(sql)
        path=f.store.path
        f.store.db.execute('DROP VIEW active_assertion_evidence')
        with self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')
    def test_legacy_unknown_and_unrecorded_edges_remain_conservatively_active(self):
        f=self.f;_,key,c=self.auto()
        with f.store.transaction():
            f.store.db.execute("""INSERT INTO evidence_contributions
                (id,workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,origin_kind)
                SELECT 'legacy:synthetic',workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,'legacy_unknown'
                FROM evidence_contributions WHERE id=?""",(c,))
        self.assertTrue(self.plan(c)['edge_impact']['has_unknown_attribution'])
        self.assertTrue(self.apply(c)['edge_active'])
        self.assertIn('PRODUCER_UNPROVEN',self.plan('legacy:synthetic')['blockers'])
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,key)['evidence']),1)
        extra=f.store.record_source(f.admin,f.scope,system='fixture',external_id='unrecorded',content='Synthetic gap',operation_id='gap-source')
        with f.store.transaction():f.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(key,1,f.scope,extra['source_id'],1))
        ledger=EvidenceContributions(f.store).get(f.admin,f.scope,key,assertion_revision=1)
        self.assertTrue(ledger['has_unrecorded_evidence']);self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,key)['evidence']),2)

    def test_withdrawn_support_cannot_be_assessed_embedded_or_promoted(self):
        from seraph_platform.vectors import VectorIndex
        from seraph_platform.promotion import Promotion
        from seraph_platform.lexical_canonical import CanonicalLexicalIndex
        from seraph_platform.context import MemoryContext
        import test_vector_index as vector_fixtures
        f=self.f;_,key,c=self.auto();transport=vector_fixtures.FixtureTransport();vectors=VectorIndex(f.store,transport=transport)
        vectors.build(f.admin,f.scope,key,expected_assertion_revision=1,expected_model_revision=1,operation_id='before-vector')
        index=CanonicalLexicalIndex(f.store);index.rebuild()
        self.assertEqual(Retrieval(f.store,candidate_index=index).search(f.agent,f.scope,query='Service',layer='L2')['total'],1)
        self.apply(c)
        self.assertEqual(Retrieval(f.store,candidate_index=index).search(f.agent,f.scope,query='Service',layer='L2')['total'],0)
        self.assertEqual(vectors.search(f.agent,f.scope,query='Service')['total'],0)
        calls=transport.calls
        with self.assertRaises(PlatformError) as error:
            vectors.build(f.admin,f.scope,key,expected_assertion_revision=1,expected_model_revision=1,operation_id='after-vector')
        self.assertEqual(error.exception.code,'SOURCE_REVIEW_REQUIRED');self.assertEqual(transport.calls,calls)
        review=KnowledgeReview(f.store)
        with self.assertRaises(PlatformError) as error:
            review.assess(f.admin,f.scope,key,assertion_revision=1,expected_review_revision=review.get(f.admin,f.scope,key)['review_revision'],
                status='verified',confidence=1,evidence=[{'source_id':f.source['source_id'],'source_revision':1}],reason='Synthetic reassessment',operation_id='bad-assess')
        self.assertEqual(error.exception.code,'EVIDENCE_REQUIRED')
        self.assertIn('INDEPENDENT_EVIDENCE_REQUIRED',Promotion(f.store).check(f.admin,f.scope,key)['reasons'])
        context=MemoryContext(f.store).build(f.agent,f.scope,task='Service',include_profile=False,include_l2=True)
        self.assertFalse(any(item['content']=='Service uses Host.' for item in context['items']))
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],1)

    def test_inactive_physical_source_cannot_rescue_a_stopped_active_source(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        f=self.f;job,target,_,args=self.held();f.extraction.review_resolve(f.admin,f.scope,**args)
        c=next(r['contribution_id'] for r in EvidenceContributions(f.store).get(f.admin,f.scope,target['assertion_id'],assertion_revision=1)['items'] if r['producer'])
        self.apply(c)
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=f.source['source_id'])
        request=requests.record(f.admin,f.scope,review=review,reason='Synthetic local stop',operation_id='stop-request',confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,
            reason='Synthetic local stop',operation_id='stop-active',confirm_local_stop=True)
        record=f.store.get_assertion(f.admin,f.scope,target['assertion_id']);self.assertTrue(record['content_suppressed'])
        self.assertEqual(record['body']['text'],'[来源已停止使用]')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_evidence WHERE assertion_id=?',(target['assertion_id'],)).fetchone()[0],2)

    def test_partial59_migration_rolls_back_all_new_objects(self):
        f=self.f
        with pre_v101_extraction_fixture():self.auto()
        path=f.store.path.parent/'failed59.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_evidence_withdrawals_schema(db);db.execute("UPDATE platform_meta SET value='58' WHERE key='schema_version'");db.commit()
        def snapshot():
            with closing(sqlite3.connect(path)) as db:
                return list(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name')),list(db.execute('SELECT * FROM platform_meta ORDER BY key'))
        before=snapshot();read=Path.read_text
        def broken(p,*a,**kw):return read(p,*a,**kw)+'\nCREATE TABLE incomplete(' if p.name=='migration_v59.sql' else read(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(snapshot(),before)

    def test_incomplete_cohort_blocks_apply_without_truncating_ownership(self):
        f=self.f;_,key,c=self.auto();body=f.store.get_assertion(f.admin,f.scope,key)['body']
        with f.store.transaction():
            for i in range(500):f.store.create_assertion(f.admin,f.scope,body=body,source_id=f.source['source_id'],source_revision=1,operation_id=f'cohort-{i}')
        plan=self.plan(c);self.assertIn('EVIDENCE_SCAN_LIMIT',plan['blockers']);self.assertIsNone(plan['edge_active_after'])
        with self.assertRaises(PlatformError):self.apply(c,plan)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],0)

    def test_protected_export_restore_preserves_withdrawal_and_original_receipt(self):
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.frozen_export import FrozenExport,DB,file_sha
        from seraph_platform.protected_restore import ProtectedRestore
        from seraph_platform.forgetting_catalog import ForgettingCatalog
        f=self.f;_,key,c=self.auto();plan=self.plan(c);receipt=self.apply(c,plan)
        scopes=[r[0] for r in f.store.db.execute('SELECT id FROM scopes ORDER BY id')];expected={};catalogs=[]
        for scope in scopes:
            ScopeMaintenance(f.store).configure(f.admin,scope,frozen=True,expected_revision=0,reason='Synthetic export',operation_id='freeze-'+scope)
            expected[scope]=1;record=ForgettingCatalog(f.store).export(f.admin,scope)
            catalogs.append({k:record[k] for k in ('catalog','catalog_digest')})
        bundle=f.store.path.parent/'withdrawal-export';target=f.store.path.parent/'withdrawal-restored'
        FrozenExport(f.store).create(f.admin,output_dir=bundle,expected_maintenance_revisions=expected,export_id='withdrawal-export')
        fingerprint=file_sha(bundle/DB)
        ProtectedRestore().restore(bundle=bundle,output_dir=target,restore_id='withdrawal-restore',catalogs=catalogs,confirm_restore=True,confirm_read_barrier=True)
        with closing(PlatformStore(target/DB)) as restored:
            with self.assertRaises(PlatformError) as error:restored.get_assertion(f.admin,f.scope,key)
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            for scope in scopes:ScopeMaintenance(restored).configure(f.admin,scope,frozen=False,expected_revision=1,reason='Synthetic resume',operation_id='resume-'+scope)
            self.assertEqual(restored.get_assertion(f.admin,f.scope,key)['evidence'],[])
            self.assertEqual(restored.db.execute('SELECT count(*) FROM assertion_evidence').fetchone()[0],1)
            self.assertEqual(restored.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],1)
            self.assertEqual(EvidenceWithdrawals(restored).apply(f.admin,f.scope,contribution_id=c,preview_digest=plan['preview_digest'],reason='Synthetic erroneous contribution',operation_id='withdraw',confirm_withdraw=True),receipt)
            self.assertEqual(restored.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertEqual(file_sha(bundle/DB),fingerprint)

    def test_withdrawal_clears_numeric_confidence_on_an_existing_pending_review(self):
        f=self.f;_,key,c=self.auto();review=KnowledgeReview(f.store)
        review.assess(f.admin,f.scope,key,assertion_revision=1,expected_review_revision=0,status='needs_review',confidence=.6,
            evidence=[{'source_id':f.source['source_id'],'source_revision':1}],reason='Synthetic incomplete review',operation_id='pending-numeric')
        plan=self.plan(c);self.assertEqual(plan['review']['confidence'],.6)
        result=self.apply(c,plan);self.assertEqual(result['feedback']['review']['review_revision'],2)
        self.assertIsNone(result['feedback']['review']['confidence']);self.assertEqual(result['feedback']['review']['status'],'needs_review')
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.verify'").fetchone()[0],2)

    def test_core58_migration_keeps_original_tables_and_no_invented_withdrawals(self):
        f=self.f
        with pre_v101_extraction_fixture():_,key,c=self.auto()
        path=f.store.path.parent/'core58.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_evidence_withdrawals_schema(db);db.execute("UPDATE platform_meta SET value='58' WHERE key='schema_version'");db.commit()
            names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='platform_meta'")]
            before={n:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+n+'"')) for n in names}
        inode=path.stat().st_ino
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual({n:sorted(repr(tuple(r)) for r in upgraded.db.execute('SELECT * FROM "'+n+'"')) for n in names},before)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],0)
            self.assertEqual(len(upgraded.get_assertion(f.admin,f.scope,key)['evidence']),1)
            self.assertTrue(EvidenceWithdrawals(upgraded).preview(f.admin,f.scope,contribution_id=c)['executable'])
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])


class WithdrawalHTTPTests(unittest.TestCase):
    def test_real_http_schema_scope_authority_apply_and_replay_ceiling(self):
        import test_platform_service as http_fixtures
        from seraph_platform.extraction import Extraction
        from seraph_platform.service import Credential
        h=http_fixtures.ServiceTests();h.setUp();self.addCleanup(h.doCleanups)
        ModelConfiguration(h.store).configure(h.owner,h.scope,values=configuration(),expected_revision=0,reason='Synthetic model',operation_id='model')
        source=h.store.record_source(h.owner,h.scope,system='L1',external_id='http-source',content='Service uses Host.',operation_id='source')
        api=Extraction(h.store,transport=fixtures.FixtureLanguage());api.enqueue(h.owner,h.scope,source_id=source['source_id'],source_revision=1,model_revision=1)
        key=api.run_one(h.owner,h.scope)['result']['ingested'][0]['assertion_id']
        c=EvidenceContributions(h.store).get(h.owner,h.scope,key,assertion_revision=1)['items'][0]['contribution_id']
        specs={d['name']:d['inputSchema'] for d in h.service.descriptors()}
        self.assertEqual(specs['evidence_withdrawal_apply']['properties']['confirm_withdraw']['type'],'boolean')
        self.assertFalse(specs['evidence_withdrawal_apply']['additionalProperties'])
        self.assertEqual(h.call('evidence_withdrawal_preview',contribution_id=c)[0],404)
        h.store.set_grants(h.owner,h.agent.principal_id,h.scope,['read','write','accept'])
        self.assertEqual(h.call('evidence_withdrawal_preview',scope_id=h.private,contribution_id=c)[0],404)
        self.assertEqual(h.call('evidence_withdrawal_preview',contribution_id=c,principal_id=h.owner.principal_id)[0],400)
        status,plan=h.call('evidence_withdrawal_preview',contribution_id=c);self.assertEqual(status,200)
        args=dict(contribution_id=c,preview_digest=plan['result']['preview_digest'],reason='Synthetic HTTP withdrawal',operation_id='http-withdraw',confirm_withdraw=True)
        status,done=h.call('evidence_withdrawal_apply',**args);self.assertEqual(status,200);self.assertTrue(done['result']['withdrawn'])
        self.assertEqual(h.call('evidence_withdrawal_apply',**args),(status,done))
        credential=h.service.credentials[0]
        h.service.credentials=(Credential(credential.digest,credential.principal_id,credential.scope_ids,credential.expires_at,frozenset({'read'})),)
        self.assertEqual(h.call('evidence_withdrawal_apply',**args),(400,{'error':'INSUFFICIENT_SCOPE'}))
        self.assertEqual(h.call('evidence_withdrawal_preview',contribution_id=c),(400,{'error':'INSUFFICIENT_SCOPE'}))
        self.assertEqual(h.call('evidence_contributions_get',assertion_id=key,assertion_revision=1)[0],200)
