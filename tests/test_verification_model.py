"""Local injected model outputs; real memory API, no external provider."""
import json,unittest
from test_verification_consumer import ConsumerTests
from test_model_transport import configuration
from seraph_platform.models import ModelConfiguration
from seraph_platform.verification_model import VerificationModelEvaluator,SCHEMA
from seraph_platform.verification_consumer import VerificationConsumer
from seraph_platform.client import ClientError

class VerificationModelTests(unittest.TestCase):
    def setUp(self):
        self.f=ConsumerTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f.f.fixture;self.settings=ModelConfiguration(f.store)
        self.settings.configure(f.owner,f.scope,values=configuration(),expected_revision=0,reason='Synthetic metadata',operation_id='model')
        self.output={'schema':SCHEMA,'outcome':'uncertain','confidence':.2,'reason':'Only one fictional source','citations':[{**self.f.ref,'quote':'Fictional evidence'}]}
    def adapter(self,callback=None):
        outer=self
        class Fake:
            enabled=True
            def language(self,values,*,instructions,content):
                outer.request=json.loads(content);outer.instructions=instructions
                if callback:callback()
                return json.dumps(outer.output)
        return VerificationModelEvaluator(self.f.f.client,model_revision=1,transport=Fake())
    def context(self):
        job=self.f.f.client.call('verification_claim',{})
        return self.f.f.client.call('verification_context',{'job_id':job['id']}),[self.f.f.client.call('source_get',self.f.ref)]
    def test_model_proposal_runs_through_consumer_without_applying_assessment(self):
        adapter=self.adapter();consumer=VerificationConsumer(self.f.f.client,adapter)
        result=consumer.run_once();self.assertEqual(result['state'],'reported');self.assertFalse(result['assessment_applied'])
        self.assertEqual(adapter.last_run['citation_count'],1)
        report=self.f.f.client.call('verification_get',{'job_id':result['job_id']})
        self.assertIn('Fictional evidence',report['result']['submission']['reason'])
        self.assertEqual(report['result']['model_provenance_origin'],'reporter_declared/v1')
        self.assertEqual(report['result']['submission']['model_provenance']['model_revision'],1)
        self.assertEqual(report['result']['submission']['model_provenance']['instructions_sha256'],adapter.last_run['instructions_sha256'])
        self.assertEqual(self.f.f.fixture.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
    def test_invented_quotes_and_schema_extensions_are_rejected(self):
        context,evidence=self.context()
        self.output['citations'][0]['quote']='Invented proof'
        with self.assertRaises(ClientError):self.adapter()(context,evidence,lambda:None)
        self.output['citations'][0]['quote']='Fictional evidence';self.output['apply_assessment']=True
        with self.assertRaises(ClientError):self.adapter()(context,evidence,lambda:None)
    def test_configuration_changed_during_generation_rejects_output(self):
        context,evidence=self.context();f=self.f.f.fixture
        def change():self.settings.configure(f.owner,f.scope,values=configuration(),expected_revision=1,reason='New revision',operation_id='model-change')
        with self.assertRaises(ClientError):self.adapter(change)(context,evidence,lambda:None)
    def test_network_disabled_by_default(self):
        context,evidence=self.context()
        with self.assertRaises(ClientError) as error:VerificationModelEvaluator(self.f.f.client,model_revision=1)(context,evidence,lambda:None)
        self.assertEqual(error.exception.code,'MODEL_DISABLED')

    def test_real_model_transport_uses_local_synthetic_provider(self):
        import threading
        from http.server import HTTPServer,BaseHTTPRequestHandler
        from seraph_platform.models import ModelTransport
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                outer.model_request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                content=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(outer.output)}}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
        server=HTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        f=self.f.f.fixture
        try:
            self.settings.configure(f.owner,f.scope,values=configuration(f'http://127.0.0.1:{server.server_port}/v1'),expected_revision=1,reason='Synthetic provider only',operation_id='local-provider')
            adapter=VerificationModelEvaluator(self.f.f.client,model_revision=2,transport=ModelTransport(enabled=True))
            result=VerificationConsumer(self.f.f.client,adapter).run_once()
            self.assertEqual(result['state'],'reported');self.assertFalse(result['assessment_applied'])
            self.assertEqual(self.model_request['messages'][0]['role'],'system')
            self.assertEqual(self.model_request['messages'][1]['role'],'user')
            self.assertFalse(self.model_request['stream'])
            self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:server.shutdown();thread.join(timeout=5);server.server_close()

    def test_credential_lines_are_masked_before_model_input(self):
        context,evidence=self.context()
        evidence[0]['content']+='\npassword: synthetic-private-value\n'
        self.adapter()(context,evidence,lambda:None)
        self.assertNotIn('synthetic-private-value',json.dumps(self.request))
        self.output['citations'][0]['quote']='password: synthetic-private-value'
        with self.assertRaises(ClientError):self.adapter()(context,evidence,lambda:None)

    def test_configuration_race_before_report_commit_is_atomic(self):
        adapter=self.adapter();f=self.f.f.fixture
        def race(context,evidence,heartbeat):
            proposal=adapter(context,evidence,heartbeat)
            self.settings.configure(f.owner,f.scope,values=configuration(),expected_revision=1,reason='Commit race',operation_id='commit-race')
            return proposal
        consumer=VerificationConsumer(self.f.f.client,race)
        with self.assertRaises(ClientError):consumer.run_once()
        self.assertEqual(consumer.pending_status()['state'],'report_retry_required')
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)
        self.assertEqual(self.f.f.client.call('knowledge_review_get',{'assertion_id':self.f.claim['assertion_id']})['status'],'needs_review')

    def test_saved_report_replay_survives_later_model_configuration_change(self):
        result=VerificationConsumer(self.f.f.client,self.adapter()).run_once();f=self.f.f.fixture
        before=self.f.f.client.call('verification_get',{'job_id':result['job_id']})
        self.settings.configure(f.owner,f.scope,values=configuration(),expected_revision=1,reason='Later revision',operation_id='later-model')
        replay=self.f.f.client.call('verification_report',{'job_id':before['id'],'fencing_token':before['fencing_token'],**before['result']['submission']})
        self.assertEqual(replay,before)

    def test_model_provenance_survives_journal_reopen_and_exact_replay(self):
        from pathlib import Path
        from seraph_platform.verification_delivery import VerificationDelivery
        real=self.f.f.client;path=Path(self.f.f.fixture.temp.name)/'model-report.db'
        class Lost:
            binding_id=real.binding_id
            def call(self,name,args):
                result=real.call(name,args)
                if name=='verification_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        lost=Lost();journal=VerificationDelivery(path,lost)
        try:
            consumer=VerificationConsumer(lost,self.adapter(),delivery=journal)
            with self.assertRaises(ClientError):consumer.run_once()
            provenance=journal.pending_report()['model_provenance']
        finally:journal.close()
        journal=VerificationDelivery(path,real)
        try:
            def forbidden(*_):self.fail('Do not regenerate a persisted report')
            consumer=VerificationConsumer(real,forbidden,delivery=journal)
            result=consumer.retry_report()
            report=real.call('verification_get',{'job_id':result['job_id']})
            self.assertEqual(report['result']['submission']['model_provenance'],provenance)
            self.assertIsNone(journal.pending_report())
        finally:journal.close()

    def test_backend_rejects_malformed_model_provenance_without_writes(self):
        client=self.f.f.client;job=client.call('verification_claim',{})
        args={'job_id':job['id'],'fencing_token':job['fencing_token'],'outcome':'uncertain','confidence':.2,'evidence':[self.f.ref],'reason':'Synthetic validation','model_provenance':{'schema':'seraph.verification-model/1','model_revision':True,'recipe':'archived-quotes/v1','instructions_sha256':'0'*64}}
        before=self.f.f.fixture.store.db.total_changes
        with self.assertRaises(ClientError):client.call('verification_report',args)
        self.assertEqual(self.f.f.fixture.store.db.total_changes,before)
        descriptor=next(t for t in client.tools()['tools'] if t['name']=='verification_report')
        self.assertIn('object',descriptor['inputSchema']['properties']['model_provenance']['type'])
        self.assertNotIn('model_provenance',descriptor['inputSchema']['required'])

    def test_exact_published_skill_remains_pinned_after_new_publication(self):
        from seraph_platform.skills import SkillRegistry
        f=self.f.f.fixture;skills=SkillRegistry(f.store)
        skills.save_draft(f.owner,f.scope,'team.verify',purpose='verify',instructions='Old focused guidance',expected_revision=0,reason='Draft',operation_id='verify-draft')
        old=skills.publish(f.owner,f.scope,'team.verify',expected_revision=1,release_version='1.0.0',reason='Reviewed',operation_id='verify-publish')
        skills.save_draft(f.owner,f.scope,'team.verify',purpose='verify',instructions='New focused guidance',expected_revision=2,reason='New draft',operation_id='verify-draft-new')
        skills.publish(f.owner,f.scope,'team.verify',expected_revision=3,release_version='2.0.0',reason='Reviewed newer',operation_id='verify-publish-new')
        adapter=VerificationModelEvaluator(self.f.f.client,model_revision=1,transport=self.adapter().transport,skill_id='team.verify',skill_revision=old['revision'])
        result=VerificationConsumer(self.f.f.client,adapter).run_once()
        self.assertIn('Old focused guidance',self.instructions);self.assertNotIn('New focused guidance',self.instructions)
        report=self.f.f.client.call('verification_get',{'job_id':result['job_id']})
        self.assertEqual(report['result']['submission']['model_provenance']['skill']['revision'],old['revision'])

    def test_draft_skill_never_reaches_model_transport(self):
        from seraph_platform.skills import SkillRegistry
        f=self.f.f.fixture
        SkillRegistry(f.store).save_draft(f.owner,f.scope,'team.verify',purpose='verify',instructions='Unpublished',expected_revision=0,reason='Draft only',operation_id='unpublished-verify')
        context,evidence=self.context()
        adapter=VerificationModelEvaluator(self.f.f.client,model_revision=1,transport=self.adapter().transport,skill_id='team.verify',skill_revision=1)
        with self.assertRaises(ClientError):adapter(context,evidence,lambda:None)
        self.assertFalse(hasattr(self,'request'))
        tools={t['name']:t for t in self.f.f.client.tools()['tools']}
        self.assertIn('verify',tools['skill_save_draft']['inputSchema']['properties']['purpose']['enum'])
        self.assertNotIn('purpose',tools['cache_workbench_process']['inputSchema']['properties'])

    def test_publishing_verification_builtin_does_not_bind_l1_cache_processing(self):
        from seraph_platform.cache import MemoryCache
        from seraph_platform.skills import SkillRegistry
        from seraph_platform.processing import CacheProcessing
        from unittest.mock import patch
        f=self.f.f.fixture;skills=SkillRegistry(f.store)
        MemoryCache(f.store).create(f.owner,f.scope,name='Fictional working cache',content='Fictional cache content',operation_id='cache')
        skills.save_draft(f.owner,f.scope,'memory.verify',purpose='verify',instructions='Custom verification focus',expected_revision=0,reason='Draft',operation_id='builtin-verify-draft')
        with patch.object(CacheProcessing,'ensure',side_effect=AssertionError('Verification must not modify L1 binding')):
            release=skills.publish(f.owner,f.scope,'memory.verify',expected_revision=1,release_version='1.0.0',reason='Reviewed',operation_id='builtin-verify-publish')
        self.assertEqual(release['manifest']['purpose'],'verify')

    def test_backend_rejects_skill_or_prompt_digest_mismatch_atomically(self):
        import copy
        client=self.f.f.client;job=client.call('verification_claim',{})
        context=client.call('verification_context',{'job_id':job['id']})
        proposal=self.adapter()(context,[client.call('source_get',self.f.ref)],lambda:None)
        before=self.f.f.fixture.store.db.total_changes
        for field in ('content_digest','instructions_sha256'):
            changed=copy.deepcopy(proposal)
            if field=='content_digest':changed['model_provenance']['skill'][field]='0'*64
            else:changed['model_provenance'][field]='0'*64
            with self.assertRaises(ClientError):client.call('verification_report',{'job_id':job['id'],'fencing_token':job['fencing_token'],**changed})
            self.assertEqual(self.f.f.fixture.store.db.total_changes,before)

    def test_counterclaims_reach_model_but_their_sources_are_not_report_citable(self):
        client=self.f.f.client;context,evidence=self.context()
        source=client.call('source_record',{'system':'counter-context','external_id':'other','content':'Fictional opposing evidence','operation_id':'opposing-source'})
        opposing=client.call('source_get',{'source_id':source['source_id'],'source_revision':1})
        context['counterparts']=[{'reason':'opposite_polarity_same_structured_claim','record':{'assertion_id':'opposing-claim','revision':1,'body':{'text':'Opposing fictional claim'},'evidence':[{'source_id':source['source_id'],'source_revision':1}]}}]
        context['counterpart_snapshot_complete']=True
        self.adapter()(context,[*evidence,opposing],lambda:None)
        self.assertIn('Opposing fictional claim',self.request['counterclaims'][0]['claim'])
        self.assertFalse(next(s for s in self.request['sources'] if s['source_id']==source['source_id'])['report_citable'])
        self.output['citations']=[{'source_id':source['source_id'],'source_revision':1,'quote':'Fictional opposing evidence'}]
        with self.assertRaises(ClientError):self.adapter()(context,[*evidence,opposing],lambda:None)

    def test_incomplete_counterpart_snapshot_cannot_propose_verified(self):
        context,evidence=self.context();context['counterpart_snapshot_complete']=False
        self.output['outcome']='verified'
        with self.assertRaises(ClientError) as error:self.adapter()(context,evidence,lambda:None)
        self.assertEqual(error.exception.code,'MODEL_INCOMPLETE_CONTEXT')

    def test_legacy_recipe_prompt_provenance_still_commits(self):
        import hashlib
        from seraph_platform.verification_model import instructions_for_skill
        client=self.f.f.client;context,evidence=self.context();proposal=self.adapter()(context,evidence,lambda:None)
        skill=client.call('skill_get',{'skill_id':'memory.verify','skill_revision':0})
        proposal['model_provenance']['recipe']='archived-quotes/v1'
        proposal['model_provenance']['instructions_sha256']=hashlib.sha256(instructions_for_skill(skill['manifest'],'archived-quotes/v1').encode()).hexdigest()
        job=client.call('verification_get',{'job_id':context['job_id']})
        result=client.call('verification_report',{'job_id':job['id'],'fencing_token':job['fencing_token'],**proposal})
        self.assertEqual(result['state'],'succeeded');self.assertFalse(result['result']['applied'])

    def test_bound_recipe_without_context_digest_is_rejected_before_writes(self):
        client=self.f.f.client;context,evidence=self.context()
        proposal=self.adapter()(context,evidence,lambda:None)
        del proposal['model_provenance']['context_digest']
        job=client.call('verification_get',{'job_id':context['job_id']})
        before=self.f.f.fixture.store.db.total_changes
        with self.assertRaises(ClientError):client.call('verification_report',{'job_id':job['id'],'fencing_token':job['fencing_token'],**proposal})
        self.assertEqual(self.f.f.fixture.store.db.total_changes,before)

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(VerificationModelTests)
