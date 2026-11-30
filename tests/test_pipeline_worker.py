"""Restartable local pipeline; synthetic model only, no online service changes."""
import json
import sqlite3
import unittest
from test_extraction import ExtractionTests, FixtureLanguage
from test_vector_index import FixtureTransport
from seraph_platform import PlatformStore, Session, PlatformError
from seraph_platform.worker import PipelineWorker, L1_SYSTEM
from seraph_platform.models import ModelConfiguration
from test_model_transport import configuration


class PipelineTransport(FixtureLanguage,FixtureTransport):
    def embedding(self,values,*,texts):
        return FixtureTransport.embedding(self,values,texts=texts)


class WorkerTests(ExtractionTests):
    def setUp(self):
        super().setUp()
        self.transport=PipelineTransport();self.worker=PipelineWorker(self.store,transport=self.transport)
        self.l1=self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id='working-memory',content='Service uses Host.',operation_id='working-memory')

    def worker_command(self):
        import os,sys
        site=os.environ.get('SERAPH_PLATFORM_TEST_SITE')
        if not site:return [sys.executable,'-m','seraph_platform.worker']
        code="""import sys,runpy
from pathlib import Path
site=Path(sys.argv.pop(1)).resolve();sys.path.insert(0,str(site))
import seraph_platform
assert Path(seraph_platform.__file__).resolve().is_relative_to(site)
runpy.run_module('seraph_platform.worker',run_name='__main__')
"""
        return [sys.executable,'-I','-B','-c',code,site]

    def drain(self,cycles=8):
        outcomes=[]
        for _ in range(cycles): outcomes.append(self.worker.step(self.agent,self.scope,limit=100))
        return outcomes

    def test_l1_source_is_extracted_and_embedded_without_manual_enqueue(self):
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],1)
        # The fixture's older plain L1 namespace was deliberately not auto-extracted.
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE state='succeeded' AND kind='knowledge.embed'").fetchone()[0],1)
        result=self.worker.vectors.search(self.agent,self.scope,query='memory')
        self.assertEqual((result['total'],result['unindexed']),(1,0))

    def test_restart_keeps_cursor_and_does_not_repeat_model_work(self):
        self.drain();before=self.transport.calls
        other=PlatformStore(self.store.path)
        try:
            worker=PipelineWorker(other,transport=self.transport)
            for _ in range(3): worker.step(self.agent,self.scope)
        finally: other.close()
        self.assertEqual(self.transport.calls,before)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],1)

    def test_model_change_rebuilds_new_space_and_keeps_old_vectors(self):
        self.drain()
        values=configuration();values['embedding']['model']='new-model'
        ModelConfiguration(self.store).configure(self.admin,self.scope,values=values,expected_revision=1,reason='New embedding space',operation_id='new-space')
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],2)
        result=self.worker.vectors.search(self.agent,self.scope,query='memory')
        self.assertEqual((result['embedding_generation'],result['unindexed']),(2,0))

    def test_completion_failure_cannot_leave_vector_or_command_receipt(self):
        # Dispatch and extract first, then explicitly process the embed job under its lease.
        self.worker.dispatch(self.agent,self.scope)
        self.worker.extraction.run_one(self.agent,self.scope)
        self.worker.dispatch(self.agent,self.scope)
        self.store.db.execute("CREATE TRIGGER fail_embed_completion BEFORE UPDATE OF state ON jobs WHEN NEW.kind='knowledge.embed' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic completion failure'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.worker.vectors.run_one(self.agent,self.scope)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],0)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id LIKE 'embedding:%'").fetchone())
        self.assertEqual(self.store.db.execute("SELECT state FROM jobs WHERE kind='knowledge.embed'").fetchone()[0],'running')

    def test_disabled_or_unconfigured_worker_does_not_consume_sources(self):
        disabled=PipelineWorker(self.store)
        self.assertEqual(disabled.step(self.agent,self.scope)['reason'],'MODEL_DISABLED')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pipeline_cursors').fetchone()[0],0)
        empty=self.store.create_scope(self.admin,'Unconfigured')
        self.store.set_grants(self.admin,self.agent.principal_id,empty,['read','write','work'])
        self.assertEqual(self.worker.step(self.agent,empty)['reason'],'MODEL_UNCONFIGURED')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pipeline_cursors').fetchone()[0],0)

    def test_dispatch_failure_rolls_back_cursor_and_enqueued_jobs(self):
        from unittest.mock import patch
        with patch.object(self.worker.extraction,'enqueue',side_effect=RuntimeError('synthetic dispatch failure')):
            with self.assertRaises(RuntimeError): self.worker.dispatch(self.agent,self.scope)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pipeline_cursors').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],0)

    def test_cache_updates_do_not_invalidate_archived_fact_evidence(self):
        self.drain()
        self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id='working-memory',content='Cache now has a different observation.',expected_revision=1,operation_id='cache-update')
        self.drain()
        self.assertEqual(self.search('Service')['total'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM l1_archives').fetchone()[0],2)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],2)

    def test_dispatch_archives_every_recorded_cache_version_even_when_behind(self):
        self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id='working-memory',content='A later cache observation.',expected_revision=1,operation_id='later-cache')
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM l1_archives').fetchone()[0],2)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],2)

    def test_rebuild_is_bounded_and_reuses_existing_index_jobs(self):
        for i in range(6): self.add('Unique fixture fact '+str(i))
        self.worker.dispatch(self.agent,self.scope)
        pages=[]
        for _ in range(10):
            result=self.worker.rebuild_one(self.agent,self.scope,limit=1)
            if result['state']=='idle': break
            pages.append(result['result'])
        assertion_pages=[page for page in pages if page['phase']=='assertions']
        self.assertEqual(len(assertion_pages),6)
        self.assertTrue(all(page['scheduled']==1 for page in assertion_pages))
        self.assertFalse(assertion_pages[-1]['has_more'])
        self.assertEqual(pages[-1]['phase'],'caches')
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.embed'").fetchone()[0],6)

    def test_concurrent_dispatchers_do_not_duplicate_archive_or_extract_jobs(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        barrier=threading.Barrier(2)
        def dispatch(_):
            other=PlatformStore(self.store.path)
            try:
                barrier.wait()
                return PipelineWorker(other,transport=self.transport).dispatch(self.agent,self.scope)
            finally:other.close()
        with ThreadPoolExecutor(max_workers=2) as pool: list(pool.map(dispatch,range(2)))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM l1_archives').fetchone()[0],1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)

    def test_foreground_cli_is_disabled_by_default_and_prints_only_safe_status(self):
        import subprocess,sys
        from pathlib import Path
        result=subprocess.run(self.worker_command()+['--database',str(self.store.path),
            '--principal',self.agent.principal_id,'--scope',self.scope,'--once'],capture_output=True,text=True,cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(result.returncode,2)
        self.assertEqual(json.loads(result.stdout),{'state':'blocked','reason':'MODEL_DISABLED'})
        self.assertEqual(result.stderr,'')

    def test_model_secret_map_requires_private_explicit_file_and_valid_references(self):
        from seraph_platform.worker import load_secret_map
        path=self.store.path.with_name('model-secrets.json')
        path.write_text(json.dumps({'secret://models/fixture':'synthetic-test-key'}));path.chmod(0o600)
        self.assertEqual(set(load_secret_map(path)),{'secret://models/fixture'})
        path.chmod(0o644)
        with self.assertRaises(ValueError): load_secret_map(path)
        path.chmod(0o600)
        link=path.with_name('secret-link');link.symlink_to(path)
        with self.assertRaises(OSError): load_secret_map(link)
        path.write_text('{"raw-key":"not-a-reference"}')
        with self.assertRaises(ValueError): load_secret_map(path)

    def test_foreground_cli_once_uses_local_http_provider_for_complete_pipeline(self):
        self.run_http_pipeline('chat-completions')

    def test_codex_stream_enters_pipeline_and_reuses_fact_identity(self):
        self.run_http_pipeline('codex-responses')

    def run_http_pipeline(self,protocol):
        from http.server import HTTPServer,BaseHTTPRequestHandler
        import threading,subprocess,sys
        from pathlib import Path
        requests=[];provider={'status':200}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append(self.path)
                if provider['status']!=200:
                    self.send_response(provider['status']);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(b'{}');return
                if self.path.endswith(('/chat/completions','/responses')):
                    content=data['input'][0]['content'][0]['text'] if protocol=='codex-responses' else data['messages'][1]['content']
                    source=json.loads(content)['source']
                    quote=source.splitlines()[0]
                    output={'schema':'seraph.extraction/1','facts':[{'body':{'text':quote},'evidence':{'start':0,'end':len(quote),'quote':quote}}]}
                    response={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(output)}}]}
                    if protocol=='codex-responses':
                        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
                        response={'type':'response.completed','response':{'id':'synthetic-response','status':'completed',
                            'output':[{'type':'message','status':'completed','content':[{'type':'output_text','text':json.dumps(output)}]}]}}
                        self.wfile.write(('data: '+json.dumps(response)+'\n\n').encode());return
                else:
                    response={'model':'fixture-model','data':[{'index':i,'embedding':[1.,1.]} for i in range(len(data['input']))]}
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
                self.wfile.write(json.dumps(response).encode())
        server=HTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def close(): server.shutdown();thread.join(timeout=5);server.server_close()
        self.addCleanup(close)
        values=configuration(f'http://127.0.0.1:{server.server_port}/v1')
        values['language']['protocol']=protocol
        ModelConfiguration(self.store).configure(self.admin,self.scope,values=values,expected_revision=1,reason='Local HTTP fixture',operation_id='http-fixture')
        result=subprocess.run(self.worker_command()+['--database',str(self.store.path),
            '--principal',self.agent.principal_id,'--scope',self.scope,'--once','--enable-model-network'],capture_output=True,text=True,timeout=10,cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(result.returncode,0)
        summary=json.loads(result.stdout)
        self.assertEqual((summary['extraction'],summary['embedding']),('succeeded','succeeded'))
        language_path='/v1/responses' if protocol=='codex-responses' else '/v1/chat/completions'
        self.assertEqual(requests,[language_path,'/v1/embeddings'])
        self.assertEqual(result.stderr,'')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],1)
        if protocol=='codex-responses':
            self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id='same-observation',
                content='Service uses Host.',operation_id='same-observation')
            repeated=subprocess.run(self.worker_command()+['--database',str(self.store.path),
                '--principal',self.agent.principal_id,'--scope',self.scope,'--once','--enable-model-network'],
                capture_output=True,text=True,timeout=10,cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(repeated.returncode,0,repeated.stdout)
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)
            self.assertEqual(requests,[language_path,'/v1/embeddings',language_path])
        provider['status']=400
        self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id='failed-cache',content='An invalid provider request fixture.',operation_id='failed-provider-source')
        failed=subprocess.run(self.worker_command()+['--database',str(self.store.path),
            '--principal',self.agent.principal_id,'--scope',self.scope,'--once','--enable-model-network'],capture_output=True,text=True,timeout=10,cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(failed.returncode,1)
        self.assertEqual(json.loads(failed.stdout)['extraction'],'failed')


    def test_withdrawn_source_does_not_stall_dispatch_of_valid_memory(self):
        self.retract(self.l1)
        self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id='valid-memory',
            content='A separate valid memory.',operation_id='valid-memory')
        self.drain()
        self.assertEqual(self.transport.calls,2) # one language call and one embedding call
        self.assertEqual(json.loads(self.transport.last_input)['source'],'A separate valid memory.')
        self.assertEqual(self.search('separate valid')['total'],1)
        self.assertEqual(self.search('Service uses')['total'],0)
        self.assertFalse(self.store.db.execute('SELECT 1 FROM l1_archives WHERE source_id=?',(self.l1['source_id'],)).fetchone())
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(WorkerTests(name) for name in (
        'test_withdrawn_source_does_not_stall_dispatch_of_valid_memory',
        'test_l1_source_is_extracted_and_embedded_without_manual_enqueue',
        'test_restart_keeps_cursor_and_does_not_repeat_model_work',
        'test_model_change_rebuilds_new_space_and_keeps_old_vectors',
        'test_completion_failure_cannot_leave_vector_or_command_receipt',
        'test_disabled_or_unconfigured_worker_does_not_consume_sources',
        'test_dispatch_failure_rolls_back_cursor_and_enqueued_jobs',
        'test_cache_updates_do_not_invalidate_archived_fact_evidence',
        'test_dispatch_archives_every_recorded_cache_version_even_when_behind',
        'test_rebuild_is_bounded_and_reuses_existing_index_jobs',
        'test_concurrent_dispatchers_do_not_duplicate_archive_or_extract_jobs',
        'test_foreground_cli_is_disabled_by_default_and_prints_only_safe_status',
        'test_model_secret_map_requires_private_explicit_file_and_valid_references',
        'test_foreground_cli_once_uses_local_http_provider_for_complete_pipeline',
        'test_codex_stream_enters_pipeline_and_reuses_fact_identity'))
