"""Real tool responses and host-only metadata collection, including reader pools."""
import hashlib
import http.client
import json
import secrets
import sqlite3
import threading
import unittest
from unittest.mock import patch

import test_recall_observations as fixtures
from seraph_platform import PlatformError
from seraph_platform.observability import snapshot
from seraph_platform.service import Credential, ToolService, local_server


class QueryObserverTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RecallObservationTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.token=secrets.token_urlsafe(32)
        self.credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),
            self.f.agent.principal_id,frozenset({self.f.scope}),self.f.clock()+3600,frozenset({'read'}))

    def service(self, **kwargs):
        service=ToolService(self.f.store,[self.credential],**kwargs)
        if service.read_pool is not None:self.addCleanup(service.read_pool.close)
        return service

    def query(self, service, query='SYNTHETIC_ALPHA', **kwargs):
        return service.call(self.credential,'memory_search',dict(scope_id=self.f.scope,query=query,**kwargs))

    def runs(self):
        return [dict(row) for row in self.f.store.db.execute('SELECT * FROM recall_observation_runs')]

    def read(self, session=None, **kwargs):
        return snapshot(self.f.store,session or self.f.agent,self.f.scope,**kwargs)['recall_observations']

    def test_default_is_read_only_and_host_option_cannot_be_a_tool_argument(self):
        service=self.service();before=self.f.store.db.total_changes
        self.assertEqual(self.query(service)['total'],1)
        self.assertEqual(self.f.store.db.total_changes,before);self.assertEqual(self.runs(),[])
        with self.assertRaises(PlatformError):self.query(service,record_query_observations=True)
        with self.assertRaises(ValueError):self.service(record_query_observations=1)

    def test_pool_records_first_page_once_without_reexecuting_or_inferred_instance(self):
        service=self.service(record_query_observations=True,read_connections=1)
        first=self.query(service,'common signal',limit=1)
        self.query(service,'common signal',limit=1,cursor=first['next_cursor'])
        # A result containing private evidence is refused in full.
        self.assertEqual(len(self.runs()),0)
        self.query(service,'SYNTHETIC_ALPHA')
        self.query(service,'NO_MATCH_OPAQUE_QUERY')
        self.assertEqual(self.runs()[0]['origin'],'tool');self.assertIsNone(self.runs()[0]['instance_id'])
        stats=self.read();self.assertEqual(stats['online_by_origin']['tool']['queries'],2)
        # The mixed-visibility common-signal result was not persisted.
        self.assertEqual(stats['online']['nonempty_rate']['value'],.5)
        self.assertEqual(self.read(instance_id=self.f.first)['online']['queries'],0)
        self.assertEqual(self.read(self.f.worker)['online']['queries'],0)
        self.assertEqual(self.read(self.f.admin)['online']['queries'],2)
        stored='\n'.join(str(tuple(row)) for table in ('recall_observation_runs','recall_observation_samples')
                        for row in self.f.store.db.execute('SELECT * FROM '+table))
        self.assertNotIn('NO_MATCH_OPAQUE_QUERY',stored);self.assertNotIn('SYNTHETIC_ALPHA',stored)
        self.assertNotIn(self.token,stored)
        self.f.record()
        self.assertEqual(self.read()['online_by_origin']['workbench']['queries'],1)

    def test_semantic_and_hybrid_record_the_validated_response_once_including_staged_readers(self):
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.vectors import VectorIndex
        from test_model_transport import configuration
        from test_vector_index import FixtureTransport
        ModelConfiguration(self.f.store).configure(self.f.admin,self.f.scope,
            values=configuration(),expected_revision=0,reason='Synthetic observer vectors',
            operation_id=self.f.op())
        transport=FixtureTransport()
        index=VectorIndex(self.f.store,transport=transport)
        for aid in (self.f.alpha,self.f.beta):
            index.build(self.f.admin,self.f.scope,aid,expected_assertion_revision=1,
                        expected_model_revision=1,operation_id=self.f.op())
        for staged in (False,True):
            service=self.service(record_query_observations=True,model_transport=transport,
                                 read_connections=1,staged_semantic_reads=staged)
            for name,options in (('memory_semantic_search',{}),
                                 ('memory_hybrid_search',{'use_semantic':True}),
                                 ('memory_hybrid_search',{'use_semantic':False})):
                with self.subTest(staged=staged,name=name,options=options):
                    before=len(self.runs());calls=transport.calls
                    value=service.call(self.credential,name,dict(scope_id=self.f.scope,
                        query='SYNTHETIC_ALPHA',limit=1,**options))
                    self.assertEqual(len(self.runs()),before+1)
                    self.assertEqual(transport.calls-calls,0 if options.get('use_semantic') is False else 1)
                    row=self.runs()[-1]
                    sample=self.f.store.db.execute('SELECT ranked_ids_json FROM recall_observation_samples WHERE run_id=?',
                        (row['id'],)).fetchone()
                    self.assertEqual(json.loads(sample[0]),[item['assertion_id'] for item in value['items']])
                    self.assertEqual((row['origin'],row['k'],row['layer'],row['instance_id']),('tool',1,'L2',None))
            before=len(self.runs())
            empty=service.call(self.credential,'memory_semantic_search',dict(scope_id=self.f.scope,
                query='SYNTHETIC_ALPHA',layer='L3'))
            self.assertEqual(empty['items'],[])
            self.assertEqual(len(self.runs()),before+1)
        self.assertEqual(self.read()['online_by_origin']['tool']['queries'],8)
        self.assertEqual(self.read()['online_by_origin']['tool']['nonempty_rate']['value'],.75)

    def test_failed_calls_and_frozen_scopes_do_not_collect(self):
        service=self.service(record_query_observations=True)
        for kwargs in ({'query':''},{'query':'valid','scope_id':'unknown'}):
            with self.assertRaises(PlatformError):service.call(self.credential,'memory_search',{'scope_id':self.f.scope,**kwargs})
        self.assertEqual(self.runs(),[])
        service.maintenance.configure(self.f.admin,self.f.scope,frozen=True,expected_revision=0,
            reason='Synthetic telemetry freeze',operation_id=self.f.op())
        self.assertEqual(self.query(service)['total'],1);self.assertEqual(self.runs(),[])

    def test_host_collection_stops_at_scope_capacity_without_affecting_search(self):
        service=self.service(record_query_observations=True)
        with patch('seraph_platform.query_observer.MAX_TOOL_RUNS_PER_SCOPE',2):
            self.assertEqual(self.query(service)['total'],1)
            self.assertEqual(self.query(service,'NO_MATCH_OPAQUE_QUERY')['total'],0)
            with self.assertLogs('seraph_platform.query_observer',level='WARNING') as logs:
                self.assertEqual(self.query(service)['total'],1)
        self.assertEqual(len(self.runs()),2)
        self.assertIn('LIMIT_EXCEEDED',' '.join(logs.output))
        self.assertNotIn('SYNTHETIC_ALPHA',' '.join(logs.output))

    def test_host_collection_resumes_at_next_utc_day_without_deleting_history(self):
        from dataclasses import replace
        self.credential=replace(self.credential,expires_at=3*86400)
        service=self.service(record_query_observations=True)
        with patch('seraph_platform.query_observer.MAX_TOOL_RUNS_PER_SCOPE',2):
            self.query(service)
            self.query(service,'NO_MATCH_OPAQUE_QUERY')
            with self.assertLogs('seraph_platform.query_observer',level='WARNING'):
                self.query(service)
            self.f.clock.now=86400.0
            self.assertEqual(self.query(service)['total'],1)
        self.assertEqual(len(self.runs()),3)
        self.assertEqual(self.read()['online_by_origin']['tool']['queries'],3)
        self.assertEqual(self.read()['online_by_origin']['tool']['nonempty_rate']['value'],2/3)
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM recall_observation_samples').fetchone()[0],3)

    def test_storage_failure_rolls_back_sample_and_preserves_query_response(self):
        service=self.service(record_query_observations=True)
        self.f.store.db.execute("CREATE TRIGGER synthetic_observation_failure BEFORE INSERT ON recall_observation_samples BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertLogs('seraph_platform.query_observer',level='WARNING') as logs:
            self.assertEqual(self.query(service)['total'],1)
        self.assertEqual(self.runs(),[])
        self.assertNotIn('SYNTHETIC_ALPHA',' '.join(logs.output));self.assertNotIn(self.token,' '.join(logs.output))

    def test_current_evidence_and_caller_rights_rechecked_on_read(self):
        service=self.service(record_query_observations=True)
        self.query(service)
        self.assertEqual(self.read()['online']['queries'],1)
        body=self.f.store.get_assertion(self.f.admin,self.f.scope,self.f.alpha)['body']
        self.f.store.revise_assertion(self.f.admin,self.f.scope,self.f.alpha,body=body,
            source_id=self.f.private_source,source_revision=1,expected_revision=1,
            reason='Synthetic private evidence',operation_id=self.f.op())
        self.assertEqual(self.read()['online']['queries'],0)
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        with self.assertRaises(PlatformError):self.query(service)
        self.assertEqual(len(self.runs()),1)

    def test_real_authenticated_http_call_records_actual_nonempty_and_empty_results(self):
        service=self.service(record_query_observations=True)
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        thread.start()
        def stop():server.shutdown();thread.join(timeout=5);server.server_close()
        self.addCleanup(stop)
        for query,total in [('SYNTHETIC_ALPHA',1),('NO_HTTP_MATCH',0)]:
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                conn.request('POST','/v1/tools/call',json.dumps({'name':'memory_search','arguments':dict(scope_id=self.f.scope,query=query)}),
                    {'Authorization':'Bearer '+self.token,'Content-Type':'application/json'})
                response=conn.getresponse();data=json.loads(response.read())
                self.assertEqual(response.status,200);self.assertEqual(data['result']['total'],total)
            finally:conn.close()
        stats=self.read()['online_by_origin']['tool']
        self.assertEqual(stats['queries'],2);self.assertEqual(stats['nonempty_rate']['value'],.5)
        self.assertEqual(stats['useful_feedback_rate']['denominator'],0)
    def test_collected_query_feedback_is_owned_authorized_and_never_inferred_from_knowledge_votes(self):
        from seraph_platform.recall_observations import feedback
        from seraph_platform.core import request_authority
        service=self.service(record_query_observations=True)
        self.query(service)
        run=self.runs()[0]['id']
        own=self.read()['online_items'][0]
        self.assertEqual(own['run_id'],run)
        self.assertTrue(own['can_feedback'])
        self.assertFalse(self.read(self.f.admin)['online_items'][0]['can_feedback'])
        self.assertNotIn(self.credential.principal_id,json.dumps(own))
        with request_authority(frozenset({self.f.scope}),frozenset({'read'})):
            self.assertFalse(self.read()['online_items'][0]['can_feedback'])
        self.f.code('NOT_FOUND',lambda:feedback(self.f.store,self.f.admin,self.f.scope,
            run_id=run,useful=True,operation_id=self.f.op()))
        operation=self.f.op()
        args=dict(run_id=run,useful=True,operation_id=operation)
        first=feedback(self.f.store,self.f.agent,self.f.scope,**args)
        self.assertEqual(feedback(self.f.store,self.f.agent,self.f.scope,**args),first)
        metric=self.read()
        self.assertFalse(metric['online_items'][0]['can_feedback'])
        self.assertEqual(metric['online_by_origin']['tool']['useful_feedback_rate'],
                         dict(numerator=1,denominator=1,value=1))
        self.assertEqual(metric['online_by_origin']['tool']['queries'],1)
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM recall_observation_feedback').fetchone()[0],1)

    def test_feedback_controls_use_current_authority_without_rewriting_historical_metrics(self):
        from seraph_platform.recall_observations import feedback
        service=self.service(record_query_observations=True)
        self.query(service)
        run=self.runs()[0]['id']
        start=self.f.clock()
        self.f.clock.now+=10
        feedback(self.f.store,self.f.agent,self.f.scope,run_id=run,useful=True,operation_id=self.f.op())
        old=self.read(start=start,end=start+5)
        self.assertIsNone(old['online_items'][0]['useful'])
        self.assertFalse(old['online_items'][0]['can_feedback'])
        self.assertEqual(old['online']['useful_feedback_rate']['denominator'],0)
        self.query(service)
        self.assertTrue(self.read()['online_items'][-1]['can_feedback'])
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
        self.assertFalse(self.read()['online_items'][-1]['can_feedback'])
        self.f.code('NOT_FOUND',lambda:feedback(self.f.store,self.f.agent,self.f.scope,
            run_id=self.runs()[-1]['id'],useful=False,operation_id=self.f.op()))
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write'])
        service.maintenance.configure(self.f.admin,self.f.scope,frozen=True,expected_revision=0,
            reason='Synthetic feedback freeze',operation_id=self.f.op())
        self.assertFalse(self.read()['online_items'][-1]['can_feedback'])
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM recall_observation_feedback').fetchone()[0],1)

    def test_tool_result_visibility_is_revalidated_before_recording(self):
        from seraph_platform.query_observer import record_result
        service=self.service(record_query_observations=True)
        original=service._recheck_credential
        def revise_before_write(credential):
            result=original(credential)
            body=self.f.store.get_assertion(self.f.admin,self.f.scope,self.f.alpha)['body']
            self.f.store.revise_assertion(self.f.admin,self.f.scope,self.f.alpha,body=body,
                source_id=self.f.private_source,source_revision=1,expected_revision=1,
                reason='Synthetic authorization race',operation_id=self.f.op())
            return result
        with patch.object(service,'_recheck_credential',side_effect=revise_before_write):
            with self.assertLogs('seraph_platform.query_observer',level='WARNING'):
                self.assertFalse(record_result(service,self.credential,self.f.scope,layer='L2',k=20,
                    items=[{'assertion_id':self.f.alpha}]))
        self.assertEqual(self.runs(),[])
