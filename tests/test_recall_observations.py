"""Actual native lexical queries, metadata-only recording and two-owner fences."""
import json
import sqlite3
from test_platform_core import PlatformCase
from seraph_platform import HermesInstances
from seraph_platform.cache import MemoryCache
from seraph_platform.observability import snapshot
from seraph_platform.recall_observations import record, feedback
from seraph_platform.retrieval import Retrieval


class RecallObservationTests(PlatformCase):
    def setUp(self):
        super().setUp()
        api = HermesInstances(self.store)
        self.first = api.register(self.admin,self.scope,profile_id='first',home='/synthetic/first',
            principal_id=self.agent.principal_id,operation_id=self.op())['id']
        self.second = api.register(self.admin,self.scope,profile_id='second',home='/synthetic/second',
            principal_id=self.worker.principal_id,operation_id=self.op())['id']
        self.shared = self.cache('shared', [self.first,self.second])
        self.private_source = self.cache('private', [self.second])
        self.alpha = self.assertion_at(self.shared, 'SYNTHETIC_ALPHA common signal')
        self.beta = self.assertion_at(self.shared, 'SYNTHETIC_BETA common signal')
        self.hidden = self.assertion_at(self.private_source, 'PRIVATE_QUERY common signal common signal')

    def cache(self, name, instances):
        cid = MemoryCache(self.store).create(self.admin,self.scope,name=name,content=name,
            auto_compress=False,operation_id=self.op())['cache_id']
        sid = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(cid,)).fetchone()[0]
        for instance in instances:
            self.store.db.execute('''INSERT INTO plugin_documents
                (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id)
                VALUES (?,?,?,?,?,?,?,1,?,?)''',
                (self.op(),self.scope,'hermes',instance,name+'.md',self.op(),sid,cid,instance))
        return sid

    def assertion_at(self, source, text):
        return self.store.create_assertion(self.admin,self.scope,body={'text':text},source_id=source,
            source_revision=1,operation_id=self.op())['assertion_id']

    def read(self, session=None, instance=None, **kw):
        return snapshot(self.store,session or self.agent,self.scope,
            instance_id=self.first if instance is None else instance,**kw)['recall_observations']

    def record(self, **kw):
        opts=dict(kind='online',samples=[{'query':'SYNTHETIC_ALPHA'}],instance_id=self.first,
                  layer='L2',k=1,operation_id=self.op())
        opts.update(kw)
        return record(self.store,self.agent,self.scope,**opts)

    def test_macro_recall_is_per_query_not_micro_and_no_raw_query_persists(self):
        run=self.record(kind='evaluation',dataset_version='fixture-v1',samples=[
            {'query':'SYNTHETIC_ALPHA','expected_ids':[self.alpha,self.beta,self.alpha]},
            {'query':'SYNTHETIC_BETA','expected_ids':[self.beta]},
            {'query':'NOTHING','expected_ids':[]},
            {'query':'PRIVATE_QUERY','expected_ids':[]}])
        data=self.read()['evaluations'][0]
        self.assertEqual(data['run_id'],run['run_id'])
        self.assertEqual((data['sample_count'],data['omitted_empty_expected']), (2,2))
        self.assertEqual(data['macro_recall'],.75)
        self.assertEqual(data['items'][0]['denominator'],2)
        self.assertEqual(data['items'][0]['missing_ids'],[self.beta])
        self.assertNotIn(self.hidden,json.dumps(data))
        self.assertEqual((data['k'],data['layer'],data['dataset_version']), (1,'L2','fixture-v1'))
        saved='\n'.join(str(tuple(r)) for table in ('recall_observation_runs','recall_observation_samples','operations')
                         for r in self.store.db.execute('SELECT * FROM '+table))
        self.assertNotIn('NOTHING',saved)
        self.assertNotIn('SYNTHETIC_ALPHA',saved)
        self.assertNotIn('PRIVATE_QUERY',saved)

    def test_partly_unauthorized_labels_are_rejected_instead_of_shrinking_denominator(self):
        self.code('INPUT_INVALID', lambda: self.record(kind='evaluation',dataset_version='mixed-labels',
            samples=[{'query':'SYNTHETIC_ALPHA','expected_ids':[self.alpha,self.hidden]}]))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM recall_observation_runs').fetchone()[0],0)

    def test_native_rank_filters_private_results_before_k_and_deduplicates_replay(self):
        args=dict(operation_id=self.op(),samples=[{'query':'common signal'}])
        first=self.record(**args)
        self.assertEqual(first,self.record(**args))
        sample=json.loads(self.store.db.execute('SELECT ranked_ids_json FROM recall_observation_samples WHERE run_id=?',(first['run_id'],)).fetchone()[0])
        self.assertEqual(len(sample),1);self.assertIn(sample[0],(self.alpha,self.beta))
        self.assertNotIn(self.hidden,sample)
        self.assertEqual(self.read()['online']['queries'],1)
        self.code('OPERATION_REUSED',lambda:self.record(**dict(args,k=2)))
        self.code('DATASET_VERSION_CONFLICT',lambda:self._changed_dataset())

    def _changed_dataset(self):
        self.record(kind='evaluation',dataset_version='v1',samples=[{'query':'a','expected_ids':[self.alpha]}])
        self.record(kind='evaluation',dataset_version='v1',samples=[{'query':'b','expected_ids':[self.alpha]}])

    def test_query_commitments_use_a_private_key_and_preserve_replay_after_reopen(self):
        from seraph_platform.core import digest
        args=dict(operation_id=self.op(),kind='evaluation',dataset_version='keyed-v1',
                  samples=[{'query':'SYNTHETIC_ALPHA','expected_ids':[self.alpha]}])
        first=self.record(**args)
        row=self.store.db.execute('SELECT manifest_digest FROM recall_observation_runs WHERE id=?',
                                 (first['run_id'],)).fetchone()
        self.assertTrue(row[0].startswith('keyed-query/1:'))
        self.assertNotEqual(row[0],digest(args['samples']))
        key_path=self.path.with_name(self.path.name+'.observations')/'query.key'
        self.assertEqual(key_path.stat().st_mode & 0o777,0o600)
        self.assertEqual(key_path.parent.stat().st_mode & 0o777,0o700)
        self.assertEqual(len(key_path.read_bytes()),32)
        reopened=self.open_store()
        self.assertEqual(record(reopened,self.agent,self.scope,instance_id=self.first,k=1,layer='L2',**args),first)
        self.code('OPERATION_REUSED',lambda:self.record(**dict(args,
            samples=[{'query':'SYNTHETIC_BETA','expected_ids':[self.alpha]}])))
        self.code('DATASET_VERSION_CONFLICT',lambda:self.record(**dict(args,operation_id=self.op(),
            samples=[{'query':'SYNTHETIC_BETA','expected_ids':[self.alpha]}])))

    def test_missing_or_replaced_commitment_key_cannot_silently_reset_identity(self):
        self.record()
        key_path=self.path.with_name(self.path.name+'.observations')/'query.key'
        key=key_path.read_bytes()
        key_path.unlink()
        self.code('OBSERVATION_KEY_UNAVAILABLE',lambda:self.record())
        self.assertFalse(key_path.exists())
        key_path.write_bytes(b'z'*32);key_path.chmod(0o600)
        self.code('OBSERVATION_KEY_UNAVAILABLE',lambda:self.record())
        key_path.write_bytes(key)
        self.record()
        key_path.chmod(0o644)
        self.code('OBSERVATION_KEY_UNAVAILABLE',lambda:self.record())
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM recall_observation_runs').fetchone()[0],2)

    def test_legacy_replay_and_dataset_commitments_remain_compatible_without_rewriting_history(self):
        from seraph_platform.core import digest, encode
        # Construct a receipt with the exact pre-keyed format; no real historical
        # database is read or modified by this synthetic compatibility fixture.
        operation=self.op()
        samples=[{'query':'SYNTHETIC_ALPHA','expected_ids':[self.alpha]}]
        payload=dict(kind='evaluation',samples=samples,instance_id=self.first,
                     dataset_version='legacy-v1',k=1,layer='L2')
        receipt=dict(run_id=self.op(),kind='evaluation',sample_count=1,recorded_at=self.clock())
        def legacy_action():
            self.store.db.execute('INSERT INTO recall_observation_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (receipt['run_id'],self.scope,self.agent.principal_id,self.first,'evaluation','legacy-v1',
                 digest(samples),1,'L2',self.clock(),operation,'workbench'))
            self.store.db.execute('INSERT INTO recall_observation_samples VALUES (?,?,?,?,?)',
                (receipt['run_id'],self.scope,0,encode([self.alpha]),encode([self.alpha])))
            return receipt
        self.store._command(self.agent,self.scope,'write',operation,'recall.observation',payload,legacy_action)
        before=[tuple(row) for row in self.store.db.execute('SELECT * FROM operations WHERE operation_id=?',(operation,))]
        self.assertEqual(self.record(operation_id=operation,kind='evaluation',dataset_version='legacy-v1',samples=samples),receipt)
        directory=self.path.with_name(self.path.name+'.observations')
        self.assertFalse(directory.exists())
        self.assertEqual(before,[tuple(row) for row in self.store.db.execute('SELECT * FROM operations WHERE operation_id=?',(operation,))])
        current=self.record(kind='evaluation',dataset_version='legacy-v1',samples=samples)
        manifest=self.store.db.execute('SELECT manifest_digest FROM recall_observation_runs WHERE id=?',(current['run_id'],)).fetchone()[0]
        self.assertTrue(manifest.startswith('keyed-query/1:'))
        self.assertEqual(self.store.db.execute('SELECT manifest_digest FROM recall_observation_runs WHERE id=?',
            (receipt['run_id'],)).fetchone()[0],digest(samples))
        self.code('DATASET_VERSION_CONFLICT',lambda:self.record(kind='evaluation',dataset_version='legacy-v1',
            samples=[{'query':'SYNTHETIC_BETA','expected_ids':[self.alpha]}]))

    def test_commitment_files_are_never_created_by_reads_or_denied_recorders(self):
        directory=self.path.with_name(self.path.name+'.observations')
        self.read()
        self.assertFalse(directory.exists())
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read'])
        self.code('NOT_FOUND',lambda:self.record())
        self.assertFalse(directory.exists())

    def test_symlink_secret_and_unprotected_directory_are_rejected(self):
        self.record()
        directory=self.path.with_name(self.path.name+'.observations')
        key_path=directory/'query.key'
        original=key_path.read_bytes()
        target=directory/'synthetic.key'
        target.write_bytes(original);target.chmod(0o600)
        key_path.unlink();key_path.symlink_to(target)
        self.code('OBSERVATION_KEY_UNAVAILABLE',lambda:self.record())
        key_path.unlink();key_path.write_bytes(original);key_path.chmod(0o600)
        directory.chmod(0o755)
        self.code('OBSERVATION_KEY_UNAVAILABLE',lambda:self.record())
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM recall_observation_runs').fetchone()[0],1)

    def test_first_key_publication_failure_is_retryable_and_invalid_operations_create_nothing(self):
        from unittest.mock import patch
        directory=self.path.with_name(self.path.name+'.observations')
        for operation in (None,'',' padded','x'*201):
            self.code('INPUT_INVALID',lambda:self.record(operation_id=operation))
        self.assertFalse(directory.exists())
        with patch('seraph_platform.observation_privacy.os.fsync',side_effect=OSError('synthetic write failure')):
            self.code('OBSERVATION_KEY_UNAVAILABLE',lambda:self.record())
        self.assertEqual(list(directory.iterdir()),[])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM recall_observation_runs').fetchone()[0],0)
        self.record()
        self.assertEqual(len((directory/'query.key').read_bytes()),32)

    def test_separate_writer_connections_share_one_secret(self):
        from concurrent.futures import ThreadPoolExecutor
        other=self.open_store()
        operations=[self.op(),self.op()]
        def save(pair):
            store,operation=pair
            return record(store,self.agent,self.scope,kind='evaluation',instance_id=self.first,
                samples=[{'query':'SYNTHETIC_ALPHA','expected_ids':[self.alpha]}],
                dataset_version='concurrent-v1',operation_id=operation,k=1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(save,zip([self.store,other],operations)))
        self.assertEqual(len({row['run_id'] for row in results}),2)
        manifests={row[0] for row in self.store.db.execute('SELECT manifest_digest FROM recall_observation_runs')}
        self.assertEqual(len(manifests),1)
        self.assertEqual(len(list((self.path.with_name(self.path.name+'.observations')).iterdir())),1)

    def test_frozen_restore_reports_external_key_then_original_key_resumes_recording(self):
        import shutil
        from seraph_platform import PlatformStore, PlatformError
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.frozen_export import FrozenExport, DB
        from seraph_platform.frozen_restore import FrozenRestore
        first=self.record()
        maintenance=ScopeMaintenance(self.store)
        expected={}
        for scope in (self.scope,self.private):
            expected[scope]=maintenance.configure(self.admin,scope,frozen=True,expected_revision=0,
                reason='Synthetic observation snapshot',operation_id=self.op())['revision']
        bundle=self.path.parent/'observation-export'
        sealed=FrozenExport(self.store).create(self.admin,output_dir=bundle,
            expected_maintenance_revisions=expected,export_id='observation-fixture')
        dependency=sealed['recovery_dependencies']['query_observations']
        self.assertEqual(dependency['keyed_runs'],1)
        self.assertTrue(dependency['required_before_new_recording'])
        self.assertFalse(dependency['private_key_included'])
        target=self.path.parent/'observation-restored'
        restored=FrozenRestore().restore(bundle=bundle,output_dir=target,
            restore_id='observation-restore-fixture',confirm_restore=True)
        self.assertEqual(restored['recovery_dependencies']['query_observations'],dependency)
        from contextlib import closing
        with closing(PlatformStore(target/DB,clock=self.clock)) as store:
            self.assertEqual(snapshot(store,self.agent,self.scope)['recall_observations']['online']['queries'],1)
            ScopeMaintenance(store).configure(self.admin,self.scope,frozen=False,expected_revision=1,
                reason='Synthetic manual resume',operation_id=self.op())
            args=dict(kind='online',samples=[{'query':'SYNTHETIC_ALPHA'}],instance_id=self.first,k=1,operation_id=self.op())
            with self.assertRaises(PlatformError) as caught:
                record(store,self.agent,self.scope,**args)
            self.assertEqual(caught.exception.code,'OBSERVATION_KEY_UNAVAILABLE')
            # Model the existing operator boundary explicitly: restore the
            # separately backed-up original secret, never generate a new one.
            shutil.copytree(self.path.with_name(self.path.name+'.observations'),
                            (target/DB).with_name(DB+'.observations'))
            second=record(store,self.agent,self.scope,**args)
            self.assertNotEqual(second['run_id'],first['run_id'])
            self.assertNotIn('_observation_key_id',second)
            self.assertEqual(snapshot(store,self.agent,self.scope)['recall_observations']['online']['queries'],2)

    def test_feedback_denominator_and_half_open_periods(self):
        first=self.record();start=self.clock()
        self.clock.now+=10
        self.record(samples=[{'query':'absent'}])
        self.clock.now+=10
        self.record()
        first_vote=dict(run_id=first['run_id'],useful=True,operation_id=self.op())
        self.assertEqual(feedback(self.store,self.agent,self.scope,**first_vote),
                         feedback(self.store,self.agent,self.scope,**first_vote))
        stats=self.read()['online']
        self.assertEqual(stats['queries'],3)
        self.assertEqual(stats['nonempty_rate']['value'],2/3)
        self.assertEqual(stats['zero_result_rate']['value'],1/3)
        self.assertEqual(stats['useful_feedback_rate'],dict(numerator=1,denominator=1,value=1))
        self.assertEqual(stats['feedback_coverage']['value'],1/3)
        # A late vote never appears at the historical end boundary.
        old=self.read(start=start,end=start+10)['online']
        self.assertEqual(old['queries'],1)
        self.assertIsNone(old['useful_feedback_rate']['value'])
        later=self.read(start=start+10,end=self.clock()+1)
        self.assertEqual(later['online']['queries'],2)
        self.assertEqual(later['previous_online']['queries'],1)
        self.assertIsNone(later['previous_online']['useful_feedback_rate']['value'])
        self.assertEqual(sum(day['queries'] for day in later['online_trend_utc']),2)
        self.code('FEEDBACK_RECORDED',lambda:feedback(self.store,self.agent,self.scope,
            run_id=first['run_id'],useful=False,operation_id=self.op()))

    def test_owner_instance_scope_and_changed_evidence_hide_whole_runs(self):
        first=self.record()
        self.code('ACCESS_DENIED',lambda:self.record(instance_id=self.second))
        self.code('NOT_FOUND',lambda:record(self.store,self.agent,self.private,kind='online',
            samples=[{'query':'x'}],operation_id=self.op()))
        self.assertEqual(self.read(session=self.worker,instance=self.second)['online']['queries'],0)
        self.code('NOT_FOUND',lambda:feedback(self.store,self.worker,self.scope,run_id=first['run_id'],
            useful=True,operation_id=self.op()))
        self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',
            (self.alpha,1,self.scope,self.private_source,1))
        self.assertEqual(self.read()['online']['queries'],0)
        self.assertNotIn(first['run_id'],json.dumps(self.read()))
        self.code('NOT_FOUND',lambda:feedback(self.store,self.agent,self.scope,run_id=first['run_id'],
            useful=True,operation_id=self.op()))
        self.assertEqual(snapshot(self.store,self.admin,self.scope)['recall_observations']['online']['queries'],1)

    def test_ordinary_search_and_observation_reads_stay_read_only_and_empty_is_null(self):
        changes=self.store.db.total_changes
        Retrieval(self.store).search(self.agent,self.scope,query='SYNTHETIC_ALPHA')
        data=self.read()
        self.assertEqual(self.store.db.total_changes,changes)
        self.assertEqual(data['online']['queries'],0)
        self.assertIsNone(data['online']['zero_result_rate']['value'])
        self.assertEqual(data['evaluations'],[])
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read'])
        self.code('NOT_FOUND',lambda:self.record())

    def test_over_budget_only_hides_observation_metrics_and_does_not_block_recording(self):
        from unittest.mock import patch
        self.record();self.record()
        with patch('seraph_platform.recall_observations.MAX_RUNS', 1):
            full=snapshot(self.store,self.agent,self.scope,instance_id=self.first)
            self.assertEqual(full['recall_observations'],{'unavailable':'too_many_observations'})
            self.assertIn('graph_changes',full)
            self.record()

    def test_l3_labels_use_accepted_layer_membership_without_using_retrieval_hits(self):
        self.store.accept(self.admin,self.scope,self.alpha,assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,status='accepted',
            reason='synthetic label layer',operation_id=self.op())
        self.record(kind='evaluation',dataset_version='layer-v1',layer='L3',samples=[
            {'query':'SYNTHETIC_ALPHA','expected_ids':[self.alpha,self.beta]},
            {'query':'absent','expected_ids':[self.alpha]},
            {'query':'SYNTHETIC_BETA','expected_ids':[self.beta]}])
        data=self.read()['evaluations'][0]
        self.assertEqual(data['sample_count'],2)
        self.assertEqual(data['omitted_empty_expected'],1)
        self.assertEqual([row['denominator'] for row in data['items']],[1,1])
        self.assertEqual(data['macro_recall'],.5)

    def test_hidden_runs_do_not_consume_visible_sample_budget(self):
        from unittest.mock import patch
        # Previously visible operations lose evidence visibility later. Their
        # existence must not change even the availability of remaining metrics.
        self.record();self.record()
        self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',
            (self.alpha,1,self.scope,self.private_source,1))
        visible=self.record(samples=[{'query':'SYNTHETIC_BETA'}])
        with patch('seraph_platform.recall_observations.MAX_RUNS',1):
            data=self.read()
            self.assertEqual(data['online']['queries'],1)
            self.assertEqual(data['online_items'][0]['run_id'],visible['run_id'])

    def test_feedback_and_metrics_share_protected_revision_fence(self):
        run=self.record()
        self.store.revise_assertion(self.admin,self.scope,assertion_id=self.alpha,
            expected_revision=1,body={'text':'token=sk-'+'x'*40},
            source_id=self.shared,source_revision=1,reason='synthetic protection test',operation_id=self.op())
        self.assertEqual(self.read()['online']['queries'],0)
        self.code('NOT_FOUND',lambda:feedback(self.store,self.agent,self.scope,
            run_id=run['run_id'],useful=True,operation_id=self.op()))

    def test_no_labels_and_credential_validation_and_immutable_samples(self):
        self.code('INPUT_INVALID',lambda:self.record(samples=[{'query':'token=sk-'+'x'*40}]))
        self.code('INPUT_INVALID',lambda:self.record(kind='evaluation',dataset_version='bad private version',samples=[]))
        run=self.record(kind='evaluation',dataset_version='empty',samples=[{'query':'x','expected_ids':[]}])
        result=self.read()['evaluations'][0]
        self.assertIsNone(result['macro_recall']);self.assertEqual(result['sample_count'],0)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.db.execute('DELETE FROM recall_observation_samples WHERE run_id=?',(run['run_id'],))
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_previous_period_budget_does_not_hide_current_period(self):
        from unittest.mock import patch
        self.record(); self.record()
        self.clock.now += 10
        current = self.record()
        with patch('seraph_platform.recall_observations.MAX_RUNS',1):
            data = self.read(start=self.clock(),end=self.clock()+10)
        self.assertEqual(data['online']['queries'],1)
        self.assertEqual(data['online_items'][0]['run_id'],current['run_id'])
        self.assertIsNone(data['previous_online'])
        self.assertEqual(data['previous_unavailable'],'too_many_observations')
    def test_record_rejects_enclosing_transactions_without_sampling_stale_state(self):
        with self.store.transaction():
            self.code('OBSERVATION_CONTEXT',lambda:self.record())
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM recall_observation_runs').fetchone()[0],0)
