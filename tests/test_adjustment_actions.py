"""Mixed proposals stay whole and never inherit a low-impact execution path."""
import unittest
from seraph_platform.adjustment_actions import classify
from seraph_platform import PlatformError

class ActionRoutingTests(unittest.TestCase):
 def test_combined_high_and_low_fields_are_one_high_impact_decision(self):
  value=classify('entity',dict(name='New',description='Explanation',add_tags=['host'],add_aliases=['Alias']))
  self.assertEqual(value['impact'],'high');self.assertEqual(value['workflows'],('entity.rename','entity.describe','entity.tags_append','entity.aliases_append'))
 def test_type_and_name_require_both_native_workflows_in_stable_order(self):
  a=classify('entity',dict(type_key='host',name='Name'));b=classify('entity',dict(name='Name',type_key='host'))
  self.assertEqual(a,b);self.assertEqual(a,dict(impact='high',workflows=('entity.rename','entity.retype')))
 def test_merge_split_cannot_hide_other_changes(self):
  for field in ('merge_into_id','split_into_ids'):
   self.assertEqual(classify('entity',{field:'existing'})['impact'],'high')
   for extra in ({'description':'new'},{'add_tags':['x']},{'name':'new'}):
    with self.assertRaises(PlatformError):classify('entity',{field:'existing',**extra})
 def test_assertion_text_time_and_endpoint_changes_share_native_revision_path(self):
  for patch in ({'text':'new'},{'valid_until':None},{'subject_id':'id'},{'predicate':'uses','object_entity_id':'target'}):
   self.assertEqual(classify('assertion',patch),dict(impact='high',workflows=('knowledge.revise',)))
 def test_only_additive_metadata_and_description_use_existing_low_path(self):
  self.assertEqual(classify('entity',dict(description='new',add_tags=['tag'],add_aliases=['alias'])),dict(impact='low',workflows=('entity.describe','entity.tags_append','entity.aliases_append')))
  self.assertEqual(classify('assertion',{}),dict(impact='none',workflows=()))
 def test_unknown_fields_and_wrong_target_fail_without_silent_partial_dispatch(self):
  for kind,patch in [('entity',{'description':'safe','accept':True}),('assertion',{'name':'wrong'}),('other',{}),('entity',[])]:
   with self.assertRaises(PlatformError):classify(kind,patch)
