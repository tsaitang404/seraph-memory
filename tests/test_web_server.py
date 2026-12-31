import hashlib
import http.client
import json
from pathlib import Path
import secrets
import tempfile
import threading
import unittest

from seraph_platform import PlatformStore,Session
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website,COOKIE


class WebsiteTests(unittest.TestCase):
    def test_authenticated_cross_version_propagation_preserves_csrf_boundary(self):
        from seraph_platform.extraction import Extraction
        from seraph_platform.evidence_inheritance import EvidenceInheritance
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        from test_extraction import FixtureLanguage
        entities=[self.store.create_entity(self.owner,self.scope,namespace='web-propagation',external_key=str(n),type_key='host',name='Synthetic',operation_id='web-propagation-entity-'+str(n))['entity_id'] for n in range(3)]
        source=self.store.record_source(self.owner,self.scope,system='L1',external_id='web-propagation',content='Synthetic propagation evidence.',operation_id='web-propagation-source')
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic',operation_id='web-propagation-model')
        transport=FixtureLanguage();transport.mode='structured';extraction=Extraction(self.store,transport=transport)
        extraction.enqueue(self.owner,self.scope,source_id=source['source_id'],source_revision=1,model_revision=1,entity_ids=entities[:2])
        key=extraction.run_one(self.owner,self.scope)['result']['ingested'][0]['assertion_id']
        root=self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=?',(key,)).fetchone()[0]
        api=EvidenceInheritance(self.store);plan=api.plan(self.owner,self.scope,assertion_id=key,from_revision=1)
        body=self.store.get_assertion(self.owner,self.scope,key)['body']
        with self.store.transaction(),api.capture(self.owner,self.scope,operation_id='web-propagation-register',reason='Synthetic') as frame:
            self.store.revise_assertion(self.owner,self.scope,key,body={**body,'subject_id':entities[2]},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='web-propagation-child')
            child=self.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='web-propagation-child'").fetchone()[0];frame.register(plan,contribution_id=child)
        token,csrf=self.login()
        def call(name,args,anti_csrf=csrf):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=anti_csrf)
        status,raw,_=call('evidence_propagation_preview',{'contribution_id':root});self.assertEqual(status,200);plan=json.loads(raw)['result']
        args=dict(contribution_id=root,preview_digest=plan['preview_digest'],reason='Synthetic correction',operation_id='web-propagation-apply',confirm_withdraw=True)
        self.assertNotEqual(call('evidence_propagation_apply',args,anti_csrf='invalid')[0],200)
        self.assertFalse(self.store.db.execute('SELECT 1 FROM evidence_contribution_withdrawals WHERE contribution_id=?',(root,)).fetchone())
        status,raw,_=call('evidence_propagation_apply',args);self.assertEqual(status,200);receipt=json.loads(raw)['result'];self.assertTrue(receipt['withdrawn'])
        self.assertEqual(json.loads(call('evidence_propagation_apply',args)[1])['result'],receipt);self.assertEqual(transport.calls,1)
        self.assertEqual(self.request('/evidence-propagation-ui.mjs')[0],200)

    def test_authenticated_evidence_contribution_preview_and_withdrawal(self):
        from seraph_platform.extraction import Extraction
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        from test_extraction import FixtureLanguage
        source=self.store.record_source(self.owner,self.scope,system='L1',external_id='evidence-web',content='Synthetic web contribution.',operation_id='evidence-web-source')
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic configuration',operation_id='evidence-model')
        transport=FixtureLanguage();api=Extraction(self.store,transport=transport)
        job=api.enqueue(self.owner,self.scope,source_id=source['source_id'],source_revision=1,model_revision=1)
        fact=api.run_one(self.owner,self.scope)['result']['ingested'][0]['assertion_id']
        token,csrf=self.login()
        def call(name,args,anti_csrf=csrf):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=anti_csrf)
        status,body,_=call('evidence_contributions_get',{'assertion_id':fact,'assertion_revision':1})
        self.assertEqual(status,200);c=json.loads(body)['result']['items'][0]['contribution_id']
        status,body,_=call('evidence_withdrawal_preview',{'contribution_id':c});self.assertEqual(status,200);plan=json.loads(body)['result']
        args={'contribution_id':c,'preview_digest':plan['preview_digest'],'reason':'Synthetic correction','operation_id':'web-withdraw','confirm_withdraw':True}
        self.assertNotEqual(call('evidence_withdrawal_apply',args,anti_csrf='invalid')[0],200)
        status,body,_=call('evidence_withdrawal_apply',args);self.assertEqual(status,200);result=json.loads(body)['result'];self.assertTrue(result['withdrawn'])
        self.assertEqual(json.loads(call('evidence_withdrawal_apply',args)[1])['result'],result)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,fact)['evidence'],[])
        self.assertEqual(transport.calls,1)
        status,asset,headers=self.request('/evidence-ui.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderEvidenceContributions',asset);self.assertIn('javascript',headers['Content-Type'])

    def test_authenticated_promotion_rechecks_guards_and_pins_acceptance(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='promotion-ui',content='Fictional unverified evidence.',operation_id='promotion-ui-source')
        claim=self.store.create_assertion(self.owner,self.scope,body={'text':'Fictional promotion claim'},source_id=source['source_id'],source_revision=1,operation_id='promotion-ui-claim')['assertion_id']
        token,csrf=self.login()
        def call(name,args):
            status,raw,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            return status,json.loads(raw)
        status,body=call('promotion_check',{'assertion_id':claim,'assertion_revision':1})
        self.assertEqual(status,200);report=body['result'];self.assertEqual(report['assertion_id'],claim);self.assertEqual(report['assertion_revision'],1);self.assertEqual(report['current_revision'],1);self.assertFalse(report['ready'])
        args=dict(assertion_id=claim,expected_assertion_revision=1,expected_acceptance_revision=0,operation_id='promotion-ui-blocked')
        status,body=call('knowledge_promote',args)
        self.assertEqual(status,200);self.assertEqual(body['result']['action'],'blocked');self.assertEqual(body['result']['report']['assertion_id'],claim)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances WHERE assertion_id=?',(claim,)).fetchone()[0],0)
        self.store.accept(self.owner,self.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic human decision',operation_id='promotion-ui-manual')
        status,body=call('knowledge_promote',{**args,'operation_id':'promotion-ui-stale'})
        self.assertEqual(status,400);self.assertEqual(body['error'],'REVISION_CONFLICT')
        self.assertEqual(self.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(claim,)).fetchone()[0],1)

    def test_authenticated_feedback_and_assessment_pin_versions_and_receipts(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='review-ui',content='Fictional review evidence.',operation_id='review-ui-source')
        claim=self.store.create_assertion(self.owner,self.scope,body={'text':'Fictional review claim'},source_id=source['source_id'],source_revision=1,operation_id='review-ui-claim')['assertion_id']
        token,csrf=self.login()
        def call(name,args):
            status,raw,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            return status,json.loads(raw)
        status,body=call('knowledge_feedback',dict(assertion_id=claim,assertion_revision=1,kind='uncertain',reason='Check evidence',operation_id='review-ui-feedback'))
        self.assertEqual(status,200);feedback=body['result'];self.assertTrue(feedback['feedback_id']);self.assertTrue(feedback['verification_job_id'])
        review=feedback['review'];self.assertEqual(review['assertion_id'],claim);self.assertEqual(review['assertion_revision'],1);self.assertEqual(review['status'],'needs_review');self.assertIsNone(review['confidence'])
        args=dict(assertion_id=claim,assertion_revision=1,expected_review_revision=review['review_revision'],status='verified',confidence=.9,evidence=[{'source_id':source['source_id'],'source_revision':1}],reason='Checked current evidence',operation_id='review-ui-assess')
        status,body=call('knowledge_assess',args)
        self.assertEqual(status,200);saved=body['result'];self.assertEqual(saved['assertion_id'],claim);self.assertEqual(saved['assertion_revision'],1);self.assertGreater(saved['review_revision'],review['review_revision'])
        status,body=call('knowledge_assess',{**args,'operation_id':'review-ui-stale'})
        self.assertEqual(status,400);self.assertEqual(body['error'],'REVISION_CONFLICT')
        status,body=call('knowledge_detail',{'assertion_id':claim})
        self.assertEqual(status,200);self.assertEqual({key:body['result']['review'][key] for key in saved},saved)

    def test_historical_knowledge_http_separates_selected_review_from_current_cas(self):
        from seraph_platform.review import KnowledgeReview
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='history-web',content='Fictional historical evidence.',operation_id='history-source')
        claim=self.store.create_assertion(self.owner,self.scope,body={'text':'First fictional version'},source_id=source['source_id'],source_revision=1,operation_id='history-claim')['assertion_id'];api=KnowledgeReview(self.store)
        evidence=[{'source_id':source['source_id'],'source_revision':1}]
        api.assess(self.owner,self.scope,claim,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.8,evidence=evidence,reason='First reviewed',operation_id='history-review1')
        self.store.revise_assertion(self.owner,self.scope,claim,body={'text':'Second fictional version'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Correction',operation_id='history-revise')
        api.assess(self.owner,self.scope,claim,assertion_revision=2,expected_review_revision=1,status='rejected',confidence=.2,evidence=evidence,reason='Second rejected',operation_id='history-review2')
        token,csrf=self.login();before=self.store.db.total_changes
        def call(name,args):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
        status,body,_=call('knowledge_detail',{'assertion_id':claim,'assertion_revision':1})
        self.assertEqual(status,200);old=json.loads(body)['result']['review']
        self.assertEqual(old['confidence'],.8);self.assertEqual(old['selected_review_revision'],1);self.assertEqual(old['review_revision'],2)
        status,body,_=call('knowledge_review_get',{'assertion_id':claim})
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['status'],'rejected')
        self.assertEqual(self.store.db.total_changes,before)

    def test_authenticated_reopen_restores_pending_without_removing_original_decision(self):
        from seraph_platform.extraction import Extraction
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        from test_extraction import FixtureLanguage
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='reopen-web',content='Fictional preserved evidence.',operation_id='reopen-web-source')
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic metadata',operation_id='reopen-model')
        transport=FixtureLanguage();transport.mode='unknown-entity';api=Extraction(self.store,transport=transport)
        job=api.enqueue(self.owner,self.scope,source_id=source['source_id'],source_revision=1,model_revision=1);api.run_one(self.owner,self.scope)
        plan=api.review_preview(self.owner,self.scope,job_id=job['id'],ordinal=0,action='dismiss')
        api.review_resolve(self.owner,self.scope,job_id=job['id'],ordinal=0,action='dismiss',preview_digest=plan['preview_digest'],reason='Initial synthetic decision',operation_id='initial-decision')
        token,csrf=self.login()
        def call(name,args):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
        status,body,_=call('extraction_review_reopen_preview',{'job_id':job['id'],'ordinal':0})
        self.assertEqual(status,200);plan=json.loads(body)['result']
        args={'job_id':job['id'],'ordinal':0,'preview_digest':plan['preview_digest'],'reason':'Correct mistaken dismissal','operation_id':'web-reopen'}
        self.assertEqual(call('extraction_review_reopen',args)[0],400)
        args['confirm_reopen']=True;status,body,_=call('extraction_review_reopen',args)
        self.assertEqual(status,200);self.assertTrue(json.loads(body)['result']['resolution_reopened'])
        self.assertEqual(json.loads(call('extraction_review_reopen',args)[1]),json.loads(body))
        state=api.review_resolutions(self.owner,self.scope,job_id=job['id'])
        self.assertEqual([r['action'] for r in state['history']],['dismiss','reopen']);self.assertEqual(state['items'],[])
        status,body,_=call('extraction_review_resolutions',{'job_id':job['id'],'history_limit':1})
        self.assertEqual(status,200);page=json.loads(body)['result'];self.assertTrue(page['history_has_more'])
        status,body,_=call('extraction_review_resolutions',{'job_id':job['id'],'history_limit':1,'history_after':page['history_next_after']})
        self.assertEqual(status,200);page=json.loads(body)['result'];self.assertEqual(page['history'][0]['revision'],2);self.assertEqual(page['items'],[])
        self.assertEqual(api.list(self.owner,self.scope,pending_review=True)['items'][0]['pending_review_count'],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)

    def test_authenticated_extraction_link_reuses_existing_target_without_acceptance(self):
        from seraph_platform.extraction import Extraction
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        from test_extraction import FixtureLanguage
        old='Fictional service uses storage on the primary host.';quote='Fictional service uses storage on the primary hosts.'
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='link-web',content=quote,operation_id='link-web-source')
        self.store.create_assertion(self.owner,self.scope,body={'text':old},source_id=source['source_id'],source_revision=1,operation_id='link-near')
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic model',operation_id='link-model')
        extraction=Extraction(self.store,transport=FixtureLanguage());job=extraction.enqueue(self.owner,self.scope,source_id=source['source_id'],source_revision=1,model_revision=1);extraction.run_one(self.owner,self.scope)
        alternate=self.store.record_source(self.owner,self.scope,system='fixture',external_id='link-alternate',content=quote,operation_id='link-alternate')
        target=self.store.create_assertion(self.owner,self.scope,body={'text':quote},source_id=alternate['source_id'],source_revision=1,operation_id='link-target')
        count=self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0];token,csrf=self.login()
        def call(name,args):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
        status,body,_=call('extraction_review_preview',{'job_id':job['id'],'ordinal':0,'action':'link_existing','assertion_id':target['assertion_id']})
        self.assertEqual(status,200);plan=json.loads(body)['result'];self.assertEqual(plan['blockers'],[])
        status,body,_=call('extraction_review_resolve',{'job_id':job['id'],'ordinal':0,'action':'link_existing','assertion_id':target['assertion_id'],'preview_digest':plan['preview_digest'],'reason':'Reviewed exact identity','operation_id':'link-web-resolve'})
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['linked_assertion'],target)
        self.assertEqual(len(self.store.get_assertion(self.owner,self.scope,target['assertion_id'])['evidence']),2)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],count)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)

    def test_authenticated_extraction_dismissal_preserves_report_and_updates_pending_list(self):
        from seraph_platform.extraction import Extraction
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        from test_extraction import FixtureLanguage
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='held-web',content='Fictional preserved evidence.',operation_id='held-web-source')
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic model metadata',operation_id='held-model')
        transport=FixtureLanguage();transport.mode='unknown-entity';extraction=Extraction(self.store,transport=transport)
        job=extraction.enqueue(self.owner,self.scope,source_id=source['source_id'],source_revision=1,model_revision=1);extraction.run_one(self.owner,self.scope)
        original=extraction.get(self.owner,self.scope,job['id']);token,csrf=self.login()
        def call(name,args,**headers):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,**headers)
        status,body,_=call('extraction_review_preview',{'job_id':job['id'],'ordinal':0,'action':'dismiss'},csrf=csrf)
        self.assertEqual(status,200);plan=json.loads(body)['result']
        args={'job_id':job['id'],'ordinal':0,'action':'dismiss','preview_digest':plan['preview_digest'],'reason':'Explicit synthetic decision','operation_id':'held-web-resolve'}
        self.assertEqual(call('extraction_review_resolve',args)[0],403)
        status,body,_=call('extraction_review_resolve',args,csrf=csrf);self.assertEqual(status,200);saved=body
        self.assertEqual(json.loads(call('extraction_review_resolve',args,csrf=csrf)[1]),json.loads(saved))
        status,body,_=call('extraction_list',{'needs_review':True,'pending_review':True},csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['items'],[])
        self.assertEqual(extraction.get(self.owner,self.scope,job['id']),original)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)

    def setUp(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/web-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=scratch);self.root=Path(self.tmp.name)
        self.store=PlatformStore(self.root/'knowledge.db');self.owner=Session(self.store.bootstrap('Test','Owner')['principal_id'])
        self.scope=self.store.create_scope(self.owner,'Allowed');self.other=self.store.create_scope(self.owner,'Other')
        self.accounts=WebAccounts(self.root/'accounts.db');self.password=secrets.token_urlsafe(24)
        self.accounts.create('admin',self.password,principal_id=self.owner.principal_id,scope_ids=[self.scope])
        self.service=ToolService(self.store,[]);self.server=website(self.service,self.accounts,origin='https://seraph.example')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.thread.join();self.server.server_close();self.accounts.close();self.store.close();self.tmp.cleanup()
    def request(self,path,body=None,*,token=None,csrf=None,origin='https://seraph.example',host='seraph.example'):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        headers={'Host':host}
        if token:headers['Cookie']=COOKIE+'='+token
        if csrf:headers['X-CSRF-Token']=csrf
        if body is not None:
            headers.update({'Content-Type':'application/json','Origin':origin})
        connection.request('GET' if body is None else 'POST',path,body=None if body is None else json.dumps(body),headers=headers)
        response=connection.getresponse();data=response.read();status=response.status;response_headers=dict(response.getheaders());connection.close()
        return status,data,response_headers
    def login(self):
        status,_,headers=self.request('/auth/login',{'username':'admin','password':self.password});self.assertEqual(status,200)
        cookie=headers['Set-Cookie'];self.assertIn('Secure',cookie);self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=Strict',cookie)
        token=cookie.split(';')[0].split('=',1)[1];status,body,_=self.request('/api/session',token=token);self.assertEqual(status,200)
        return token,json.loads(body)['csrf']
    def test_observation_recording_requires_csrf_and_scope_then_counts_real_queries(self):
        token,csrf=self.login()
        args=dict(scope_id=self.scope,kind='online',samples=[{'query':'SYNTHETIC_UNMATCHED_QUERY'}],
                  layer='L2',k=2,operation_id='web-observation')
        endpoint='/api/observability/record'
        self.assertEqual(self.request(endpoint,args)[0],401)
        self.assertEqual(self.request(endpoint,args,token=token)[0],403)
        self.assertEqual(self.request(endpoint,{**args,'scope_id':self.other},token=token,csrf=csrf)[0],401)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM recall_observation_runs').fetchone()[0],0)
        status,raw,_=self.request(endpoint,args,token=token,csrf=csrf)
        self.assertEqual(status,200);run=json.loads(raw)
        status,raw,_=self.request(endpoint,args,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(raw),run)
        vote=dict(scope_id=self.scope,run_id=run['run_id'],useful=False,operation_id='web-vote')
        self.assertEqual(self.request('/api/observability/feedback',vote,token=token)[0],403)
        self.assertEqual(self.request('/api/observability/feedback',vote,token=token,csrf=csrf)[0],200)
        status,raw,_=self.request('/api/observability?scope='+self.scope,token=token)
        self.assertEqual(status,200);data=json.loads(raw)['recall_observations']['online']
        self.assertEqual(data['queries'],1);self.assertEqual(data['zero_result_rate']['value'],1)
        self.assertEqual(data['useful_feedback_rate']['value'],0)
        self.assertNotIn('SYNTHETIC_UNMATCHED_QUERY',raw.decode())
        self.assertEqual(self.request('/recall-observations-ui.mjs')[0],200)

    def test_observability_http_scope_and_empty_period(self):
        from seraph_platform.cache import MemoryCache
        MemoryCache(self.store).create(self.owner,self.scope,name='fixture/OBS.md',content='synthetic content',
            auto_compress=False,operation_id='obs-cache')
        token,_=self.login()
        self.assertEqual(self.request('/api/observability?scope='+self.scope)[0],401)
        status,body,_=self.request('/api/observability?scope='+self.scope,token=token)
        self.assertEqual(status,200)
        result=json.loads(body)
        self.assertEqual(result['summary']['source_change_events'],1)
        self.assertEqual(result['graph_changes']['snapshots']['end']['layers']['L2']['edge_count'],0)
        self.assertIsNone(result['graph_changes']['difference'])
        asset_status,asset,headers=self.request('/observability-graph-ui.mjs')
        self.assertEqual(asset_status,200)
        self.assertIn(b'renderGraphChanges',asset)
        self.assertIn('javascript',headers['Content-Type'])
        self.assertNotIn('synthetic content',body.decode())
        self.assertEqual(self.request('/api/observability?scope='+self.other,token=token)[0],401)
        status,body,_=self.request('/api/observability?scope='+self.scope+'&start=9999999999',token=token)
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)['summary']['source_change_events'],0)
        self.assertEqual(self.request('/api/observability?scope='+self.scope+'&start=bogus',token=token)[0],400)

    def test_authenticated_withdrawal_preview_and_apply(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='withdrawal',content='Fictional evidence',operation_id='withdrawal-source')
        claim=self.store.create_assertion(self.owner,self.scope,body={'text':'Fictional knowledge'},source_id=source['source_id'],source_revision=1,operation_id='withdrawal-claim')['assertion_id']
        token,csrf=self.login()
        def call(name,args,**headers):
            return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,**headers)
        status,body,_=call('knowledge_withdraw_preview',{'assertion_id':claim},csrf=csrf)
        self.assertEqual(status,200);plan=json.loads(body)['result']
        args=dict(assertion_id=claim,expected_assertion_revision=1,expected_acceptance_revision=0,plan_digest=plan['plan_digest'],reason='Fictional reviewed withdrawal',operation_id='withdrawal-web')
        self.assertEqual(call('knowledge_withdraw_apply',args)[0],403)
        status,body,_=call('knowledge_withdraw_apply',args,csrf=csrf)
        self.assertEqual(status,200);result=json.loads(body)['result'];self.assertTrue(result['current_state_is_retracted'])
        self.assertEqual(plan['schema'],'seraph.knowledge-withdrawal/1');self.assertEqual(plan['assertion_id'],claim)
        self.assertFalse(plan['network_request_made']);self.assertFalse(plan['physical_deletion_performed']);self.assertTrue(plan['source_and_history_preserved'])
        self.assertEqual(result['receipt']['acceptance'],dict(assertion_id=claim,accepted_revision=plan['target_assertion_revision'],acceptance_revision=plan['acceptance_revision']+1,status='retracted'))
        self.assertEqual(result['current']['assertion_id'],claim);self.assertEqual(result['current']['acceptance_status'],'retracted')
        replay_status,replay_body,_=call('knowledge_withdraw_apply',args,csrf=csrf)
        self.assertEqual(replay_status,200);self.assertEqual(json.loads(replay_body)['result'],result)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,claim)['body']['text'],'Fictional knowledge')
    def test_authenticated_forgetting_review_accepts_original_object_only(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='review',content='Fictional evidence',operation_id='review-source')
        token,csrf=self.login()
        def call(name,args):
            status,body,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            return status,json.loads(body)
        before=self.store.db.total_changes
        status,body=call('source_forgetting_plan_preview',{'source_id':source['source_id']})
        self.assertEqual(status,200);review=body['result']
        status,body=call('source_forgetting_plan_check',{'review':review})
        self.assertEqual(status,200);self.assertTrue(body['result']['matches_current_metadata'])
        self.assertFalse(body['result']['deletion_authorized'])
        changed=dict(review,expires_at=review['expires_at']+300)
        self.assertEqual(call('source_forgetting_plan_check',{'review':changed})[0],400)
        self.assertEqual(self.store.db.total_changes,before)
    def test_authenticated_record_cancel_and_original_receipt_replay(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='intent',content='Fictional intent evidence',operation_id='intent-source')
        token,csrf=self.login()
        def call(name,args):
            status,body,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            self.assertEqual(status,200);return json.loads(body)['result']
        review=call('source_forgetting_plan_preview',{'source_id':source['source_id']})
        args={'review':review,'reason':'Fictional intent only','operation_id':'record-intent','confirm_record_only':True}
        recorded=call('forgetting_request_record',args);key=recorded['receipt']['request_id']
        self.assertFalse(recorded['current']['deletion_authorized'])
        cancelled=call('forgetting_request_cancel',{'request_id':key,'expected_revision':1,'reason':'Cancel fictional intent','operation_id':'cancel-intent'})
        self.assertEqual(cancelled['current']['state'],'cancelled')
        replay=call('forgetting_request_record',args)
        self.assertEqual(replay['receipt'],recorded['receipt']);self.assertEqual(replay['current']['state'],'cancelled')
        self.assertEqual(call('forgetting_request_list',{})['items'][0]['request_id'],key)
        self.assertEqual(self.store.get_source(self.owner,self.scope,source['source_id'],1)['content'],'Fictional intent evidence')
    def test_authenticated_explicit_local_stop_and_replay(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='stop',content='Fictional stop evidence',operation_id='stop-source')
        token,csrf=self.login()
        def call(name,args):
            status,body,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            return status,json.loads(body)
        status,body=call('source_forgetting_plan_preview',{'source_id':source['source_id']});self.assertEqual(status,200);review=body['result']
        status,body=call('forgetting_request_record',{'review':review,'reason':'Fictional intent','operation_id':'intent','confirm_record_only':True});self.assertEqual(status,200);key=body['result']['receipt']['request_id']
        args={'request_id':key,'expected_revision':1,'review':review,'reason':'Fictional local stop','operation_id':'local-stop','confirm_local_stop':False}
        self.assertEqual(call('forgetting_local_stop_apply',args)[0],400)
        args['confirm_local_stop']=True;status,body=call('forgetting_local_stop_apply',args);self.assertEqual(status,200)
        self.assertTrue(body['result']['current']['local_source_use_blocked']);self.assertFalse(body['result']['receipt']['physical_deletion_performed'])
        status,replay=call('forgetting_local_stop_apply',args);self.assertEqual(status,200);self.assertEqual(replay['result'],body['result'])
        self.assertEqual(call('source_get',{'source_id':source['source_id'],'source_revision':1})[0],400)
    def test_authenticated_frozen_journal_review_and_identical_replay(self):
        from seraph_platform.maintenance import ScopeMaintenance
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='journal',content='Fictional journal evidence',operation_id='journal-source')
        token,csrf=self.login()
        def call(name,args):
            status,body,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            self.assertEqual(status,200);return json.loads(body)['result']
        review=call('source_forgetting_plan_preview',{'source_id':source['source_id']})
        request=call('forgetting_request_record',{'review':review,'reason':'Fictional intent','operation_id':'intent','confirm_record_only':True})
        key=request['receipt']['request_id']
        call('forgetting_local_stop_apply',{'request_id':key,'expected_revision':1,'review':review,'reason':'Fictional local stop','operation_id':'stop','confirm_local_stop':True})
        exported=call('forgetting_stop_journal_export',{'request_id':key})
        args={'journal':exported['journal'],'expected_journal_digest':exported['journal_digest']}
        self.assertFalse(call('forgetting_stop_replay_preview',args)['ready'])
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=True,expected_revision=0,reason='Fictional replay barrier',operation_id='freeze')
        review=call('forgetting_stop_replay_preview',args);self.assertTrue(review['ready'])
        replay=call('forgetting_stop_replay_apply',dict(args,review=review,reason='Verify existing fictional stop',operation_id='replay',confirm_local_replay=True))
        self.assertTrue(replay['receipt']['already_present']);self.assertTrue(replay['current_scope_frozen'])
        self.assertEqual(replay['receipt']['replay_actor_id'],self.owner.principal_id)
    def test_armed_recovery_keeps_scope_metadata_visible_and_blocks_content_until_unfreeze(self):
        from seraph_platform.maintenance import ScopeMaintenance
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='gate',content='Fictional recovery content',operation_id='gate-source')
        token,csrf=self.login()
        def call(name,args):
            status,body,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            return status,json.loads(body)
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=True,expected_revision=0,reason='Fictional recovery',operation_id='freeze')
        status,body=call('forgetting_stop_catalog_export',{});self.assertEqual(status,200);exported=body['result']
        status,body=call('forgetting_recovery_arm',{'catalog':exported['catalog'],'expected_catalog_digest':exported['catalog_digest'],'reason':'Require complete fictional catalog','operation_id':'arm','confirm_read_barrier':True});self.assertEqual(status,200)
        self.assertTrue(body['result']['current']['ordinary_reads_blocked'])
        self.assertEqual(call('source_get',{'source_id':source['source_id'],'source_revision':1})[0],400)
        status,body,_=self.request('/api/scopes',token=token);self.assertEqual(status,200)
        self.assertTrue(json.loads(body)['items'][0]['recovery_required'])
        status,body=call('scope_maintenance_get',{});self.assertEqual(status,200);self.assertTrue(body['result']['frozen'])
        before=self.store.db.total_changes
        status,body=call('forgetting_recovery_status',{});self.assertEqual(status,200)
        self.assertEqual(body['result']['state'],'armed');self.assertTrue(body['result']['current_check']['ready_for_local_unfreeze'])
        self.assertEqual(self.store.db.total_changes,before);self.assertNotIn('Fictional recovery content',json.dumps(body))
        status,body=call('scope_maintenance_configure',{'frozen':False,'expected_revision':1,'reason':'Pinned empty catalog verified','operation_id':'unfreeze'});self.assertEqual(status,200);self.assertFalse(body['result']['frozen'])
        self.assertEqual(call('source_get',{'source_id':source['source_id'],'source_revision':1})[0],200)
    def test_anonymous_assets_do_not_include_knowledge(self):
        status,body,headers=self.request('/');self.assertEqual(status,200);self.assertIn(b'login-form',body)
        self.assertEqual(headers['Cache-Control'],'no-store');self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])
        status,body,headers=self.request('/entity-name-aliases.mjs');self.assertEqual(status,200)
        self.assertIn(b'prepareEntityNameAliases',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/adjustment-settings.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderAdjustmentSettings',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/knowledge-lock-session.mjs');self.assertEqual(status,200)
        self.assertIn(b'prepareKnowledgeLock',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/adjustment-tasks-ui.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderAdjustmentTasks',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/adjustment-stages-ui.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderAdjustmentStages',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/composite-history-ui.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderCompositeHistory',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/knowledge-history-ui.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderKnowledgeHistory',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/entity-change-history-ui.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderEntityChangeHistory',body);self.assertIn('javascript',headers['Content-Type'])
        status,body,headers=self.request('/adjustment-scans-ui.mjs');self.assertEqual(status,200)
        self.assertIn(b'renderAdjustmentScans',body);self.assertIn('javascript',headers['Content-Type'])
        for path in ('/api/session','/api/scopes','/api/tools','/api/overview','/api/entities?scope='+self.scope):self.assertEqual(self.request(path)[0],401)
    def test_authenticated_hybrid_search_requires_csrf_and_explicit_semantic_request(self):
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.vectors import VectorIndex
        from test_vector_index import FixtureTransport
        from test_model_transport import configuration
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic embedding metadata',operation_id='web-hybrid-model')
        model=FixtureTransport();self.service.vectors.transport=model;index=VectorIndex(self.store,transport=model)
        for word in ('dog','cat'):
            source=self.store.record_source(self.owner,self.scope,system='fixture',external_id=word,content=word+' companion',operation_id='web-hybrid-source-'+word)
            fact=self.store.create_assertion(self.owner,self.scope,body={'text':word+' companion'},source_id=source['source_id'],source_revision=1,operation_id='web-hybrid-fact-'+word)['assertion_id']
            self.store.accept(self.owner,self.scope,fact,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted companion',operation_id='web-hybrid-accept-'+word)
            if word=='dog':index.build(self.owner,self.scope,fact,expected_assertion_revision=1,expected_model_revision=1,operation_id='web-hybrid-vector')
        token,csrf=self.login();before=self.store.db.total_changes;calls=model.calls
        payload={'name':'memory_hybrid_search','arguments':{'scope_id':self.scope,'query':'puppy','layer':'L3','use_semantic':True}}
        self.assertEqual(self.request('/api/call',payload)[0],401);self.assertEqual(self.request('/api/call',payload,token=token)[0],403);self.assertEqual(model.calls,calls)
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,200);result=json.loads(body)['result']
        self.assertEqual(result['scope_id'],self.scope);self.assertTrue(result['model_called']);self.assertEqual(result['unindexed'],1);self.assertEqual(result['lexical_total'],0);self.assertEqual(model.calls,calls+1)
        payload['arguments']['use_semantic']=False
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,200);self.assertFalse(json.loads(body)['result']['model_called']);self.assertEqual(model.calls,calls+1)
        self.assertEqual(self.store.db.total_changes,before)

    def test_authenticated_link_correction_holds_exact_knowledge_and_preserves_evidence(self):
        from seraph_platform.extraction import Extraction
        from seraph_platform.models import ModelConfiguration
        from test_extraction import FixtureLanguage
        from test_model_transport import configuration
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic model metadata',operation_id='link-correction-model')
        original=self.store.record_source(self.owner,self.scope,system='fixture',external_id='link-old',content='Fictional service uses storage on the primary host.',operation_id='link-old-source')
        self.store.create_assertion(self.owner,self.scope,body={'text':'Fictional service uses storage on the primary host.'},source_id=original['source_id'],source_revision=1,operation_id='link-old-fact')
        quote='Fictional service uses storage on the primary hosts.'
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='link-new',content=quote,operation_id='link-new-source')
        api=Extraction(self.store,transport=FixtureLanguage());job=api.enqueue(self.owner,self.scope,source_id=source['source_id'],source_revision=1,model_revision=1);api.run_one(self.owner,self.scope)
        target=self.store.create_assertion(self.owner,self.scope,body={'text':quote},source_id=original['source_id'],source_revision=1,operation_id='link-new-target')['assertion_id']
        plan=api.review_preview(self.owner,self.scope,job_id=job['id'],ordinal=0,action='link_existing',assertion_id=target)
        api.review_resolve(self.owner,self.scope,job_id=job['id'],ordinal=0,action='link_existing',assertion_id=target,preview_digest=plan['preview_digest'],reason='Synthetic original link',operation_id='link-original-decision')
        self.store.accept(self.owner,self.scope,target,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted target',operation_id='link-original-accept')
        token,csrf=self.login()
        def call(name,args):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
        status,body,_=call('extraction_link_correction_preview',{'job_id':job['id'],'ordinal':0});self.assertEqual(status,200);plan=json.loads(body)['result'];self.assertEqual(plan['blockers'],[])
        args={'job_id':job['id'],'ordinal':0,'preview_digest':plan['preview_digest'],'reason':'Synthetic mistaken association','operation_id':'web-link-correction','confirm_pause':True}
        payload={'name':'extraction_link_correction','arguments':{'scope_id':self.scope,**args}}
        self.assertEqual(self.request('/api/call',payload)[0],401);self.assertEqual(self.request('/api/call',payload,token=token)[0],403)
        status,body,_=call('extraction_link_correction',args);self.assertEqual(status,200);result=json.loads(body)['result'];self.assertTrue(result['knowledge_paused']);self.assertFalse(result['linked_evidence_removed'])
        status,replayed,_=call('extraction_link_correction',args);self.assertEqual(status,200);self.assertEqual(json.loads(replayed)['result'],result)
        self.assertEqual(len(self.store.get_assertion(self.owner,self.scope,target)['evidence']),2)
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(target,)).fetchone()[0],'disputed')

    def test_authenticated_private_resident_policy_cookie_csrf_replay_and_disable(self):
        token,csrf=self.login()
        def call(name,args):return self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
        before=self.store.db.total_changes;status,body,_=call('resident_policy_get',{})
        self.assertEqual(status,200);self.assertFalse(json.loads(body)['result']['values']['enabled']);self.assertEqual(self.store.db.total_changes,before)
        args={'values':{'enabled':True,'min_interval_seconds':300},'expected_revision':0,'reason':'Synthetic saved preference','operation_id':'web-policy-enable'}
        payload={'name':'resident_policy_configure','arguments':{'scope_id':self.scope,**args}}
        self.assertEqual(self.request('/api/call',payload)[0],401);self.assertEqual(self.request('/api/call',payload,token=token)[0],403)
        status,body,_=call('resident_policy_configure',args);self.assertEqual(status,200);receipt=json.loads(body)['result'];self.assertTrue(receipt['policy_recorded']);self.assertFalse(receipt['model_called'])
        status,body,_=call('resident_policy_configure',{**args,'values':{'enabled':False,'min_interval_seconds':600},'expected_revision':1,'operation_id':'web-policy-disable'});self.assertEqual(status,200)
        status,body,_=call('resident_policy_configure',args);self.assertEqual(status,200);self.assertEqual(json.loads(body)['result'],receipt)
        status,body,_=call('resident_policy_get',{});self.assertEqual(json.loads(body)['result']['revision'],2);self.assertFalse(json.loads(body)['result']['values']['enabled'])
        status,body,_=call('resident_policy_get',{'policy_revision':1});self.assertEqual(status,200);self.assertTrue(json.loads(body)['result']['values']['enabled'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],0)

    def test_authenticated_resident_generation_enqueues_once_and_reads_private_result(self):
        from seraph_platform.context_pins import ContextPins
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.resident_summary import ResidentSummary
        from test_resident_summary import FakeModel
        from test_model_transport import configuration
        content='memory stable knowledge'
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='resident-web',content=content,operation_id='resident-web-source')
        claim=self.store.create_assertion(self.owner,self.scope,body={'text':content},source_id=source['source_id'],source_revision=1,operation_id='resident-web-fact')['assertion_id']
        self.store.accept(self.owner,self.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='resident-web-accept')
        ContextPins(self.store).set(self.owner,self.scope,references=[{'assertion_id':claim,'assertion_revision':1,'acceptance_revision':1}],expected_revision=0,reason='Synthetic fixed choice',operation_id='resident-web-pins')
        ModelConfiguration(self.store).configure(self.owner,self.scope,values=configuration(),expected_revision=0,reason='Synthetic model metadata only',operation_id='resident-web-model')
        token,csrf=self.login()
        payload={'name':'resident_summary_enqueue','arguments':{'scope_id':self.scope,'expected_pin_revision':1,'expected_model_revision':1,'target_chars':64,'skill_id':'memory.compress','skill_revision':0,'operation_id':'resident-web-enqueue'}}
        self.assertEqual(self.request('/api/call',payload)[0],401)
        self.assertEqual(self.request('/api/call',payload,token=token)[0],403)
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,200)
        receipt=json.loads(body)['result'];self.assertEqual(receipt['state'],'queued');self.assertFalse(receipt['model_called'])
        status,replay,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,200);self.assertEqual(json.loads(replay)['result'],receipt)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
        model=FakeModel();self.assertEqual(ResidentSummary(self.store,transport=model).run_one(self.owner,self.scope)['state'],'succeeded')
        before=self.store.db.total_changes
        get={'name':'resident_summary_get','arguments':{'scope_id':self.scope}}
        status,body,_=self.request('/api/call',get,token=token,csrf=csrf);self.assertEqual(status,200)
        ready=json.loads(body)['result'];self.assertEqual(ready['state'],'ready');self.assertEqual(ready['content'],'stable')
        self.assertEqual(ready['job_id'],receipt['job_id']);self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(model.calls,1)

    def test_authenticated_fixed_selection_management_and_live_inspection(self):
        source=self.store.record_source(self.owner,self.scope,system='fixture',external_id='web-fixed',content='Synthetic accepted fixed text',operation_id='web-fixed-source')
        claim=self.store.create_assertion(self.owner,self.scope,body={'text':'Synthetic accepted fixed text'},source_id=source['source_id'],source_revision=1,operation_id='web-fixed-claim')['assertion_id']
        self.store.accept(self.owner,self.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='web-fixed-accept')
        token,csrf=self.login()
        payload={'name':'context_pins_set','arguments':{'scope_id':self.scope,'references':[{'assertion_id':claim,'assertion_revision':1,'acceptance_revision':1}],'expected_revision':0,'reason':'Synthetic fixed choice','operation_id':'web-fixed-selection'}}
        self.assertEqual(self.request('/api/call',payload)[0],401)
        self.assertEqual(self.request('/api/call',payload,token=token)[0],403)
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['revision'],1)
        inspect={'name':'context_pins_inspect','arguments':{'scope_id':self.scope}}
        before=self.store.db.total_changes
        status,body,_=self.request('/api/call',inspect,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['items'][0]['text'],'Synthetic accepted fixed text')
        self.assertEqual(self.store.db.total_changes,before)
        self.store.accept(self.owner,self.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=1,status='disputed',reason='Synthetic changed acceptance',operation_id='web-fixed-dispute')
        status,body,_=self.request('/api/call',inspect,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['items'],[])
        self.assertNotIn(b'Synthetic accepted fixed text',body)

    def test_authenticated_context_preview_uses_current_versions_without_writes(self):
        from seraph_platform.cache import MemoryCache
        cache=MemoryCache(self.store).create(self.owner,self.scope,name='memory/CONTEXT.md',content='Synthetic working context',auto_compress=False,operation_id='context-preview')
        token,csrf=self.login();before=self.store.db.total_changes
        payload={'name':'memory_context_build','arguments':{'scope_id':self.scope,'task':'Synthetic',
            'cache_ids':[cache['cache_id']],'budget_chars':8000,'include_l2':False}}
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf)
        self.assertEqual(status,200);result=json.loads(body)['result']
        self.assertEqual(result['items'][0]['ref']['revision'],1)
        self.assertEqual(result['items'][0]['content'],'Synthetic working context')
        self.assertFalse(result['agent_load_confirmed']);self.assertFalse(result['host_files_changed'])
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.request('/api/call',payload,token=token)[0],403)
        self.assertEqual(self.request('/api/call',payload)[0],401)

    def test_l1_processing_assets_and_authenticated_full_workbench(self):
        for path in ('/evidence-propagation-ui.mjs','/hybrid-search-ui.mjs','/link-correction-ui.mjs','/resident-policy-ui.mjs','/resident-ui.mjs','/pins-ui.mjs','/context-ui.mjs','/extraction-ui.mjs','/historical-review-ui.mjs','/verification-ui.mjs','/predicate-settings.mjs','/recovery-ui.mjs','/knowledge-withdrawal.mjs','/knowledge-ui.mjs','/knowledge-admission-ui.mjs','/entity-merge-ui.mjs','/endpoint-review-selection-ui.mjs','/split-endpoint-review-ui.mjs','/quarantine-ui.mjs','/plugins-ui.mjs','/profiles-ui.mjs','/settings-ui.mjs','/processing-ui.mjs','/app.js'):
            status,body,_=self.request(path);self.assertEqual(status,200);self.assertNotIn(b'fictional-cache-content',body)
        from seraph_platform.cache import MemoryCache
        created=MemoryCache(self.store).create(self.owner,self.scope,name='memory/FICTIONAL.md',content='fictional-cache-content',auto_compress=False,operation_id='web-fixture')
        token,csrf=self.login()
        payload={'name':'cache_workbench_get','arguments':{'scope_id':self.scope,'cache_id':created['cache_id']}}
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['cache']['content'],'fictional-cache-content')
        self.assertEqual(self.request('/api/call',payload,token=token)[0],403)

    def test_login_overview_scope_and_logout(self):
        token,csrf=self.login();status,body,_=self.request('/api/overview',token=token)
        self.assertEqual(status,200);self.assertEqual([r['id'] for r in json.loads(body)['scopes']],[self.scope])
        self.assertEqual(self.request('/api/entities?scope='+self.other,token=token)[0],401)
        self.assertEqual(self.request('/auth/logout',{},token=token,csrf=csrf)[0],200)
        self.assertEqual(self.request('/api/session',token=token)[0],401)
    def test_scope_names_respect_account_ceiling_and_never_create_scopes(self):
        token,_=self.login();before=self.store.db.execute('SELECT count(*) FROM scopes').fetchone()[0]
        status,body,_=self.request('/api/scopes?scope='+self.other,token=token)
        self.assertEqual(status,200);self.assertEqual(json.loads(body),{'username':'admin','items':[{'id':self.scope,'name':'Allowed'}]})
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM scopes').fetchone()[0],before)
        self.assertEqual(self.request('/scope-session.mjs')[0],200)
    def test_scope_listing_checks_live_core_grants_and_remains_available_when_frozen(self):
        from seraph_platform.maintenance import ScopeMaintenance
        principal=self.store.provision_principal(self.owner,'Scoped reader')
        self.store.set_grants(self.owner,principal,self.scope,['read'])
        self.accounts.create('reader','fictional-reader-password',principal_id=principal,scope_ids=[self.scope,self.other])
        cookie=self.accounts.login('reader','fictional-reader-password')
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=True,expected_revision=0,reason='Read-only scope fixture',operation_id='freeze-list')
        status,body,_=self.request('/api/scopes',token=cookie);self.assertEqual(status,200)
        self.assertEqual(json.loads(body)['items'],[{'id':self.scope,'name':'Allowed'}])
        self.store.set_grants(self.owner,principal,self.scope,[])
        self.assertEqual(json.loads(self.request('/api/scopes',token=cookie)[1])['items'],[])
    def test_two_authorized_spaces_keep_l1_reads_and_edits_separate(self):
        from seraph_platform.cache import MemoryCache
        caches=MemoryCache(self.store)
        a=caches.create(self.owner,self.scope,name='fixture-a.md',content='Space A only',auto_compress=False,operation_id='scope-a-cache')
        b=caches.create(self.owner,self.other,name='fixture-b.md',content='Space B only',auto_compress=False,operation_id='scope-b-cache')
        self.accounts.create('wide','fictional-wide-password',principal_id=self.owner.principal_id,scope_ids=[self.scope,self.other])
        token=self.accounts.login('wide','fictional-wide-password');csrf=self.accounts.session(token)['csrf']
        listed=json.loads(self.request('/api/scopes',token=token)[1])['items'];self.assertEqual({v['id'] for v in listed},{self.scope,self.other})
        for scope,cache,expected in ((self.scope,a,'Space A only'),(self.other,b,'Space B only')):
            payload={'name':'cache_workbench_get','arguments':{'scope_id':scope,'cache_id':cache['cache_id']}}
            status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,200)
            self.assertEqual(json.loads(body)['result']['cache']['content'],expected)
        payload={'name':'cache_workbench_get','arguments':{'scope_id':self.other,'cache_id':a['cache_id']}}
        self.assertNotEqual(self.request('/api/call',payload,token=token,csrf=csrf)[0],200)
        head=caches.get(self.owner,self.other,b['cache_id'])
        values={'scope_id':self.other,'cache_id':b['cache_id'],'content':'Only B changed','expected_revision':head['revision'],'reason':'Scoped HTTP fixture','operation_id':'scope-b-edit',**{key:head[key] for key in ('capacity_chars','auto_compress','compress_at','compression_mode')}}
        status,_,_=self.request('/api/call',{'name':'cache_workbench_edit','arguments':values},token=token,csrf=csrf)
        self.assertEqual(status,200)
        self.assertEqual(caches.get(self.owner,self.other,b['cache_id'])['content'],'Only B changed')
        self.assertEqual(caches.get(self.owner,self.scope,a['cache_id'])['content'],'Space A only')
        self.assertEqual(caches.get(self.owner,self.scope,a['cache_id'])['revision'],1)
    def test_csrf_origin_host_and_injected_identity(self):
        token,csrf=self.login()
        self.assertEqual(self.request('/auth/logout',{},token=token)[0],403)
        self.assertEqual(self.request('/auth/logout',{},token=token,csrf=csrf,origin='https://attacker.example')[0],401)
        self.assertEqual(self.request('/api/session',token=token,host='attacker.example')[0],401)
        payload={'name':'plugin_list','arguments':{'scope_id':self.scope,'principal_id':self.owner.principal_id}}
        self.assertEqual(self.request('/api/call',payload,token=token,csrf=csrf)[0],400)
        payload['arguments']={'scope_id':self.other}
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,400);self.assertEqual(json.loads(body)['error'],'NOT_FOUND')
    def test_real_tool_read_write_and_live_revocation(self):
        token,csrf=self.login();payload={'name':'plugin_list','arguments':{'scope_id':self.scope}}
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,200);self.assertEqual({item['manifest']['id'] for item in json.loads(body)['result']['items']},{'gateway','git','hermes','trilium'});self.assertFalse(next(item for item in json.loads(body)['result']['items'] if item['manifest']['id']=='git')['enabled'])
        self.accounts.reset_password('admin','another-fictional-password')
        self.assertEqual(self.request('/api/call',payload,token=token,csrf=csrf)[0],401)
    def test_password_change_revokes_sessions_and_requires_old_password(self):
        first,csrf=self.login();second,_=self.login()
        self.assertEqual(self.request('/auth/password',{'old_password':'wrong','new_password':'another-fictional-password'},token=first,csrf=csrf)[0],401)
        self.assertEqual(self.request('/auth/password',{'old_password':self.password,'new_password':'another-fictional-password'},token=first,csrf=csrf)[0],200)
        for token in (first,second):self.assertEqual(self.request('/api/session',token=token)[0],401)
    def test_no_public_signup_and_no_path_escape(self):
        self.assertEqual(self.request('/auth/signup',{'username':'attacker','password':self.password})[0],401)
        self.assertEqual(self.request('/../web_auth.py')[0],401)
        self.assertEqual(self.accounts.db.execute('SELECT count(*) FROM accounts').fetchone()[0],1)

    def test_disabled_oauth_status_requires_login_and_does_not_migrate_accounts(self):
        self.assertEqual(self.request('/api/oauth/status')[0],401)
        token,_=self.login();status,body,_=self.request('/api/oauth/status',token=token)
        self.assertEqual(status,200);self.assertEqual(json.loads(body),{'enabled':False})
        self.assertEqual(self.accounts.db.execute('PRAGMA user_version').fetchone()[0],1)
        self.assertEqual(self.accounts.db.execute("SELECT count(*) FROM sqlite_master WHERE name='oauth_clients'").fetchone()[0],0)
        status,_,headers=self.request('/oauth-management.mjs');self.assertEqual(status,200);self.assertTrue(headers['Content-Type'].startswith('text/javascript'))


    def test_nonmaintenance_recovery_details_are_denied_without_losing_web_login(self):
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.forgetting_catalog import ForgettingCatalog
        reader=self.store.provision_principal(self.owner,'Fictional reader')
        self.store.set_grants(self.owner,reader,self.scope,['read'])
        self.accounts.create('reader',self.password,principal_id=reader,scope_ids=[self.scope])
        token=self.accounts.login('reader',self.password);csrf=self.accounts.session(token)['csrf']
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=True,expected_revision=0,reason='Fictional recovery',operation_id='freeze')
        api=ForgettingCatalog(self.store);exported=api.export(self.owner,self.scope)
        api.arm(self.owner,self.scope,catalog=exported['catalog'],expected_catalog_digest=exported['catalog_digest'],reason='Private fictional recovery reason',operation_id='arm',confirm_read_barrier=True)
        before=self.store.db.total_changes
        status,body,_=self.request('/api/call',{'name':'forgetting_recovery_status','arguments':{'scope_id':self.scope}},token=token,csrf=csrf)
        self.assertIn(status,(400,403));self.assertIn(json.loads(body)['error'],('FORBIDDEN','NOT_FOUND'))
        self.assertNotIn(exported['catalog_digest'].encode(),body);self.assertNotIn(b'Private fictional',body)
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.request('/api/session',token=token)[0],200)
        status,body,_=self.request('/api/scopes',token=token);self.assertEqual(status,200)
        self.assertTrue(json.loads(body)['items'][0]['recovery_required'])


    def test_predicate_settings_authenticated_cas_history_and_readonly_denial(self):
        token,csrf=self.login()
        def call(name,args=None,identity=token,nonce=csrf):
            status,body,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**(args or {})}},token=identity,csrf=nonce)
            return status,json.loads(body)
        status,initial=call('predicate_policy_get');self.assertEqual(status,200);self.assertEqual(initial['result']['revision'],0)
        values={'predicates':{'runs_on':'single','depends_on':'multiple'}}
        args=dict(values=values,expected_revision=0,reason='Explicit settings review',operation_id='predicate-settings')
        status,saved=call('predicate_policy_configure',args);self.assertEqual(status,200);self.assertEqual(saved['result']['revision'],1)
        before=self.store.db.total_changes
        self.assertEqual(call('predicate_policy_configure',args),(200,saved));self.assertEqual(self.store.db.total_changes,before)
        status,stale=call('predicate_policy_configure',{**args,'values':{'predicates':{}},'operation_id':'stale-settings'})
        self.assertEqual(status,400);self.assertEqual(stale['error'],'REVISION_CONFLICT')
        self.assertEqual(call('predicate_policy_get')[1]['result']['values'],values)
        history=call('predicate_policy_history',{'limit':25})[1]['result'];self.assertEqual(len(history['items']),1);self.assertEqual(history['items'][0]['values'],values)
        reader=self.store.provision_principal(self.owner,'Settings reader');self.store.set_grants(self.owner,reader,self.scope,['read'])
        self.accounts.create('settings-reader',self.password,principal_id=reader,scope_ids=[self.scope])
        reader_token=self.accounts.login('settings-reader',self.password);reader_csrf=self.accounts.session(reader_token)['csrf']
        self.assertEqual(call('predicate_policy_get',identity=reader_token,nonce=reader_csrf)[0],200)
        before=self.store.db.total_changes
        status,denied=call('predicate_policy_configure',{**args,'expected_revision':1,'operation_id':'denied-settings'},reader_token,reader_csrf)
        self.assertEqual(status,403);self.assertEqual(denied['error'],'FORBIDDEN');self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0)



    def test_unlinked_graph_object_edit_and_layout_over_authenticated_http(self):
        orphan=self.store.create_entity(self.owner,self.scope,namespace='web-test',external_key='orphan',type_key='host',name='Unlinked web host',operation_id='web-orphan')['entity_id']
        private=self.store.create_scope(self.owner,'Private orphan scope')
        hidden=self.store.create_entity(self.owner,private,namespace='web-test',external_key='hidden',type_key='host',name='Hidden web host',operation_id='web-hidden')['entity_id']
        token,csrf=self.login()
        def call(name,arguments):
            status,body,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**arguments}},token=token,csrf=csrf)
            return status,json.loads(body)
        status,body=call('knowledge_graph',{'include_candidates':False})
        self.assertEqual(status,200);graph=body['result']
        self.assertEqual({node['id'] for node in graph['nodes']},{orphan});self.assertEqual(graph['edges'],[])
        edit={'entity_id':orphan,'name':'Edited unlinked web host','description':'Synthetic resource','type_key':'host','tags':['production'],
              'expected_revision':1,'expected_tags_revision':0,'reason':'Synthetic HTTP edit','operation_id':'web-orphan-edit'}
        status,saved=call('graph_entity_edit',edit);self.assertEqual(status,200)
        self.assertEqual(saved['result']['entity']['entity_id'],orphan)
        self.assertEqual(saved['result']['entity']['revision'],saved['result']['entity']['current_revision'])
        self.assertEqual(saved['result']['tags']['entity_id'],orphan)
        self.assertIs(type(saved['result']['tags']['revision']),int)
        denied_status,denied=call('graph_entity_edit',{**edit,'entity_id':hidden,'operation_id':'web-forbidden-orphan'})
        self.assertEqual(denied_status,400);self.assertEqual(denied['error'],'NOT_FOUND')
        document={'version':1,'layout':'manual','positions':[{'id':orphan,'x':400,'y':300}],'regions':[],'viewport':{'zoom':1,'x':0,'y':0}}
        self.assertEqual(call('graph_view_set',{'document':document,'expected_revision':0,'operation_id':'web-orphan-layout'})[0],200)
        self.assertEqual(call('graph_view_get',{})[1]['result']['value']['positions'],document['positions'])
        node=call('knowledge_graph',{})[1]['result']['nodes'][0]
        self.assertEqual(node['id'],orphan);self.assertEqual(node['name'],edit['name']);self.assertIn('production',node['tags'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)
        for path in ('/graph-scope.mjs','/graph-view.mjs'):
            self.assertEqual(self.request(path)[0],200)



    def test_relation_editor_receipts_and_l2_l3_versions_over_authenticated_http(self):
        source=self.store.record_source(self.owner,self.scope,system='web-fixture',external_id='relation',content='Synthetic relation evidence',operation_id='web-relation-source')
        a=self.store.create_entity(self.owner,self.scope,namespace='web-fixture',external_key='host',type_key='host',name='Synthetic host',operation_id='web-relation-host')['entity_id']
        b=self.store.create_entity(self.owner,self.scope,namespace='web-fixture',external_key='service',type_key='service',name='Synthetic service',operation_id='web-relation-service')['entity_id']
        body={'kind':'fact','text':'Synthetic host runs service','subject_id':a,'predicate':'runs','object_entity_id':b}
        claim=self.store.create_assertion(self.owner,self.scope,body=body,source_id=source['source_id'],source_revision=1,operation_id='web-relation')['assertion_id']
        self.store.accept(self.owner,self.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='web-relation-accept')
        token,csrf=self.login()
        def call(name,args):
            status,raw,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},token=token,csrf=csrf)
            return status,json.loads(raw)
        status,read=call('knowledge_detail',{'assertion_id':claim,'assertion_revision':1});self.assertEqual(status,200)
        read=read['result'];self.assertIs(read['held'],False);self.assertIs(read['protected_content'],False)
        self.assertEqual(read['record']['assertion_id'],claim);self.assertEqual(read['record']['revision'],1)
        self.assertEqual(read['review']['assertion_revision'],1);self.assertEqual(read['acceptance']['accepted_revision'],1)
        edit={'assertion_id':claim,'body':{**body,'text':'Candidate relation revised'},'evidence_text':'Synthetic L2 correction evidence',
              'expected_assertion_revision':1,'expected_acceptance_revision':1,'layer':'L2','reason':'Synthetic correction','operation_id':'web-relation-l2'}
        status,saved=call('knowledge_edit',edit);self.assertEqual(status,200)
        self.assertEqual(saved['result'],{'assertion_id':claim,'revision':2,'layer':'L2'})
        self.assertEqual(self.store.get_accepted(self.owner,self.scope,claim)['revision'],1)
        historical=call('knowledge_detail',{'assertion_id':claim,'assertion_revision':1})[1]['result']
        self.assertEqual(historical['record']['revision'],1);self.assertEqual(historical['record']['current_revision'],2)
        before=self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        status,denied=call('knowledge_edit',{**edit,'expected_assertion_revision':2,'layer':'L3','operation_id':'web-stale-l3'})
        self.assertEqual(status,400);self.assertEqual(denied['error'],'REVISION_CONFLICT')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],before)
        self.store.accept(self.owner,self.scope,claim,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=1,reason='Synthetic accepted candidate',operation_id='web-relation-accept-current')
        status,saved=call('knowledge_edit',{**edit,'body':{**body,'text':'Accepted relation revised'},'expected_assertion_revision':2,
                                           'expected_acceptance_revision':2,'layer':'L3','operation_id':'web-relation-l3'})
        self.assertEqual(status,200);self.assertEqual(saved['result'],{'assertion_id':claim,'revision':3,'layer':'L3'})
        self.assertEqual(self.store.get_accepted(self.owner,self.scope,claim)['revision'],3)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,claim,1)['body']['text'],body['text'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],2)


if __name__=='__main__':unittest.main()
