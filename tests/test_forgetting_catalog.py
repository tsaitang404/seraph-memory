import copy
from pathlib import Path
import unittest
from unittest.mock import patch
import test_knowledge_views as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.forgetting_requests import ForgettingRequests
from seraph_platform.forgetting_stop import ForgettingStop
from seraph_platform.forgetting_replay import ForgettingReplay
from seraph_platform.forgetting_catalog import ForgettingCatalog
from seraph_platform.frozen_export import FrozenExport,DB
from seraph_platform.frozen_restore import FrozenRestore


class ForgettingCatalogTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        f=self.f;self.other=f.store.record_source(f.owner,f.scope,system='fixture',external_id='second',content='Second fictional evidence',operation_id='second')
        epochs={}
        for scope in (f.scope,f.private):
            ScopeMaintenance(f.store).configure(f.owner,scope,frozen=True,expected_revision=0,reason='Fictional recovery',operation_id='freeze-'+scope);epochs[scope]=1
        folder=Path(f.temp.name)/'old-export'
        FrozenExport(f.store).create(f.owner,output_dir=folder,expected_maintenance_revisions=epochs,export_id='pre-stops')
        requests=ForgettingRequests(f.store);stop=ForgettingStop(requests);replay=ForgettingReplay(requests);self.capsules=[]
        for i,source in enumerate((f.source,self.other)):
            review=requests.plans.preview(f.owner,f.scope,source_id=source['source_id'])
            record=requests.record(f.owner,f.scope,review=review,reason='Fictional intent',operation_id='record-'+str(i),confirm_record_only=True)
            stop.apply(f.owner,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Fictional stop',operation_id='stop-'+str(i),confirm_local_stop=True)
            self.capsules.append(replay.export(f.owner,f.scope,request_id=record['receipt']['request_id']))
        self.original=ForgettingCatalog(f.store);self.exported=self.original.export(f.owner,f.scope)
        target=Path(f.temp.name)/'restored'
        FrozenRestore().restore(bundle=folder,output_dir=target,restore_id='pre-stops',confirm_restore=True)
        self.store=PlatformStore(target/DB);self.addCleanup(self.store.close)
        self.api=ForgettingCatalog(self.store);self.replay=ForgettingReplay(ForgettingRequests(self.store))
    def arm(self,**kw):
        args=dict(catalog=self.exported['catalog'],expected_catalog_digest=self.exported['catalog_digest'],reason='Require all fictional stop logs',operation_id='arm',confirm_read_barrier=True);args.update(kw)
        return self.api.arm(self.f.owner,self.f.scope,**args)
    def replay_one(self,index):
        cap=self.capsules[index];args=dict(journal=cap['journal'],expected_journal_digest=cap['journal_digest'])
        review=self.replay.preview(self.f.owner,self.f.scope,**args);self.assertTrue(review['ready'])
        return self.replay.apply(self.f.owner,self.f.scope,**args,review=review,reason='Fictional replay',operation_id='replay-'+str(index),confirm_local_replay=True)
    def unfreeze(self,operation='unfreeze'):
        return ScopeMaintenance(self.store).configure(self.f.owner,self.f.scope,frozen=False,expected_revision=1,reason='Review pinned recovery complete',operation_id=operation)
    def test_missing_and_partial_replay_block_reads_and_unfreeze_until_all_pins_match(self):
        f=self.f;armed=self.arm();self.assertEqual(len(armed['current']['current_check']['missing_request_ids']),2)
        with self.assertRaises(PlatformError) as e:self.store.get_source(f.owner,f.scope,f.source['source_id'],1)
        self.assertEqual(e.exception.code,'SCOPE_RECOVERY_REQUIRED')
        self.assertTrue(ScopeMaintenance(self.store).get(f.owner,f.scope)['frozen'])
        for stage in (0,1):
            if stage:self.replay_one(0)
            with self.assertRaises(PlatformError) as e:self.unfreeze('not-ready-'+str(stage))
            self.assertEqual(e.exception.code,'RECOVERY_MANIFEST_INCOMPLETE')
            self.assertTrue(ScopeMaintenance(self.store)._read(f.scope)['frozen'])
        self.replay_one(1);self.assertTrue(self.api.status(f.owner,f.scope)['current_check']['ready_for_local_unfreeze'])
        result=self.unfreeze();self.assertFalse(result['frozen'])
        status=self.api.status(f.owner,f.scope);self.assertEqual(status['state'],'released');self.assertFalse(status['ordinary_reads_blocked'])
        self.assertEqual(status['release_proof']['source_stop_count'],2)
        with self.assertRaises(PlatformError) as e:self.store.get_source(f.owner,f.scope,f.source['source_id'],1)
        self.assertEqual(e.exception.code,'SOURCE_USE_BLOCKED')
    def test_truncated_source_catalog_cannot_be_registered(self):
        small=self.original.export(self.f.owner,self.f.scope,max_requests=1)
        self.assertFalse(small['catalog']['complete']);self.assertEqual(small['catalog']['stop_count'],2)
        with self.assertRaises(PlatformError):self.arm(catalog=small['catalog'],expected_catalog_digest=small['catalog_digest'])
    def test_distinct_armed_requirement_cannot_replace_or_drop_pins(self):
        self.arm();smaller=copy.deepcopy(self.exported['catalog']);smaller['entries']=smaller['entries'][:1];smaller['stop_count']=1
        with self.assertRaises(PlatformError):self.arm(catalog=smaller,expected_catalog_digest=digest(smaller),operation_id='do-not-replace')
        with self.assertRaises(PlatformError):self.api.extend(self.f.owner,self.f.scope,catalog=smaller,expected_catalog_digest=digest(smaller),expected_revision=1,reason='Cannot drop logs',operation_id='do-not-weaken',confirm_extension=True)
        self.assertEqual(self.api.status(self.f.owner,self.f.scope)['manifest_digest'],self.exported['catalog_digest'])
    def test_monotonic_extension_preserves_every_old_pin(self):
        smaller=copy.deepcopy(self.exported['catalog']);smaller['entries']=smaller['entries'][:1];smaller['stop_count']=1
        self.arm(catalog=smaller,expected_catalog_digest=digest(smaller))
        extended=self.api.extend(self.f.owner,self.f.scope,catalog=self.exported['catalog'],expected_catalog_digest=self.exported['catalog_digest'],expected_revision=1,reason='Add remaining required log',operation_id='extend',confirm_extension=True)
        self.assertEqual(extended['receipt']['added_requirements'],1);self.assertEqual(extended['current']['revision'],2)
        self.assertEqual(len(extended['current']['history']),2)
        with self.assertRaises(PlatformError):self.api.extend(self.f.owner,self.f.scope,catalog=self.exported['catalog'],expected_catalog_digest=self.exported['catalog_digest'],expected_revision=1,reason='Stale',operation_id='stale',confirm_extension=True)
    def test_unfreeze_release_failure_rolls_back_both_barriers(self):
        self.arm();self.replay_one(0);self.replay_one(1)
        with patch('seraph_platform.forgetting_catalog.ForgettingCatalog.released',side_effect=RuntimeError('Synthetic release failure')):
            with self.assertRaises(RuntimeError):self.unfreeze()
        self.assertTrue(ScopeMaintenance(self.store)._read(self.f.scope)['frozen']);self.assertEqual(self.api.status(self.f.owner,self.f.scope)['state'],'armed')
    def test_barrier_survives_restart_and_old_arm_receipt_is_not_current_state(self):
        first=self.arm();reopened=PlatformStore(self.store.path);self.addCleanup(reopened.close)
        api=ForgettingCatalog(reopened);self.assertEqual(api.status(self.f.owner,self.f.scope)['state'],'armed')
        with self.assertRaises(PlatformError):reopened.get_assertion(self.f.owner,self.f.scope,self.f.claim)
        self.assertEqual(first['receipt']['state'],'armed')
    def test_pin_confirmation_scope_and_schema(self):
        with self.assertRaises(PlatformError):self.arm(confirm_read_barrier=False)
        with self.assertRaises(PlatformError):self.arm(expected_catalog_digest='0'*64)
        with self.assertRaises(PlatformError):self.api.check(self.f.agent,self.f.scope,catalog=self.exported['catalog'],expected_catalog_digest=self.exported['catalog_digest'])
        from seraph_platform.service import ToolService
        tools={t['name']:t for t in ToolService(self.store,[]).descriptors()}
        self.assertEqual(tools['forgetting_recovery_arm']['inputSchema']['properties']['catalog']['type'],'object')
        self.assertEqual(tools['forgetting_recovery_arm']['inputSchema']['properties']['confirm_read_barrier']['type'],'boolean')

    def test_metadata_status_remains_readable_but_private_authorizer_flag_is_not_a_tool_argument(self):
        from seraph_platform.service import ToolService,Credential
        self.arm();f=self.f
        self.assertTrue(ScopeMaintenance(self.store).get(f.agent,f.scope)['frozen'])
        with self.assertRaises(PlatformError):self.store.get_assertion(f.agent,f.scope,f.claim)
        service=ToolService(self.store,[])
        credential=Credential('0'*64,f.owner.principal_id,frozenset([f.scope]),9999999999,permissions=frozenset(['read']))
        with self.assertRaises(PlatformError):service.call(credential,'source_get',dict(scope_id=f.scope,source_id=f.source['source_id'],source_revision=1,recovery_metadata=True))
        props=next(t for t in service.descriptors() if t['name']=='scope_maintenance_configure')['inputSchema']['properties']
        self.assertEqual(props['expected_revision']['minimum'],0)
    def test_after_release_new_recovery_cannot_drop_known_pins(self):
        self.arm();self.replay_one(0);self.replay_one(1);self.unfreeze()
        ScopeMaintenance(self.store).configure(self.f.owner,self.f.scope,frozen=True,expected_revision=2,reason='Fictional later recovery',operation_id='refreeze')
        weaker=copy.deepcopy(self.exported['catalog']);weaker['entries']=weaker['entries'][:1];weaker['stop_count']=1
        with self.assertRaises(PlatformError) as error:self.arm(catalog=weaker,expected_catalog_digest=digest(weaker),operation_id='do-not-forget-old-pins')
        self.assertEqual(error.exception.code,'RECOVERY_REQUIREMENTS_WEAKENED')
    def test_arm_failure_and_release_retry_do_not_leave_partial_barriers(self):
        with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic event failure')):
            with self.assertRaises(RuntimeError):self.arm()
        self.assertEqual(self.api.status(self.f.owner,self.f.scope)['state'],'not_registered')
        self.arm();self.replay_one(0);self.replay_one(1)
        with patch('seraph_platform.forgetting_catalog.ForgettingCatalog.released',side_effect=RuntimeError('Synthetic release failure')):
            with self.assertRaises(RuntimeError):self.unfreeze()
        self.assertFalse(self.unfreeze()['frozen'])
        self.assertEqual([r['state'] for r in reversed(self.api.status(self.f.owner,self.f.scope)['history'])],['armed','released'])
    def test_export_is_single_snapshot_read_only_and_scope_local(self):
        before=self.f.store.db.total_changes;again=self.original.export(self.f.owner,self.f.scope)
        self.assertEqual(again,self.exported);self.assertEqual(self.f.store.db.total_changes,before)
        private=self.original.export(self.f.owner,self.f.private)
        self.assertEqual(private['catalog']['entries'],[]);self.assertTrue(private['catalog']['complete'])
        self.assertNotIn('Original independently supplied evidence',str(self.exported))
        for invalid in (True,0,501):
            with self.assertRaises(PlatformError):self.original.export(self.f.owner,self.f.scope,max_requests=invalid)
