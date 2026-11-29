import copy
import unittest
from seraph_platform.current_resource_evidence import reconcile
import test_resource_evidence as fixtures


class CurrentEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.notes=fixtures.ResourceEvidenceTests().fixtures()
        self.when='2026-11-29T14:00:00+00:00'
        page={'page':1,'total_pages':1,'count':1,'total_count':1}
        self.scopes={'observed_at':self.when,'read_only':True,'complete':True,
            'accounts':[{'id':'c'*32,'name':'Account'}],
            'zones':[{'id':'a'*32,'name':'example.invalid','account_id':'c'*32}],
            'pagination':{'accounts':[page],'zones':[page]}}
        self.resources={'observed_at':self.when,'read_only':True,'dns_complete':True,'accounts_and_zones_complete':True,
            'account_ids':['c'*32],'zone_ids':['a'*32],'workers':[],
            'records':[{'id':'b'*32,'name':'app.example.invalid','type':'A','zone_id':'a'*32,'account_id':'c'*32}],
            'pagination':[dict(page,zone_id='a'*32)]}
        self.checks={'observed_at':self.when,'read_only':True,'result':[{'id':'my-worker','account_id':'c'*32,'observed':False,'http_status':403}]}
    def run_review(self):
        return {row['note_id']:row for row in reconcile(self.notes,self.scopes,self.resources,self.checks)['items']}

    def test_missing_snapshot_scope_is_added_only_as_current_observation(self):
        self.notes[1]['attributes']=[]
        row=self.run_review()['dns']
        self.assertEqual(row['snapshot_status'],'SCOPE_UNRESOLVED');self.assertIsNone(row['snapshot_resource_key_sha256'])
        self.assertEqual(row['current_status'],'CURRENT_DNS_MATCH');self.assertTrue(row['current_resource_key_sha256'])
        self.assertFalse(row['snapshot_rewritten']);self.assertFalse(row['binding_approved'])

    def test_permission_denial_and_empty_list_never_mean_worker_deleted(self):
        row=self.run_review()['worker'];self.assertEqual(row['current_status'],'WORKER_ACCESS_DENIED')
        self.assertIsNone(row['current_resource_key_sha256'])
        self.checks=None
        self.assertEqual(self.run_review()['worker']['current_status'],'WORKER_IDENTITY_UNVERIFIED')

    def test_current_name_or_type_change_does_not_match_by_id_alone(self):
        self.resources['records'][0]['name']='other.example.invalid'
        self.assertEqual(self.run_review()['dns']['current_status'],'CURRENT_DNS_METADATA_CONFLICT')

    def test_conflicting_snapshot_scope_is_not_rewritten(self):
        self.notes[0]['content']=self.notes[0]['content'].replace('a'*32,'d'*32)
        row=self.run_review()['dns'];self.assertEqual(row['current_status'],'CURRENT_DNS_SCOPE_CONFLICT')
        self.assertIsNone(row['current_resource_key_sha256'])

    def test_two_scopes_with_same_record_id_require_review(self):
        self.notes[1]['attributes']=[]
        self.scopes['zones'].append({'id':'d'*32,'name':'other.invalid','account_id':'c'*32})
        self.scopes['pagination']['zones']=[{'page':1,'total_pages':1,'count':2,'total_count':2}]
        self.resources['zone_ids'].append('d'*32)
        self.resources['records'].append(dict(self.resources['records'][0],zone_id='d'*32))
        self.resources['pagination'].append(dict(self.resources['pagination'][0],zone_id='d'*32))
        self.assertEqual(self.run_review()['dns']['current_status'],'CURRENT_DNS_SCOPE_AMBIGUOUS')

    def test_partial_pagination_or_wrong_account_is_not_negative_evidence(self):
        self.resources['pagination'][0]['total_pages']=2
        with self.assertRaises(ValueError):self.run_review()
        self.setUp();self.resources['records'][0]['account_id']='d'*32
        with self.assertRaises(ValueError):self.run_review()

    def test_dns_content_and_secret_fields_are_not_accepted_as_observation_metadata(self):
        self.resources['records'][0]['content']='synthetic-secret-do-not-copy'
        with self.assertRaises(ValueError):self.run_review()

    def test_observation_and_snapshot_are_not_mutated(self):
        before=copy.deepcopy([self.notes,self.scopes,self.resources,self.checks]);self.run_review()
        self.assertEqual(before,[self.notes,self.scopes,self.resources,self.checks])
