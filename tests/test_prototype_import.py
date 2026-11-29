"""Offline snapshot boundary checks; no SSH, API calls or live database."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('prototype_export',Path(__file__).resolve().parents[1]/'scripts/export_prototype.py')
module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class SnapshotImportTests(unittest.TestCase):
    def test_fact_notes_without_a_live_database_fact_are_not_lost(self):
        raw={'facts':[],'entities':[],'relations':[],'note_map':[], 'notes':{
            'old-fact-note':{'noteId':'old-fact-note','title':'Old fact','type':'text','content':'Historical source remains',
             'parentNoteIds':['3ErVow83xDos'],'attributes':[{'type':'label','name':'syncKey','value':'999'}]}}}
        result=module.transform(raw)
        self.assertEqual(result['dataset']['report']['orphanFactNotes'],1)
        self.assertEqual(result['memories'][0]['noteId'],'old-fact-note')
        self.assertTrue(result['memories'][0]['sourceFactMissing'])

    def test_credentials_are_excluded_and_opaque_values_masked(self):
        self.assertNotIn('example-password',module.redact('密码：example-password')[0])
        self.assertNotIn('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef',module.redact('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef')[0])
        self.assertEqual(module.redact('<p>Twikoo 使用 R2</p>')[0],'Twikoo 使用 R2')

    def test_identity_evidence_and_projection_direction_are_preserved(self):
        raw={'facts':[{'fact_id':1,'content':'A uses B','trust_score':0.5}],
             'entities':[{'entity_id':1,'name':'A','entity_type':'service'}, {'entity_id':2,'name':'B','entity_type':'resource'}],
             'relations':[{'relation_id':7,'source_entity':1,'relation':'uses','target_entity':2,'fact_id':1}],
             'note_map':[], 'notes':{
                 'n1':{'noteId':'n1','title':'A','type':'text','content':'Service A','parentNoteIds':[],
                       'attributes':[{'type':'label','name':'syncKey','value':'1'}]},
                 'n2':{'noteId':'n2','title':'B','type':'text','content':'Resource B','parentNoteIds':[],
                       'attributes':[{'type':'label','name':'syncKey','value':'2'},
                                     {'attributeId':'edge','type':'relation','name':'uses','value':'n1'}]},
             }}
        result=module.transform(raw)
        edges=[m for m in result['memories'] if m['core']]
        self.assertEqual(len(result['entities']),2)
        self.assertEqual(len(edges),1)
        self.assertEqual(edges[0]['subject'],'entity:1')
        self.assertEqual(len(edges[0]['evidence']),2)
        self.assertTrue(edges[0]['evidence'][1]['projectionDirectionMismatch'])
        self.assertTrue(all(m['status']=='candidate' for m in result['memories']))
        self.assertTrue(all(not m['pinned'] for m in result['memories']))
        self.assertEqual(next(e for e in result['entities'] if e['id']=='entity:1')['noteId'],'n1')


if __name__=='__main__': unittest.main()
