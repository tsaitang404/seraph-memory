"""Model adjustments retain identities, versions and evidence without granting writes."""
import copy,json,unittest
from seraph_platform import PlatformError
from seraph_platform.adjustment_proposals import SCHEMA,validate_proposal

class AdjustmentProposalTests(unittest.TestCase):
 def setUp(self):
  self.targets=[dict(kind='entity',id='host-one',revision=3,fields=dict(name='Host',description='Original',type_key='host',aliases=['old'],tags=['production'])),
   dict(kind='entity',id='host-two',revision=2,fields=dict(name='Other',description='',type_key='host')),
   dict(kind='entity',id='host-three',revision=1,fields=dict(name='Third',description='',type_key='host')),
   dict(kind='assertion',id='relation',revision=4,fields=dict(kind='fact',text='One runs two',subject_id='host-one',predicate='runs',object_entity_id='host-two',qualifiers={},polarity='positive'))]
  self.refs=['evidence-one','evidence-two']
 def change(self,patch=None,**kw):
  value=dict(target=dict(kind='entity',id='host-one',revision=3),patch={'description':'A grounded proposal'} if patch is None else patch,evidence_ids=['evidence-one'],reason='Synthetic adjustment',confidence=.99);value.update(kw);return value
 def parse(self,changes,raw=None):return validate_proposal(json.dumps(dict(schema=SCHEMA,changes=changes)) if raw is None else raw,targets=self.targets,evidence_ids=self.refs)
 def invalid(self,change):
  with self.assertRaises(PlatformError) as error:self.parse([change])
  self.assertEqual(error.exception.code,'ADJUSTMENT_PROPOSAL_INVALID')
 def test_normalized_proposals_are_detached_and_never_write_grants(self):
  before=copy.deepcopy(self.targets);change=self.change({'description':'Updated','add_aliases':['new','old'],'add_tags':['production','service']})
  result=self.parse([change]);item=result['changes'][0]
  self.assertEqual(item['state'],'low_impact_proposal');self.assertEqual(item['patch'],{'description':'Updated','add_aliases':['new'],'add_tags':['service']})
  self.assertFalse(item['automatic_write_authorized']);self.assertTrue(item['requires_semantic_check']);self.assertFalse(result['knowledge_changed']);self.assertFalse(result['model_confidence_is_authority'])
  result['changes'][0]['target']['id']='edited';self.assertEqual(change['target']['id'],'host-one');self.assertEqual(self.targets,before)
 def test_exact_unchanged_fields_and_existing_additions_are_no_change(self):
  for patch in ({},{'name':'Host','description':'Original'},{'add_aliases':['old'],'add_tags':['production']}):
   item=self.parse([self.change(patch,evidence_ids=[])])['changes'][0]
   self.assertEqual(item['state'],'no_change');self.assertEqual(item['patch'],{});self.assertFalse(item['requires_semantic_check'])
  self.assertEqual(self.parse([])['changes'],[])
 def test_high_impact_actions_never_become_automatic_from_high_confidence(self):
  for patch in ({'name':'Renamed'},{'type_key':'service'},{'merge_into_id':'host-two'},{'split_into_ids':['host-two','host-three']}):
   item=self.parse([self.change(patch,confidence=1)])['changes'][0]
   self.assertEqual(item['state'],'high_impact_proposal');self.assertFalse(item['automatic_write_authorized'])
  item=self.parse([self.change({'object_entity_id':'host-three'},target=dict(kind='assertion',id='relation',revision=4))])['changes'][0]
  self.assertEqual(item['state'],'high_impact_proposal')
 def test_stale_unknown_duplicate_targets_and_unknown_evidence_are_rejected(self):
  for target in (dict(kind='entity',id='missing',revision=3),dict(kind='entity',id='host-one',revision=2),dict(kind='entity',id='host-one',revision=True)):
   self.invalid(self.change(target=target))
  for refs in ([],['missing'],['evidence-one','evidence-one']):self.invalid(self.change(evidence_ids=refs))
  with self.assertRaises(PlatformError):self.parse([self.change(),self.change()])
 def test_identity_targets_and_mixed_destructive_patches_are_rejected(self):
  for patch in ({'merge_into_id':'missing'},{'merge_into_id':'host-one'},{'merge_into_id':'host-two','name':'Merged'},{'split_into_ids':['host-two','host-two']},{'split_into_ids':['host-two','missing']}):self.invalid(self.change(patch))
  self.invalid(self.change({'subject_id':'missing'},target=dict(kind='assertion',id='relation',revision=4)))
 def test_closed_contract_types_secrets_nonfinite_and_resource_budgets(self):
  for patch in ({'description':{'sql':'anything'}},{'aliases':['replacement']},{'add_tags':['x','x']},{'acceptance':'accepted'}):self.invalid(self.change(patch))
  for confidence in (True,float('nan'),float('inf'),-1,1.01):self.invalid(self.change(confidence=confidence))
  self.invalid(self.change(reason='token='+'synthetic-'*8));self.invalid(self.change(reason='x'*1501))
  raw='{"schema":"'+SCHEMA+'","schema":"'+SCHEMA+'","changes":[]}'
  with self.assertRaises(PlatformError):self.parse([],raw)
  with self.assertRaises(PlatformError):self.parse([], ' '*65537)
  with self.assertRaises(PlatformError):self.parse([self.change() for _ in range(51)])
 def test_missing_snapshot_field_does_not_mean_safe_default(self):
  self.invalid(self.change({'text':'Invented entity field'}))
  self.targets[0]['fields'].pop('aliases');self.invalid(self.change({'add_aliases':['invented']}))
 def test_snapshot_digest_binds_versions_and_evidence_even_for_no_change(self):
  first=self.parse([]);self.targets[0]['revision']=4;second=self.parse([])
  self.assertNotEqual(first['snapshot_digest'],second['snapshot_digest']);self.refs.append('evidence-three')
  self.assertNotEqual(second['snapshot_digest'],self.parse([])['snapshot_digest'])

 def test_structured_object_shape_can_switch_without_inventing_targets(self):
  target=dict(kind='assertion',id='relation',revision=4)
  v=self.parse([self.change({'object_value':{'type':'string','value':'service'}},target=target)])['changes'][0]
  self.assertEqual(v['patch'],{'object_value':{'type':'string','value':'service'}});self.assertEqual(v['state'],'high_impact_proposal');self.assertFalse(v['automatic_write_authorized'])
  self.targets[-1]['fields'].pop('object_entity_id');self.targets[-1]['fields']['object_value']={'type':'string','value':'service'}
  v=self.parse([self.change({'object_entity_id':'host-three'},target=target)])['changes'][0]
  self.assertEqual(v['patch'],{'object_entity_id':'host-three'});self.assertFalse(v['automatic_write_authorized'])
 def test_object_shape_change_rejects_both_null_unknown_and_unstructured_forms(self):
  target=dict(kind='assertion',id='relation',revision=4)
  for patch in ({'object_entity_id':'host-two','object_value':{'type':'string','value':'service'}},{'object_value':None},{'object_entity_id':'unknown'}):self.invalid(self.change(patch,target=target))
  self.targets[-1]['fields'].pop('subject_id');self.targets[-1]['fields'].pop('predicate')
  self.invalid(self.change({'object_value':{'type':'string','value':'service'}},target=target))
