"""Untrusted inventory data yields scoped hints, never identity authorization."""
import html
import json
import unittest
from seraph_platform.resource_evidence import scoped_evidence


def note(key,title,raw,attrs=None):
    return {'noteId':key,'title':title,'type':'text','attributes':attrs or [],
        'content':'<h2>原始盘点记录</h2><p>Snapshot only</p><pre><code>'+html.escape(json.dumps(raw))+'</code></pre>'}


class ResourceEvidenceTests(unittest.TestCase):
    def fixtures(self):
        zone=note('zone','Zone · example.invalid',{'id':'a'*32,'name':'example.invalid'})
        dns=note('dns','DNS · A app.example.invalid',{'id':'b'*32,'type':'A','name':'app.example.invalid','content':'192.0.2.1'},
            [{'type':'relation','name':'所属域名','value':'zone'}])
        account=note('account','账户 · Example',{'id':'c'*32,'name':'Example'})
        worker=note('worker','Worker · my-worker',{'id':'my-worker','api_key':'synthetic-must-not-export'},
            [{'type':'relation','name':'所属账户','value':'account'}])
        return [zone,dns,account,worker]
    def results(self,notes):return {item['note_id']:item for item in scoped_evidence(notes)}

    def test_scoped_keys_and_no_payload_or_credential_export(self):
        result=self.results(self.fixtures())
        self.assertTrue(all(item['status']=='SCOPED_INVENTORY_HINT' for item in result.values()))
        self.assertEqual(result['dns']['scope_evidence'][0]['note_id'],'zone')
        self.assertEqual(result['worker']['scope_evidence'][0]['note_id'],'account')
        self.assertNotIn('synthetic-must-not-export',json.dumps(result))
        self.assertTrue(all(not item['binding_approved'] and item['snapshot_only'] for item in result.values()))

    def test_same_worker_name_in_different_accounts_is_distinct(self):
        first=self.fixtures();one=self.results(first)['worker']['resource_key_sha256']
        first[2]=note('account','账户 · Other',{'id':'d'*32})
        self.assertNotEqual(one,self.results(first)['worker']['resource_key_sha256'])

    def test_same_record_id_in_different_zones_is_distinct(self):
        first=self.fixtures();one=self.results(first)['dns']['resource_key_sha256']
        first[0]=note('zone','Zone · example.invalid',{'id':'d'*32,'name':'example.invalid'})
        self.assertNotEqual(one,self.results(first)['dns']['resource_key_sha256'])

    def test_missing_scope_or_wrong_anchor_type_fails_closed(self):
        items=self.fixtures();items[1]['attributes']=[]
        self.assertEqual(self.results(items)['dns']['status'],'SCOPE_UNRESOLVED')
        items[1]['attributes']=[{'type':'relation','name':'所属域名','value':'account'}]
        self.assertEqual(self.results(items)['dns']['status'],'SCOPE_UNRESOLVED')

    def test_conflicting_direct_scope_is_not_overridden_by_link(self):
        items=self.fixtures();items[1]=note('dns','DNS · A app.example.invalid',
            {'id':'b'*32,'type':'A','name':'app.example.invalid','zone_id':'e'*32},items[1]['attributes'])
        self.assertEqual(self.results(items)['dns']['status'],'SCOPE_CONFLICT')

    def test_code_outside_inventory_heading_is_not_own_resource_identity(self):
        items=self.fixtures();items[1]['content']='<h2>Instructions</h2><pre>{"id":"'+('b'*32)+'"}</pre>'
        self.assertEqual(self.results(items)['dns']['status'],'INVENTORY_MISSING')

    def test_duplicate_json_keys_nonfinite_multiple_blocks_and_incomplete_code_fail(self):
        for body,expected in (('<pre>{"id":"one","id":"two"}</pre>','INVENTORY_INVALID'),
                ('<pre>{"id":NaN}</pre>','INVENTORY_INVALID'),('<pre>{}</pre><pre>{}</pre>','INVENTORY_AMBIGUOUS'),
                ('<pre>{}','INVENTORY_INVALID')):
            items=self.fixtures();items[1]['content']='<h2>原始盘点记录</h2>'+body
            self.assertEqual(self.results(items)['dns']['status'],expected)

    def test_title_mismatch_and_type_conflict_do_not_yield_keys(self):
        items=self.fixtures();items[1]['title']='DNS · A another.example.invalid'
        self.assertEqual(self.results(items)['dns']['status'],'RESOURCE_TITLE_CONFLICT')
        items=self.fixtures();items[1]['attributes'].append({'type':'label','name':'entityType','value':'domain'})
        self.assertEqual(self.results(items)['dns']['status'],'TYPE_CONFLICT')

    def test_sibling_heading_ends_inventory_and_duplicate_note_ids_rejected(self):
        items=self.fixtures();items[1]['content']+='<h2>Example only</h2><pre>{"id":"wrong"}</pre>'
        self.assertEqual(self.results(items)['dns']['status'],'SCOPED_INVENTORY_HINT')
        with self.assertRaises(ValueError):scoped_evidence([items[0],items[0]])
