"""Opt-in same-principal refreshing, exact recipes and no repeated failure churn."""
import unittest
import test_resident_summary as fixtures
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration,ModelTransport
from seraph_platform.worker import PipelineWorker
from test_model_transport import configuration

class ResidentRefreshTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ResidentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=self.h.api
    def refresh(self):return self.api.refresh(self.f.agent,self.f.scope)
    def change(self,revision=1):
        return ModelConfiguration(self.f.store).configure(self.f.admin,self.f.scope,values=configuration(),expected_revision=revision,reason='Synthetic configuration refresh',operation_id='refresh-model-'+str(revision))
    def test_no_recipe_is_read_only_and_other_principal_never_borrows_recipe(self):
        f=self.f;before=f.store.db.total_changes
        self.assertEqual(self.refresh()['reason'],'NO_PREVIOUS_RECIPE');self.assertEqual(f.store.db.total_changes,before)
        self.h.enqueue();before=f.store.db.total_changes
        self.assertEqual(self.api.refresh(f.admin,f.scope)['reason'],'NO_PREVIOUS_RECIPE');self.assertEqual(f.store.db.total_changes,before)
    def test_unchanged_queued_and_successful_attempts_never_enqueue_or_call_model(self):
        original=self.h.enqueue();f=self.f
        for process in (False,True):
            if process:self.h.process()
            before=f.store.db.total_changes;calls=self.h.model.calls
            result=self.refresh();self.assertEqual(result['state'],'unchanged');self.assertEqual(result['job_id'],original['job_id'])
            self.assertEqual(f.store.db.total_changes,before);self.assertEqual(self.h.model.calls,calls)
    def test_changed_model_schedules_once_preserving_exact_recipe(self):
        original=self.h.enqueue(mode='extractive');self.h.process();self.change();before=self.h.model.calls
        result=self.refresh();self.assertEqual(result['state'],'scheduled');self.assertFalse(result['model_called']);self.assertEqual(self.h.model.calls,before)
        job=result['request'];self.assertNotEqual(job['job_id'],original['job_id']);self.assertEqual(job['generation'],2)
        row=self.f.store.db.execute('SELECT * FROM resident_summary_requests WHERE job_id=?',(job['job_id'],)).fetchone()
        self.assertEqual(row['target_chars'],64);self.assertEqual(row['mode'],'extractive');self.assertEqual(row['model_revision'],2)
        old=self.f.store.db.execute('SELECT skill_json FROM resident_summary_requests WHERE job_id=?',(original['job_id'],)).fetchone()[0]
        self.assertEqual(row['skill_json'],old);self.assertEqual(self.refresh()['state'],'unchanged')
        self.assertEqual(self.h.process()['state'],'succeeded');self.assertEqual(self.h.get()['model_revision'],2)
    def test_changed_valid_selection_and_returning_to_earlier_selection_get_new_generations(self):
        f=self.f;self.h.enqueue();self.h.process()
        fact,_=f.add('memory stable second knowledge')
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic second acceptance',operation_id='refresh-accept-second')
        ref={'assertion_id':fact['assertion_id'],'assertion_revision':1,'acceptance_revision':1}
        f.pins.set(f.agent,f.scope,references=[ref],expected_revision=1,reason='Synthetic new fixed selection',operation_id='refresh-pins2')
        self.assertEqual(self.refresh()['request']['generation'],2);self.assertEqual(self.h.process()['state'],'succeeded')
        f.pins.set(f.agent,f.scope,references=[self.h.ref],expected_revision=2,reason='Return to first synthetic selection',operation_id='refresh-pins3')
        self.assertEqual(self.refresh()['request']['generation'],3);self.assertEqual(self.h.process()['state'],'succeeded')
    def test_failed_same_input_is_not_recreated_every_poll(self):
        self.h.enqueue();self.h.model.mode='bad-json';self.assertEqual(self.h.process()['state'],'failed')
        before=self.f.store.db.total_changes
        for _ in range(3):self.assertEqual(self.refresh()['state'],'unchanged')
        self.assertEqual(self.f.store.db.total_changes,before);self.assertEqual(self.h.model.calls,1)
    def test_invalid_or_empty_selection_blocks_without_repairing_or_writing(self):
        f=self.f;self.h.enqueue();self.h.process()
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed source',expected_revision=1,operation_id='refresh-source')
        before=f.store.db.total_changes;self.assertEqual(self.refresh()['reason'],'RESIDENT_PIN_UNAVAILABLE');self.assertEqual(f.store.db.total_changes,before)
        f.pins.set(f.agent,f.scope,references=[],expected_revision=1,reason='Explicit clear',operation_id='refresh-clear')
        before=f.store.db.total_changes;self.assertEqual(self.refresh()['reason'],'RESIDENT_NO_PINS');self.assertEqual(f.store.db.total_changes,before)
    def test_permission_removed_prevents_scheduling(self):
        f=self.f;self.h.enqueue();self.change();f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write'])
        before=f.store.db.total_changes
        with self.assertRaises(PlatformError):self.refresh()
        self.assertEqual(f.store.db.total_changes,before)
    def test_enqueue_failure_rolls_back_refresh_request_and_operation(self):
        self.h.enqueue();self.change();f=self.f
        f.store.db.execute("CREATE TRIGGER reject_refresh BEFORE INSERT ON resident_summary_requests BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        import sqlite3
        before=f.store.db.execute('SELECT count(*) FROM operations').fetchone()[0]
        with self.assertRaises(sqlite3.IntegrityError):self.refresh()
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM operations').fetchone()[0],before)
    def test_pipeline_default_off_and_disabled_network_do_not_schedule(self):
        f=self.f;self.h.enqueue();self.h.process();self.change()
        result=PipelineWorker(f.store,transport=self.h.model).step(f.agent,f.scope)
        self.assertEqual(result['resident_refresh']['state'],'disabled')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
        result=PipelineWorker(f.store,transport=ModelTransport(),refresh_resident_summary=True).step(f.agent,f.scope)
        self.assertEqual(result['reason'],'MODEL_DISABLED')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
    def test_pipeline_opt_in_schedules_and_generates_without_knowledge_mutation(self):
        f=self.f;self.h.enqueue();self.h.process();self.change()
        before=[f.store.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('assertions','entities')]
        result=PipelineWorker(f.store,transport=self.h.model,refresh_resident_summary=True).step(f.agent,f.scope)
        self.assertEqual(result['resident_refresh']['state'],'scheduled');self.assertEqual(result['resident_summary']['state'],'succeeded')
        self.assertEqual(self.h.get()['model_revision'],2)
        self.assertEqual([f.store.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('assertions','entities')],before)
    def test_concurrent_schedulers_create_one_request(self):
        from concurrent.futures import ThreadPoolExecutor
        self.h.enqueue();self.change()
        from seraph_platform import PlatformStore
        from seraph_platform.resident_summary import ResidentSummary
        other=PlatformStore(self.f.store.path,clock=self.f.store.clock)
        try:
            callbacks=[self.refresh,lambda:ResidentSummary(other).refresh(self.f.agent,self.f.scope)]
            with ThreadPoolExecutor(max_workers=2) as pool:outcomes=list(pool.map(lambda fn:fn(),callbacks))
        finally:other.close()
        self.assertEqual(sorted(r['state'] for r in outcomes),['scheduled','unchanged'])
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],2)
    def test_new_publication_does_not_silently_change_pinned_prompt(self):
        from seraph_platform.skills import SkillRegistry
        import json
        f=self.f;self.h.enqueue();skills=SkillRegistry(f.store)
        skills.save_draft(f.admin,f.scope,'memory.compress',purpose='compress',instructions='A different synthetic compression prompt.',expected_revision=0,reason='Synthetic changed prompt',operation_id='refresh-skill-draft')
        skills.publish(f.admin,f.scope,'memory.compress',expected_revision=1,release_version='1.0.0',reason='Synthetic new publication',operation_id='refresh-skill-publish')
        self.change();job=self.refresh()['request']['job_id']
        pinned=json.loads(f.store.db.execute('SELECT skill_json FROM resident_summary_requests WHERE job_id=?',(job,)).fetchone()[0])
        self.assertEqual(pinned['revision'],0);self.assertNotEqual(pinned['manifest']['instructions'],'A different synthetic compression prompt.')
    def test_authenticated_http_refresh_rechecks_authority_and_returns_no_provider_call(self):
        import hashlib,secrets,threading,time
        from seraph_platform.service import ToolService,Credential,local_server
        from seraph_platform.client import PlatformClient,ClientError
        f=self.f;f.store.clock=time.time;self.h.enqueue();self.change();token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),f.agent.principal_id,frozenset({f.scope}),time.time()+300)
        service=ToolService(f.store,[credential]);server=local_server(service)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient('http://127.0.0.1:'+str(server.server_port),f.scope,'secret://refresh-fixture',lambda _:token)
            self.assertIn('resident_summary_refresh',[t['name'] for t in client.tools()['tools']])
            result=client.call('resident_summary_refresh',{});self.assertEqual(result['state'],'scheduled');self.assertFalse(result['model_called']);self.assertEqual(self.h.model.calls,0)
            self.assertEqual(client.call('resident_summary_refresh',{})['state'],'unchanged')
            f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write'])
            with self.assertRaises(ClientError):client.call('resident_summary_refresh',{})
        finally:server.shutdown();thread.join();server.server_close()
    def test_cli_explicit_refresh_flag_does_nothing_with_disabled_model_network(self):
        import json,subprocess
        from pathlib import Path
        from test_pipeline_worker import WorkerTests
        self.h.enqueue();self.change();f=self.f
        result=subprocess.run(WorkerTests.worker_command(self)+['--database',str(f.store.path),'--principal',f.agent.principal_id,'--scope',f.scope,'--once','--refresh-resident-summary'],capture_output=True,text=True,timeout=10,cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(result.returncode,2);self.assertEqual(json.loads(result.stdout)['reason'],'MODEL_DISABLED')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
