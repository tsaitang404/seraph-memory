import unittest
import json
from unittest.mock import patch
import test_trilium_pull as fixtures
from seraph_platform import PlatformStore
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_html import compose
from seraph_platform.models import ModelConfiguration
from seraph_platform.worker import PipelineWorker
from test_model_transport import configuration


class HTMLObservationTests(fixtures.TriliumPullTests):
    def html(self):
        return compose(self.note,manual_html='<p><strong>人工原文</strong><img src="api/attachments/fixture/image" /></p>',
                       entity_notes={self.entity:{'note_id':'unbound','label':'Friendly caption'}})

    def prepare_html(self, **changes):
        args = dict(mapping_id=self.mapping,expected_revision=2,raw_content=self.html(),
                    remote_revision='blob-v2',operation_id='html-observation')
        args.update(changes)
        return self.sync.prepare_html(self.session,self.scope,**args)

    def test_html_to_l3_keeps_exact_original_evidence_and_reopens(self):
        prepared = self.prepare_html()
        self.assertEqual(prepared,self.prepare_html())
        observation = self.sync.get_html_observation(self.session,self.scope,plan_id=prepared['plan_id'])
        self.assertEqual(observation['content'],self.html())
        reopened = PlatformStore(self.path)
        try:
            self.assertEqual(TriliumMapping(reopened).get_html_observation(self.session,self.scope,
                plan_id=prepared['plan_id'])['content'],self.html())
        finally:
            reopened.close()
        applied = self.apply_pull(prepared['plan_id'])
        source = self.store.get_source(self.session,self.scope,applied['source_id'],1)
        self.assertEqual(source['content'],self.html())
        self.assertEqual(source['content_hash'],prepared['observed_content_hash'])
        self.assertEqual(self.store.get_accepted(self.session,self.scope,self.fact)['body']['text'],'Corrected relation')

    def test_reused_operation_different_raw_format_cannot_replace_evidence(self):
        prepared = self.prepare_html()
        changed = self.html().replace('人工原文','人工原文 ')
        self.code('OPERATION_REUSED',lambda:self.prepare_html(raw_content=changed))
        self.assertEqual(self.sync.get_html_observation(self.session,self.scope,plan_id=prepared['plan_id'])['content'],self.html())

    def test_missing_template_unknown_link_and_failed_insert_leave_no_plan(self):
        count = self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0]
        self.code('TRILIUM_TEMPLATE_MISSING',lambda:self.prepare_html(raw_content='<p>Legacy manual only</p>'))
        self.code('TRILIUM_HTML_INVALID',lambda:self.prepare_html(raw_content=self.html().replace('#root/unbound','#root/unknown')))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0],count)

    def test_tampered_raw_observation_refuses_l3_apply(self):
        prepared = self.prepare_html()
        self.store.db.execute("UPDATE trilium_sync_html_observations SET content=content||'changed' WHERE plan_id=?",(prepared['plan_id'],))
        self.code('TRILIUM_OBSERVATION_CORRUPT',lambda:self.apply_pull(prepared['plan_id']))
        self.assertEqual(self.store.get_assertion(self.session,self.scope,self.fact)['current_revision'],1)

    def test_manual_region_dispatches_as_candidate_l2_not_a_second_l3_source(self):
        ModelConfiguration(self.store).configure(self.session,self.scope,values=configuration(),expected_revision=0,
            reason='Synthetic model config',operation_id='model-config')
        prepared = self.prepare_html()
        applied = self.apply_pull(prepared['plan_id'])
        source = self.store.db.execute('SELECT * FROM sources WHERE id=?',(applied['manual_source_id'],)).fetchone()
        self.assertEqual(source['system'],'trilium.manual/1')
        from seraph_platform.trust import EvidenceTrust
        trust = EvidenceTrust(self.store)
        self.assertEqual(trust.lineage(self.scope,applied['source_id'],1)['roots'],
                         trust.lineage(self.scope,applied['manual_source_id'],1)['roots'])
        class ManualModel:
            def language(self,values,*,instructions,content):
                text = json.loads(content)['source']
                quote = '人工原文'
                start = text.index(quote)
                return json.dumps({'schema':'seraph.extraction/1','facts':[{'body':{'text':quote},
                    'evidence':{'start':start,'end':start+len(quote),'quote':quote}}]})
        worker = PipelineWorker(self.store,transport=ManualModel())
        worker.dispatch(self.session,self.scope)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
        result = worker.extraction.run_one(self.session,self.scope)
        self.assertEqual(result['state'],'succeeded')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],1)
        candidate = result['result']['ingested'][0]['assertion_id']
        self.code('NOT_FOUND',lambda:self.store.get_accepted(self.session,self.scope,candidate))

    def test_manual_only_note_change_acknowledges_without_l3_edit(self):
        raw = compose(self.document,manual_html='<p>New manual paragraph</p>')
        prepared = self.prepare_html(raw_content=raw)
        self.assertEqual(prepared['plan']['status'],'unchanged')
        result = self.sync.acknowledge(self.session,self.scope,plan_id=prepared['plan_id'],expected_revision=2,operation_id='manual-only-ack')
        self.assertIsNotNone(result['manual_source_id'])
        self.assertEqual(self.store.get_assertion(self.session,self.scope,self.fact)['current_revision'],1)
        self.assertEqual(self.store.get_entity(self.session,self.scope,self.entity)['current_revision'],1)

    def test_unconfigured_model_preserves_manual_event_for_later_dispatch(self):
        prepared = self.prepare_html()
        applied = self.apply_pull(prepared['plan_id'])
        worker = PipelineWorker(self.store)
        self.assertEqual(worker.dispatch(self.session,self.scope)['reason'],'MODEL_UNCONFIGURED')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pipeline_cursors').fetchone()[0],0)
        ModelConfiguration(self.store).configure(self.session,self.scope,values=configuration(),expected_revision=0,
            reason='Later synthetic config',operation_id='later-model')
        worker.dispatch(self.session,self.scope)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
        self.assertIsNotNone(applied['manual_source_id'])

    def test_final_baseline_failure_rolls_back_manual_source_with_l3_changes(self):
        prepared = self.prepare_html()
        sources = self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        with patch.object(self.sync,'_append',side_effect=RuntimeError('Synthetic baseline failure')):
            with self.assertRaises(RuntimeError):
                self.apply_pull(prepared['plan_id'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],sources)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM sources WHERE system='trilium.manual/1'").fetchone()[0],0)
        self.assertEqual(self.store.get_assertion(self.session,self.scope,self.fact)['current_revision'],1)
        self.assertEqual(self.store.get_entity(self.session,self.scope,self.entity)['current_revision'],1)
        self.assertIsNotNone(self.apply_pull(prepared['plan_id'])['manual_source_id'])


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(HTMLObservationTests(name) for name in HTMLObservationTests.__dict__ if name.startswith('test_'))


if __name__ == '__main__':
    unittest.main()
