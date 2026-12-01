"""Existing strong-key candidates only; synthetic sources, never identity creation."""
from unittest.mock import patch
from test_platform_core import PlatformCase
from seraph_platform.entity_identity import EntityIdentity

class SourceDomainCandidateTests(PlatformCase):
    def register(self,key):
        return self.store.create_entity(self.admin,self.scope,namespace='domain',external_key=key,type_key='domain',name=key,operation_id=self.op())
    def source(self,content):
        external=self.op()
        return {**self.store.record_source(self.admin,self.scope,system='fixture',external_id=external,content=content,operation_id=self.op()),'external_id':external}
    def inspect(self,source,**kw):
        return EntityIdentity(self.store).source_domain_candidates(self.admin,self.scope,source_id=source['source_id'],source_revision=source['revision'],**kw)
    def test_exact_normalized_mentions_reuse_ids_without_any_writes(self):
        a=self.register('Example.COM');b=self.register('例子.测试')
        source=self.source('Use https://EXAMPLE.com:443/path and 例子。测试. Also EXAMPLE.COM.')
        before=self.store.db.total_changes;r=self.inspect(source)
        self.assertEqual({i['entity_id'] for i in r['items']},{a['entity_id'],b['entity_id']})
        self.assertEqual(r['matched_entity_count'],2);self.assertFalse(r['registration_performed'])
        self.assertFalse(r['identity_verification_performed']);self.assertEqual(self.store.db.total_changes,before)
    def test_no_suffix_name_similarity_or_credential_line_matching(self):
        self.register('example.com');self.register('private.example')
        source=self.source('x.example.com not-example.com example_com\npassword: private.example\nUnknown new.example')
        before=self.store.db.total_changes;r=self.inspect(source)
        self.assertEqual(r['items'],[]);self.assertFalse(r['absence_proves_distinct_identity'])
        self.assertEqual(self.store.db.total_changes,before)
    def test_ambiguous_normalized_legacy_keys_are_not_offered_to_model(self):
        with patch('seraph_platform.entity_identity.registration_key',side_effect=lambda s,scope,n,key:(key,None)):
            self.register('EXAMPLE.COM');self.register('example.com')
        r=self.inspect(self.source('example.com'))
        self.assertEqual(r['items'],[]);self.assertEqual(r['ambiguous_key_count'],1)
        self.assertEqual(r['ambiguous_keys'][0]['matched_entity_count'],2)
    def test_limit_is_explicit_and_incomplete_inventory_refuses(self):
        self.register('a.example');self.register('b.example');source=self.source('a.example b.example')
        r=self.inspect(source,limit=1);self.assertTrue(r['truncated']);self.assertEqual(r['matched_entity_count'],2)
        with patch('seraph_platform.entity_identity.DOMAIN_SCAN_LIMIT',1):
            self.code('IDENTITY_NAMESPACE_LIMIT',lambda:self.inspect(source))
        self.code('INPUT_INVALID',lambda:self.inspect(source,limit=True))
    def test_archived_revision_is_exact_and_other_scope_cannot_read_it(self):
        self.register('a.example');source=self.source('a.example')
        next_source=self.store.record_source(self.admin,self.scope,system='fixture',external_id=source['external_id'],content='No domain here',expected_revision=1,operation_id=self.op())
        self.assertEqual(len(self.inspect(source)['items']),1);self.assertEqual(self.inspect(next_source)['items'],[])
        other=self.store.create_scope(self.admin,'Other source scope')
        self.code('NOT_FOUND',lambda:EntityIdentity(self.store).source_domain_candidates(self.admin,other,source_id=source['source_id'],source_revision=1))

    def test_automatic_l1_dispatch_pins_existing_domain_ids_and_revisions(self):
        import json
        from seraph_platform.worker import PipelineWorker,L1_SYSTEM
        from seraph_platform.models import ModelConfiguration
        from test_model_transport import configuration
        from test_pipeline_worker import PipelineTransport
        from seraph_platform.queue import JobQueue
        entity=self.register('service.example')
        ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=0,reason='Synthetic configuration',operation_id=self.op())
        self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id='domain-l1',content='SERVICE.EXAMPLE uses local storage.',operation_id=self.op())
        worker=PipelineWorker(self.store,transport=PipelineTransport());worker.dispatch(self.admin,self.scope)
        rows=self.store.db.execute("SELECT payload_json,input_versions_json FROM jobs WHERE kind='knowledge.extract'").fetchall()
        self.assertEqual(len(rows),1);self.assertEqual(json.loads(rows[0][0])['entity_ids'],[entity['entity_id']])
        self.assertIn({'type':'entity','id':entity['entity_id'],'revision':1},json.loads(rows[0][1]))
        worker.dispatch(self.admin,self.scope)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
        self.store.retype_entity(self.admin,self.scope,entity['entity_id'],type_key='service',expected_revision=1,reason='Changed identity metadata',operation_id=self.op())
        self.assertIsNone(JobQueue(self.store).claim(self.admin,self.scope,kinds=['knowledge.extract']))
