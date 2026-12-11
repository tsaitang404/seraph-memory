"""Graph labels and view geometry are atomic scoped metadata, separate from knowledge."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform.tool_outputs import validate,metadata
from seraph_platform import PlatformError

class GraphStateOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.entity=self.h.entity
 def rpc(self,name,args=None,**kw):return self.h.rpc(name,args,**kw)
 def document(self):return dict(version=1,layout='manual',positions=[dict(id=self.entity,x=125,y=90)],regions=[dict(tag='host',x=100,y=80,radius=300,visible=True),dict(tag='production',x=150,y=80,radius=350,visible=False)],viewport=dict(zoom=1.2,x=20,y=10))
 def tags(self,**kw):
  args=dict(entity_id=self.entity,tags=[' HOST ','生产','host'],expected_revision=0,reason='Synthetic labels',operation_id='graph-state-tags');args.update(kw);return args
 def view(self,**kw):
  args=dict(document=self.document(),expected_revision=0,operation_id='graph-state-view');args.update(kw);return args
 def edit(self,**kw):
  args=dict(entity_id=self.entity,name='Changed graph node',description='Synthetic node description',type_key='service',tags=['Production'],expected_revision=1,expected_tags_revision=0,reason='Synthetic graph edit',operation_id='graph-state-edit');args.update(kw);return args
 def snapshot(self):return list(self.f.store.db.iterdump())
 def invalid(self,name,value,args=None):
  with self.assertRaises(PlatformError) as error:validate(name,value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_default_label_and_view_reads_are_exact_and_readonly(self):
  before=self.snapshot()
  self.assertEqual(self.rpc('graph_tags_get',dict(entity_id=self.entity)),dict(entity_id=self.entity,revision=0,tags=[]))
  self.assertEqual(self.rpc('graph_view_get'),dict(revision=0,value=None));self.assertEqual(self.snapshot(),before)
  for name in ('graph_tags_get','graph_view_get'):self.assertTrue(metadata(name)['annotations']['readOnlyHint'])
 def test_labels_canonicalize_reuse_revision_and_keep_old_receipt_without_knowledge(self):
  args=self.tags();first=self.rpc('graph_tags_set',args);self.assertEqual(first['tags'],['host','生产']);self.assertEqual(first['revision'],1)
  same=self.rpc('graph_tags_set',self.tags(tags=['host','生产'],expected_revision=1,operation_id='graph-state-same-tags'));self.assertEqual(same,first)
  self.rpc('graph_tags_set',self.tags(tags=[],expected_revision=1,operation_id='graph-state-clear'))
  before=self.snapshot();self.assertEqual(self.rpc('graph_tags_set',args,version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.rpc('graph_tags_get',dict(entity_id=self.entity))['tags'],[])
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0)
 def test_geometry_hidden_regions_positions_and_viewport_persist_separately_per_principal(self):
  args=self.view();first=self.rpc('graph_view_set',args);self.assertEqual(first['value'],self.document())
  numeric=self.document();numeric['positions'][0]['x']=125.0
  self.assertEqual(self.rpc('graph_view_set',self.view(document=numeric,expected_revision=1,operation_id='graph-state-numeric-noop')),first)
  changed=self.document();changed['regions'][0].update(visible=False,radius=400);changed['viewport']['zoom']=1.5
  second=self.rpc('graph_view_set',self.view(document=changed,expected_revision=1,operation_id='graph-state-changed'))
  self.assertEqual(second,dict(revision=2,value=changed));self.assertEqual(self.rpc('graph_view_get'),second)
  self.assertEqual(self.f.service.knowledge_views.view_get(self.f.owner,self.f.scope),dict(revision=0,value=None))
  before=self.snapshot();self.assertEqual(self.rpc('graph_view_set',args),first);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.rpc('graph_view_get')['revision'],2)
 def test_invalid_boolean_format_version_and_duplicate_positions_never_write(self):
  for mutate in ('version','position'):
   doc=self.document()
   if mutate=='version':doc['version']=True
   else:doc['positions']*=2
   before=self.snapshot();result=wire.RecordOutputTests.raw(self,'graph_view_set',self.view(document=doc))
   self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'INPUT_INVALID');self.assertEqual(self.snapshot(),before)
 def rollback(self,name,args,corrupt):
  original,description=self.f.service.tools[name]
  self.f.service.tools[name]=(lambda *a,**kw:corrupt(original(*a,**kw)),description);before=self.snapshot()
  try:
   result=wire.RecordOutputTests.raw(self,name,args);self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
   self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  return self.rpc(name,args)
 def test_metadata_source_and_noop_receipts_roll_back_on_typed_wrong_result(self):
  self.rollback('graph_tags_set',self.tags(),lambda value:dict(value,entity_id='wrong'))
  self.rpc('graph_view_set',self.view())
  value=self.rollback('graph_view_set',self.view(expected_revision=1,operation_id='graph-state-noop-rollback'),lambda value:dict(value,revision=2))
  self.assertEqual(value['revision'],1)
 def test_node_edit_atomically_updates_type_metadata_tags_and_keeps_old_history(self):
  def corrupt(value):
   value['entity']['description']='Typed but not actual committed description';return value
  args=self.edit();value=self.rollback('graph_entity_edit',args,corrupt)
  self.assertEqual((value['entity']['revision'],value['entity']['type_key'],value['tags']['revision']),(3,'service',1))
  self.assertEqual(value['tags']['tags'],['production'])
  self.assertEqual(self.rpc('entity_get',dict(entity_id=self.entity,entity_revision=1))['type_key'],'host')
  before=self.snapshot();self.assertEqual(self.rpc('graph_entity_edit',args),value);self.assertEqual(self.snapshot(),before)
 def test_node_noop_retains_versions_and_bad_read_shapes_are_rejected(self):
  current=self.rpc('entity_get',dict(entity_id=self.entity))
  value=self.rpc('graph_entity_edit',self.edit(name=current['name'],description=current['description'],type_key=current['type_key'],tags=[]))
  self.assertEqual((value['entity']['revision'],value['tags']['revision']),(1,0))
  default=self.rpc('graph_view_get');bad=copy.deepcopy(default);bad['revision']=1;self.invalid('graph_view_get',bad)
  tags=self.rpc('graph_tags_get',dict(entity_id=self.entity));bad=copy.deepcopy(tags);bad['tags']=['host'];self.invalid('graph_tags_get',bad)
 def test_accepted_node_type_still_requires_accept_and_stale_or_readonly_writes_fail(self):
  source=self.f.store.record_source(self.f.owner,self.f.scope,system='graph-state',external_id='accepted',content='Synthetic relationship evidence',operation_id='graph-state-source')
  claim=self.f.store.create_assertion(self.f.owner,self.f.scope,body=dict(text='Synthetic accepted node reference',subject_id=self.entity,predicate='enabled',object_value=dict(type='string',value='yes')),source_id=source['source_id'],source_revision=1,operation_id='graph-state-claim')['assertion_id']
  self.f.store.accept(self.f.owner,self.f.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='graph-state-accept')
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'graph_entity_edit',self.edit())['isError']);self.assertEqual(self.snapshot(),before)
  self.rpc('graph_view_set',self.view());before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'graph_view_set',self.view(operation_id='graph-state-stale'))['isError']);self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'graph_tags_set',self.tags())['isError']);self.assertEqual(self.snapshot(),before)
  for name in ('graph_tags_set','graph_view_set','graph_entity_edit'):self.assertFalse(metadata(name)['annotations']['readOnlyHint'])

 def test_exact_tag_history_both_protocols_is_read_only_and_request_bound(self):
  first=self.rpc('graph_tags_set',self.tags());self.rpc('graph_tags_set',self.tags(tags=[],expected_revision=1,operation_id='history-clear-tags'));before=self.snapshot()
  for version in ('2025-11-25','2025-03-26'):
   value=self.rpc('graph_tags_get',dict(entity_id=self.entity,tags_revision=1),version=version);self.assertEqual(value,first)
   self.assertEqual(self.rpc('graph_tags_get',dict(entity_id=self.entity,tags_revision=0),version=version)['revision'],0)
  self.assertEqual(self.snapshot(),before)
  with self.assertRaises(PlatformError):validate('graph_tags_get',first,arguments=dict(entity_id=self.entity,tags_revision=2))
  descriptor=next(t for t in self.f.service.descriptors() if t['name']=='graph_tags_get');self.assertEqual(descriptor['inputSchema']['properties']['tags_revision']['minimum'],0)
  self.assertTrue(wire.RecordOutputTests.raw(self,'graph_tags_get',dict(entity_id=' '+self.entity+' ',tags_revision=1))['isError'])

 def test_append_labels_both_protocols_preserves_union_and_returns_archived_receipt(self):
  self.rpc('graph_tags_set',self.tags());args=self.tags(tags=['Production','host'],expected_revision=1,operation_id='wire-label-append')
  first=self.rpc('graph_tags_append',args);self.assertEqual(first['previous_tags'],['host','生产']);self.assertEqual(first['tags'],['host','production','生产']);self.assertEqual(first['added_tags'],['production'])
  self.rpc('graph_tags_append',self.tags(tags=['manual'],expected_revision=2,operation_id='wire-label-next'))
  before=self.snapshot();self.assertEqual(self.rpc('graph_tags_append',args,version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.rpc('graph_tags_get',dict(entity_id=self.entity))['tags'],['host','manual','production','生产'])
 def test_append_output_faults_rollback_actual_source_revision_and_receipts(self):
  self.rpc('graph_tags_set',self.tags());args=self.tags(tags=['production'],expected_revision=1,operation_id='wire-label-append-invalid')
  self.rollback('graph_tags_append',args,lambda value:dict(value,previous_tags=[]))
  first=self.rpc('graph_tags_append',args)
  for change in (dict(changed=False),dict(revision=99),dict(tags=['production']),dict(added_tags=['host']),dict(previous_revision=0)):
   with self.assertRaises(PlatformError):validate('graph_tags_append',dict(first,**change),arguments=dict(scope_id=self.f.scope,**args))
 def test_append_capabilities_and_input_schema_expose_scoped_metadata_only(self):
  descriptor=next(t for t in self.f.service.descriptors() if t['name']=='graph_tags_append');self.assertEqual(descriptor['inputSchema']['properties']['expected_revision']['minimum'],0);self.assertEqual(descriptor['inputSchema']['properties']['tags']['minItems'],1);self.assertFalse(metadata('graph_tags_append')['annotations']['readOnlyHint'])
  caps=self.rpc('memory_capabilities')
  for group in ('L2','L3'):self.assertIn('graph_tags_append',{t['name'] for t in caps['groups'][group]})
