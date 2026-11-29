import copy
import unittest
import uuid
from seraph_platform.trilium_merge import plan
from seraph_platform.client import ClientError


class TriliumMergeTests(unittest.TestCase):
    def setUp(self):
        self.assertion = str(uuid.uuid4())
        self.base = {'schema':'seraph.trilium/1','entity_id':str(uuid.uuid4()),
            'entity':{'name':'Synthetic host','description':'Original description','type_key':'host'},
            'assertions':{self.assertion:{'body':{'text':'Synthetic relation','predicate':'uses',
                'subject_id':str(uuid.uuid4()),'qualifiers':{'region':'east','enabled':True}},'status':'accepted'}}}
        self.manual = '<p>人工补充 <strong>原样保留</strong><a href="#root/fixture">附件</a></p>'

    def compare(self, left=None, right=None, **kwargs):
        return plan(self.base,self.base if left is None else left,self.base if right is None else right,
                    manual_html=self.manual,**kwargs)

    def test_disjoint_edits_merge_and_do_not_mutate_inputs(self):
        left,right = copy.deepcopy(self.base),copy.deepcopy(self.base)
        left['entity']['name'] = 'Renamed host'
        right['entity']['description'] = '人工修订说明'
        before = copy.deepcopy((left,right))
        result = self.compare(left,right,remote_cas_verified=True)
        self.assertEqual((result['direction'],result['status']),('merge','proposal'))
        self.assertEqual(result['merged']['entity']['name'],'Renamed host')
        self.assertEqual(result['merged']['entity']['description'],'人工修订说明')
        self.assertEqual(result['manual_html'],self.manual)
        self.assertEqual((left,right),before)
        self.assertFalse(result['applied'])

    def test_same_field_changes_conflict_and_plain_etapi_push_is_blocked(self):
        left,right = copy.deepcopy(self.base),copy.deepcopy(self.base)
        left['entity']['name'],right['entity']['name'] = 'Platform','Trilium'
        result = self.compare(left,right)
        self.assertEqual(result['status'],'conflict')
        self.assertEqual(result['conflicts'],[{'path':'/entity/name','reason':'BOTH_CHANGED'}])
        self.assertEqual(self.compare(left)['blocker'],'REMOTE_COMPARE_AND_SET_REQUIRED')
        self.assertEqual(self.compare(right=right)['status'],'proposal')

    def test_noop_equal_changes_and_typed_json_values(self):
        self.assertEqual(self.compare()['status'],'unchanged')
        left,right = copy.deepcopy(self.base),copy.deepcopy(self.base)
        left['entity']['description'] = right['entity']['description'] = 'Same change'
        self.assertEqual(self.compare(left,right)['status'],'unchanged')
        self.assertTrue(self.compare(left,right)['baseline_advance_required'])
        right['assertions'][self.assertion]['body']['qualifiers']['enabled'] = 1
        self.assertEqual(self.compare(right=right)['direction'],'pull')

    def test_identity_type_new_assertion_and_missing_block_are_not_automatic(self):
        changed = copy.deepcopy(self.base)
        changed['entity_id'] = str(uuid.uuid4())
        with self.assertRaises(ClientError):
            self.compare(right=changed)
        changed = copy.deepcopy(self.base)
        changed['entity']['type_key'] = 'domain'
        self.assertEqual(self.compare(right=changed)['status'],'conflict')
        changed = copy.deepcopy(self.base)
        changed['assertions'][str(uuid.uuid4())] = copy.deepcopy(changed['assertions'][self.assertion])
        self.assertEqual(self.compare(right=changed)['status'],'review')
        changed['assertions'].pop(self.assertion)
        reasons = {x['reason'] for x in self.compare(right=changed)['review']}
        self.assertIn('MISSING_ASSERTION_NOT_A_DELETE',reasons)
        changed = copy.deepcopy(self.base)
        changed['assertions'][self.assertion]['status'] = 'retracted'
        self.assertEqual(self.compare(right=changed)['status'],'review')

    def test_invalid_documents_rejected(self):
        for change in ({'extra':'unsupported'}, {'entity_id':'not-an-identity'}, {'schema':'unknown'}):
            changed = {**self.base,**change}
            with self.assertRaises(ClientError):
                self.compare(right=changed)


if __name__ == '__main__':
    unittest.main()
