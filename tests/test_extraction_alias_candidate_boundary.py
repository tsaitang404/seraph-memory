"""Discovery hints cannot silently expand native extraction endpoint authority."""
import json
import unittest
import test_source_alias_candidates as fixtures
from test_model_transport import configuration
from seraph_platform.models import ModelConfiguration
from seraph_platform.extraction import Extraction


class ExtractionAliasBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.SourceAliasTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.entity=self.h.entity(['Host A']);self.source=self.h.source('Host A runs a service.')
        ModelConfiguration(self.f.store).configure(self.f.admin,self.f.scope,values=configuration(),expected_revision=0,reason='Synthetic extraction only',operation_id='alias-boundary-model')
    def extract(self,structured):
        outer=self
        class Transport:
            def language(self,config,*,instructions,content):
                request=json.loads(content);outer.assertEqual(request['entities'],[]);segment=request['segments'][0];quote=segment['text'];body={'text':quote}
                if structured:body.update(subject_id=outer.entity,predicate='runs',object_value=dict(type='string',value='service'))
                return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=body,evidence=dict(segment_id=segment['id'],quote=quote))]))
        api=Extraction(self.f.store,transport=Transport());api.enqueue(self.f.agent,self.f.scope,source_id=self.source['source_id'],source_revision=1,model_revision=1)
        return api.run_one(self.f.agent,self.f.scope)
    def test_discovered_alias_id_still_requires_explicit_extraction_identity_context(self):
        hints=self.h.get();self.assertEqual(hints['items'][0]['entity_id'],self.entity);before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entity_keys')]
        result=self.extract(True);self.assertEqual(result['state'],'succeeded');self.assertEqual(result['result']['ingested'],[]);self.assertEqual(result['result']['review'][0]['reason'],'ENTITY_ID_UNRESOLVED');self.assertEqual(result['result']['created_entities'],0)
        self.assertEqual([tuple(r) for r in self.f.store.db.execute('SELECT * FROM entity_keys')],before);self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)
    def test_unknown_identity_can_extract_text_only_without_creating_or_associating_entity(self):
        self.h.get();result=self.extract(False);self.assertEqual(result['state'],'succeeded');self.assertEqual(len(result['result']['ingested']),1);self.assertEqual(result['result']['created_entities'],0)
        assertion=self.f.store.get_assertion(self.f.agent,self.f.scope,result['result']['ingested'][0]['assertion_id']);self.assertNotIn('subject_id',assertion['body']);self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)
