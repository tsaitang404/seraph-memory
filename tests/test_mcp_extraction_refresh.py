"""Agent refresh tools schedule metadata independently from extraction/model work."""
import copy
from dataclasses import replace
import unittest
import test_mcp_extraction_aliases as fixtures
import test_mcp_record_output as raw_wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate, metadata


class ExtractionRefreshWireTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ExtractionAliasWireTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.h.h.enqueue();self.h.h.aliases(['Host B'])
    def rpc(self,name,args=None,**kw):return self.h.rpc(name,args,**kw)
    def test_actual_page_both_protocols_and_read_only_status_keep_names_out(self):
        dispatch=self.rpc('extraction_refresh_dispatch');self.assertEqual(dispatch['state'],'dispatched');status=self.rpc('extraction_refresh_run_one',dict(limit=1));self.assertEqual(status['state'],'succeeded');self.assertEqual(status['processed'],1);self.assertEqual(status['items'][0]['state'],'scheduled');self.assertFalse(status['model_called']);self.assertFalse(status['knowledge_changed']);self.assertNotIn('Host A',str(status));self.assertEqual(self.h.h.calls,[])
        before=list(self.f.store.db.iterdump());self.assertEqual(self.rpc('extraction_refresh_get',dict(job_id=dispatch['job_id'])),status);self.assertEqual(self.rpc('extraction_refresh_get',dict(job_id=dispatch['job_id']),version='2025-03-26'),status);self.assertEqual(list(self.f.store.db.iterdump()),before)
        self.assertTrue(metadata('extraction_refresh_get')['annotations']['readOnlyHint']);self.assertFalse(metadata('extraction_refresh_run_one')['annotations']['readOnlyHint'])
    def test_bad_response_is_observed_via_original_task_after_independent_commit(self):
        root=self.rpc('extraction_refresh_dispatch');name='extraction_refresh_run_one';original,description=self.f.service.tools[name]
        self.f.service.tools[name]=(lambda *a,**kw:dict(original(*a,**kw),knowledge_changed=True),description)
        try:
            result=raw_wire.RecordOutputTests.raw(self,name,dict(limit=1));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
        finally:self.f.service.tools[name]=(original,description)
        saved=self.rpc('extraction_refresh_get',dict(job_id=root['job_id']));self.assertEqual(saved['state'],'succeeded');self.assertEqual(len(self.f.store.db.execute("SELECT id FROM jobs WHERE kind='knowledge.extract'").fetchall()),2);self.assertEqual(self.h.h.calls,[])
    def test_contract_and_capabilities_expose_bound_metadata_and_permissions(self):
        root=self.rpc('extraction_refresh_dispatch');status=self.rpc('extraction_refresh_run_one');args=dict(scope_id=self.f.scope,job_id=root['job_id'])
        for change in (lambda v:v.update(model_called=True),lambda v:v.update(processed=0),lambda v:v.update(state='idle'),lambda v:v.update(items=v['items']*2),lambda v:v['items'][0].update(job_state='failed')):
            bad=copy.deepcopy(status);change(bad)
            with self.assertRaises(PlatformError):validate('extraction_refresh_get',bad,arguments=args)
        catalog={t['name']:t for t in self.f.service.descriptors()};self.assertEqual(catalog['extraction_refresh_run_one']['inputSchema']['properties']['limit']['maximum'],25)
        caps=self.rpc('memory_capabilities')
        for group in ('L1','L2'):self.assertTrue({'extraction_refresh_dispatch','extraction_refresh_run_one','extraction_refresh_get'}<={t['name'] for t in caps['groups'][group]})
        self.f.service.credentials=tuple(replace(c,permissions=frozenset({'read'})) for c in self.f.service.credentials)
        credential=self.f.service.authenticate('Bearer '+self.f.token);names={t['name'] for t in self.f.service.native_descriptors(credential,scope_id=self.f.scope)}
        self.assertIn('extraction_refresh_get',names);self.assertNotIn('extraction_refresh_dispatch',names);self.assertNotIn('extraction_refresh_run_one',names)
