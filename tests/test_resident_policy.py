"""Private immutable scheduling preferences and worker gating; all data synthetic."""
import unittest,sqlite3,json
import test_resident_summary as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.resident_policy import ResidentPolicy
from seraph_platform.worker import PipelineWorker
from seraph_platform.models import ModelConfiguration
from test_model_transport import configuration

class ResidentPolicyTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ResidentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.policy=ResidentPolicy(self.f.store)
    def save(self,**changes):
        args=dict(values={'enabled':True,'min_interval_seconds':0},expected_revision=0,reason='Synthetic automatic scheduling',operation_id='resident-policy');args.update(changes)
        return self.policy.configure(self.f.agent,self.f.scope,**args)
    def change(self):
        self.h.enqueue();self.h.process()
        ModelConfiguration(self.f.store).configure(self.f.admin,self.f.scope,values=configuration(),expected_revision=1,reason='Synthetic model change',operation_id='policy-model-change')
    def step(self,**kwargs):return PipelineWorker(self.f.store,transport=self.h.model,**kwargs).step(self.f.agent,self.f.scope)
    def test_default_is_read_only_private_and_off(self):
        f=self.f;before=f.store.db.total_changes;default=self.policy.get(f.agent,f.scope)
        self.assertEqual(default['revision'],0);self.assertEqual(default['values'],{'enabled':False,'min_interval_seconds':300});self.assertEqual(f.store.db.total_changes,before)
        self.save();self.assertEqual(self.policy.get(f.admin,f.scope)['revision'],0)
        with self.assertRaises(PlatformError):self.policy.get(f.admin,f.scope,policy_revision=1)
    def test_reopen_preserves_current_history_and_old_receipts_do_not_reenable(self):
        original=self.save();self.save(values={'enabled':False,'min_interval_seconds':600},expected_revision=1,operation_id='disable')
        self.assertEqual(self.save(),original)
        other=PlatformStore(self.f.store.path)
        try:
            api=ResidentPolicy(other);self.assertEqual(api.get(self.f.agent,self.f.scope)['revision'],2)
            self.assertFalse(api.get(self.f.agent,self.f.scope)['values']['enabled'])
            self.assertTrue(api.get(self.f.agent,self.f.scope,policy_revision=1)['values']['enabled'])
        finally:other.close()
        for sql in ('UPDATE resident_policy_revisions SET reason=reason','DELETE FROM resident_policy_revisions'):
            with self.assertRaises(sqlite3.IntegrityError):self.f.store.db.execute(sql)
    def test_conflict_and_strict_types_do_not_write(self):
        self.save();f=self.f;before=f.store.db.total_changes
        with self.assertRaises(PlatformError):self.save(operation_id='conflict')
        for values in ({'enabled':1,'min_interval_seconds':0},{'enabled':True,'min_interval_seconds':False},{'enabled':True,'min_interval_seconds':-1},{'enabled':True,'min_interval_seconds':86401},{'enabled':True}):
            with self.assertRaises(PlatformError):self.save(values=values,expected_revision=1,operation_id='bad')
        self.assertEqual(f.store.db.total_changes,before)
    def test_saved_enable_is_honored_without_cli_override(self):
        self.change();self.save();result=self.step()
        self.assertEqual(result['resident_refresh']['state'],'scheduled');self.assertEqual(result['resident_summary']['state'],'succeeded')
    def test_disable_wins_over_runtime_enable_but_does_not_cancel_existing_work(self):
        self.change();self.save(values={'enabled':False,'min_interval_seconds':0})
        result=self.step(refresh_resident_summary=True);self.assertEqual(result['resident_refresh']['state'],'disabled')
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
        self.h.enqueue(expected_model_revision=2,operation_id='explicit-new-request')
        result=self.step();self.assertEqual(result['resident_refresh']['state'],'disabled');self.assertEqual(result['resident_summary']['state'],'succeeded')
    def test_runtime_disable_suppresses_saved_enable(self):
        self.change();self.save();self.assertEqual(self.step(refresh_resident_summary=False)['resident_refresh']['state'],'disabled')
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
    def test_minimum_interval_defers_then_schedules_and_survives_worker_recreation(self):
        self.change();self.save(values={'enabled':True,'min_interval_seconds':300});f=self.f
        self.assertEqual(self.step()['resident_refresh']['reason'],'MINIMUM_INTERVAL')
        f.store.clock=lambda:1800000299
        self.assertEqual(self.step()['resident_refresh']['retry_after_seconds'],1)
        f.store.clock=lambda:1800000300
        self.assertEqual(self.step()['resident_refresh']['state'],'scheduled')
        self.assertEqual(self.step()['resident_refresh']['state'],'unchanged')
    def test_read_write_can_save_without_work_but_cannot_schedule(self):
        f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write']);self.save()
        with self.assertRaises(PlatformError):self.h.api.automatic_refresh(f.agent,f.scope)
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
        with self.assertRaises(PlatformError):self.save(expected_revision=1,operation_id='read-only-save')
    def test_head_failure_rolls_back_history_and_operation(self):
        f=self.f;f.store.db.execute("CREATE TRIGGER fail_policy BEFORE INSERT ON resident_policy_heads BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.save()
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_policy_revisions').fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='resident-policy'").fetchall())
    def test_policy_metadata_does_not_invalidate_shared_retrieval_or_trilium_watermark(self):
        from seraph_platform.retrieval import Retrieval
        from seraph_platform.trilium_mapping import TriliumMapping
        f=self.f;query=lambda:Retrieval(f.store).search(f.agent,f.scope,query='memory',limit=1)
        entity=f.store.create_entity(f.admin,f.scope,namespace='fixture',external_key='policy-entity',type_key='service',name='Synthetic service',operation_id='policy-entity')['entity_id']
        mapping=TriliumMapping(f.store);version=mapping.snapshot(f.agent,f.scope,entity)['version']
        before=query();self.save();after=query()
        self.assertEqual(before['watermark'],after['watermark'])
        self.assertEqual(mapping.snapshot(f.agent,f.scope,entity)['version'],version)
