"""Synthetic-only legacy migration; all files stay in repository-owned scratch."""
import copy
from concurrent.futures import ThreadPoolExecutor
import threading
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform import PlatformStore, Session, PlatformError, JobQueue
from seraph_platform.importer import OfflineImporter, read_legacy_sqlite


def fixture():
    return {'entities':[
        {'entity_id':1,'name':'Service','entity_type':'service','aliases':'Svc','description':'Human description','noteId':'entity-note'},
        {'entity_id':2,'name':'Host','entity_type':'host'}],
        'facts':[{'fact_id':1,'content':'Service uses Host','trust_score':.99,'category':'general','tags':'fixture'}],
        'relations':[{'relation_id':1,'source_entity':1,'target_entity':2,'relation':'uses','fact_id':1}],
        'fact_entities':[{'fact_id':1,'entity_id':1}],
        'note_map':[{'note_id':'fact-note','fact_id':1}],
        'notes':[
            {'noteId':'entity-note','title':'Service','type':'text','content':'<p>Human <b>text</b></p>',
             'parentNoteIds':['p1'],'attributes':[{'type':'label','name':'entityId','value':'1'}]},
            {'noteId':'fact-note','title':'Fact','type':'text','content':'<p>Service uses Host</p>','parentNoteIds':['p2'],'attributes':[]},
        ]}


class ImporterTests(unittest.TestCase):
    def setUp(self):
        scratch=ROOT/'artifacts/offline-import-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'target.db';self.store=PlatformStore(self.path);self.addCleanup(self.store.close)
        identity=self.store.bootstrap('Local','Owner');self.session=Session(identity['principal_id'])
        self.scope=self.store.create_scope(self.session,'isolated');self.importer=OfflineImporter(self.store)

    def apply(self,data=None,instance='fixture-instance'):
        return self.importer.import_data(self.session,self.scope,instance_id=instance,data=fixture() if data is None else data)

    def code(self,code,action):
        with self.assertRaises(PlatformError) as exc:action()
        self.assertEqual(exc.exception.code,code)

    def test_persistent_id_note_mappings_metadata_and_no_acceptance(self):
        result=self.apply();batch=result['batch_id']
        self.assertEqual(result['counts'],{'input':8,'imported':8})
        self.assertTrue(result['accounted']);self.assertTrue(result['unchanged']);self.assertTrue(result['source_records_verified'])
        e=self.importer.mappings(self.session,batch,'entity',1)[0]['entity_id']
        self.assertEqual(self.store.get_entity(self.session,self.scope,e)['description'],'Human description')
        self.assertEqual(self.importer.note_mappings(self.session,batch,'entity-note')[0]['entity_id'],e)
        fact=self.importer.mappings(self.session,batch,'fact',1)[0]['assertion_id']
        self.assertEqual(self.importer.note_mappings(self.session,batch,'fact-note')[0]['assertion_id'],fact)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
        raw=self.importer.items(self.session,batch,include_record=True)['items']
        self.assertEqual(next(r['record']['aliases'] for r in raw if r['kind']=='entity' and r['legacy_id']=='1'),'Svc')
        self.assertIn('<b>text</b>',next(r['record']['content'] for r in raw if r['kind']=='note' and r['legacy_id']=='entity-note'))
        other=PlatformStore(self.path)
        try:self.assertEqual(OfflineImporter(other).mappings(self.session,batch,'fact',1)[0]['assertion_id'],fact)
        finally:other.close()

    def test_idempotent_reordered_import_does_not_create_operations_or_objects(self):
        first=self.apply();before=self.store.db.total_changes
        data=fixture();data['entities'].reverse();data['notes'].reverse()
        second=self.apply(data)
        self.assertEqual(first,second);self.assertEqual(self.store.db.total_changes,before)
        self.code('IMPORT_SOURCE_CHANGED',lambda:self.apply({**fixture(),'facts':[{'fact_id':1,'content':'Changed'}]}))

    def test_clone_note_paths_reuse_note_id_and_preserve_both_rows(self):
        data=fixture();clone=copy.deepcopy(data['notes'][0]);clone['parentNoteIds']=['another-parent'];data['notes'].append(clone)
        result=self.apply(data)
        self.assertEqual(result['trilium_notes'],2)
        self.assertEqual(result['counts']['excluded'],1)
        metadata=json.loads(self.store.db.execute('SELECT metadata_json FROM trilium_notes WHERE note_id=?',('entity-note',)).fetchone()[0])
        self.assertEqual(len(metadata['variants']),2)
        self.assertEqual(len(self.importer.note_mappings(self.session,result['batch_id'],'entity-note')),1)

    def test_conflicting_duplicate_ids_rejected_before_any_import(self):
        data=fixture();data['entities'].append({**data['entities'][0],'name':'Other identity'})
        self.code('IMPORT_DUPLICATE_CONFLICT',lambda:self.apply(data))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM import_batches').fetchone()[0],0)

    def test_missing_references_and_ambiguous_note_are_accounted_for_review(self):
        data=fixture();data['relations'][0]['target_entity']=999
        data['notes'][0]['attributes']=[{'type':'label','name':'syncKey','value':'1'}]
        result=self.apply(data)
        self.assertEqual(result['counts']['review'],2)
        self.assertTrue(result['accounted'])
        self.assertIn('MISSING_ENTITY',result['review_reasons']);self.assertIn('UNCLASSIFIED_SYNC_KEY',result['review_reasons'])
        self.assertEqual(len(self.importer.mappings(self.session,result['batch_id'],'note','entity-note')),1)

    def test_shared_relation_has_all_legacy_refs_and_multiple_sources(self):
        data=fixture();data['facts'].append({'fact_id':2,'content':'Second independent legacy row'})
        data['relations'].append({**data['relations'][0],'relation_id':2,'fact_id':2})
        result=self.apply(data);batch=result['batch_id']
        one=self.importer.mappings(self.session,batch,'relation',1)[0]['assertion_id']
        two=self.importer.mappings(self.session,batch,'relation',2)[0]['assertion_id']
        self.assertEqual(one,two)
        self.assertEqual(len(self.store.get_assertion(self.session,self.scope,one)['evidence']),4)

    def test_long_fact_chunks_keep_original_archive_and_note_binding(self):
        data=fixture();data['facts'][0]['content']='A'*16000+'B'*12000
        result=self.apply(data);refs=self.importer.mappings(self.session,result['batch_id'],'fact',1)
        self.assertEqual(len(refs),2)
        self.assertEqual(''.join(self.store.get_assertion(self.session,self.scope,r['assertion_id'])['body']['text'] for r in refs),data['facts'][0]['content'])
        self.assertEqual(len(self.importer.note_mappings(self.session,result['batch_id'],'fact-note')),2)

    def test_nonempty_scope_refused(self):
        self.store.record_source(self.session,self.scope,system='existing',external_id='1',content='Retain',operation_id='existing')
        self.code('IMPORT_SCOPE_NOT_EMPTY',lambda:self.apply())
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM import_batches').fetchone()[0],0)

    def test_rollback_withdraws_only_import_scope_cancels_unstarted_jobs_and_preserves_history(self):
        other=self.store.create_scope(self.session,'other')
        original=self.store.record_source(self.session,other,system='existing',external_id='1',content='untouched',operation_id='other')
        result=self.apply();batch=result['batch_id'];key=self.importer.mappings(self.session,batch,'fact',1)[0]['assertion_id']
        queue=JobQueue(self.store);queue.dispatch(self.session,self.scope,consumer='test.v1',event_types=['source.recorded'])
        before=self.store.db.execute('SELECT COUNT(*) FROM assertion_revisions').fetchone()[0]
        rolled=self.importer.rollback(self.session,batch)
        self.assertEqual(rolled['state'],'rolled_back');self.assertTrue(rolled['accounted'])
        self.code('SCOPE_ROLLED_BACK',lambda:self.store.get_assertion(self.session,self.scope,key))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_revisions').fetchone()[0],before)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE state!='cancelled'").fetchone()[0],0)
        self.assertEqual(self.store.get_source(self.session,other,original['source_id'],1)['content'],'untouched')
        self.assertEqual(self.importer.rollback(self.session,batch),rolled)
        self.code('IMPORT_ROLLED_BACK',lambda:self.apply())

    def test_rollback_refuses_later_domain_changes_or_started_tasks(self):
        result=self.apply();batch=result['batch_id']
        self.store.record_source(self.session,self.scope,system='later',external_id='1',content='later edit',operation_id='later')
        self.code('ROLLBACK_MODIFIED',lambda:self.importer.rollback(self.session,batch))
        self.assertEqual(self.importer.reconcile(self.session,batch)['state'],'committed')

    def test_running_task_blocks_rollback(self):
        result=self.apply();queue=JobQueue(self.store)
        queue.dispatch(self.session,self.scope,consumer='test.v1',event_types=['source.recorded']);queue.claim(self.session,self.scope)
        self.code('ROLLBACK_ACTIVITY',lambda:self.importer.rollback(self.session,result['batch_id']))

    def test_atomic_failure_rolls_back_batch_ledger_and_domain(self):
        with patch.object(self.importer,'_report',side_effect=RuntimeError('injected')):
            with self.assertRaises(RuntimeError):self.apply()
        for table in ('import_batches','import_items','legacy_refs','trilium_notes','sources','entities','assertions','operations','outbox'):
            self.assertEqual(self.store.db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0],0,table)
        self.assertTrue(self.apply()['accounted'])

    def test_ledger_deletion_fails_reconciliation_not_just_balanced_counts(self):
        result=self.apply();batch=result['batch_id']
        with self.store.transaction():self.store.db.execute('DELETE FROM import_items WHERE batch_id=? AND ordinal=0',(batch,))
        self.assertFalse(self.importer.reconcile(self.session,batch)['accounted'])
        self.code('IMPORT_INTEGRITY',lambda:self.importer.rollback(self.session,batch))

    def test_sqlite_source_opened_readonly_and_cli_plan_verifies_rollback(self):
        source=Path(self.temp.name)/'legacy.db';db=sqlite3.connect(source)
        db.executescript('CREATE TABLE facts(fact_id INTEGER PRIMARY KEY,content TEXT); CREATE TABLE entities(entity_id INTEGER PRIMARY KEY,name TEXT,entity_type TEXT);')
        db.execute("INSERT INTO facts VALUES (1,'Test fact')");db.execute("INSERT INTO entities VALUES (1,'Host','host')");db.commit();db.close()
        before=source.read_bytes();data=read_legacy_sqlite(source)
        self.assertEqual(data['facts'][0]['content'],'Test fact')
        run=subprocess.run([sys.executable,'scripts/migrate_offline.py','plan','--legacy-db',str(source),'--instance','source-fixture','--scratch-dir',self.temp.name],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(run.returncode,0,run.stderr)
        report=json.loads(run.stdout);self.assertTrue(report['dry_run']);self.assertTrue(report['rollback_verified'])
        self.assertEqual(before,source.read_bytes())

    def test_concurrent_import_reuses_same_persistent_batch_and_refs(self):
        barrier=threading.Barrier(2)
        def apply(_):
            store=PlatformStore(self.path)
            try:
                barrier.wait()
                return OfflineImporter(store).import_data(self.session,self.scope,instance_id='fixture-instance',data=fixture())
            finally:store.close()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(apply,range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM import_batches').fetchone()[0],1)

    def test_privilege_and_instance_scope_boundaries(self):
        result=self.apply();batch=result['batch_id']
        user=Session(self.store.provision_principal(self.session,'ordinary'))
        self.store.set_grants(self.session,user.principal_id,self.scope,['read','write'])
        self.code('FORBIDDEN',lambda:self.importer.reconcile(user,batch))
        self.code('FORBIDDEN',lambda:self.importer.rollback(user,batch))
        other=self.store.create_scope(self.session,'other')
        self.code('IMPORT_INSTANCE_BOUND',lambda:self.importer.import_data(self.session,other,instance_id='fixture-instance',data=fixture()))

    def test_explicit_trilium_conflicting_labels_need_review_without_losing_note(self):
        data=fixture()
        data['notes'][0]['attributes']=[{'type':'label','name':'entityId','value':'1'},{'type':'label','name':'entityId','value':'2'}]
        result=self.apply(data)
        self.assertIn('AMBIGUOUS_NOTE_ATTRIBUTES',result['review_reasons'])
        self.assertEqual(len(self.importer.mappings(self.session,result['batch_id'],'note','entity-note')),1)

    def test_missing_note_export_and_attachments_are_visible(self):
        data=fixture();data['notes']=[{'noteId':'attachment','type':'file','title':'Attachment metadata'}]
        result=self.apply(data)
        self.assertEqual(result['notes_without_export'],2)
        self.assertIn('ATTACHMENT_CONTENT_NOT_EXPORTED',result['review_reasons'])
        self.assertTrue(result['accounted'])

    def test_additive_v1_upgrade_preserves_existing_core_data(self):
        target=Path(self.temp.name)/'v1.db'
        sql=(ROOT/'seraph_platform/schema.sql').read_text()
        db=sqlite3.connect(target);db.executescript(sql)
        db.execute('INSERT INTO platform_meta VALUES (?,?)',('schema_digest',hashlib.sha256(sql.encode()).hexdigest()))
        db.execute("INSERT INTO workspaces VALUES ('w','Original')")
        db.execute("INSERT INTO principals(id,workspace_id,name,admin) VALUES ('owner','w','Owner',1)")
        db.execute("INSERT INTO scopes VALUES ('existing','w','Existing scope')")
        db.execute("INSERT INTO sources VALUES ('source-old','existing','fixture','old',1)")
        db.execute("INSERT INTO source_revisions VALUES ('source-old','existing',1,NULL,'Original archived text','hash',NULL,0,'old-operation')")
        db.commit();db.close()
        upgraded=PlatformStore(target)
        try:
            self.assertEqual(upgraded.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],PlatformStore.SCHEMA_VERSION)
            self.assertEqual(upgraded.create_scope(Session('owner'),'Existing scope'),'existing')
            self.assertEqual(upgraded.get_source(Session('owner'),'existing','source-old',1)['content'],'Original archived text')
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:upgraded.close()

    def test_cli_import_reconcile_repeat_and_rollback_roundtrip(self):
        target=Path(self.temp.name)/'cli.db';export=Path(self.temp.name)/'export.json';export.write_text(json.dumps(fixture()))
        def cli(*args):
            run=subprocess.run([sys.executable,'scripts/migrate_offline.py',*args],cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)
            return json.loads(run.stdout)
        identity=cli('init','--database',str(target),'--workspace','Local','--owner','Owner','--scope','Import')
        common=['--database',str(target),'--principal',identity['principal_id']]
        imported=cli('import',*common,'--scope',identity['scope_id'],'--instance','fixture-instance','--export-json',str(export))
        repeated=cli('import',*common,'--scope',identity['scope_id'],'--instance','fixture-instance','--export-json',str(export))
        self.assertEqual(imported,repeated)
        checked=cli('reconcile',*common,'--batch',imported['batch_id'])
        self.assertTrue(checked['accounted'])
        rolled=cli('rollback',*common,'--batch',imported['batch_id'])
        self.assertEqual(rolled['state'],'rolled_back')
        self.assertEqual(cli('rollback',*common,'--batch',imported['batch_id']),rolled)

    def test_reconcile_detects_mapping_tamper_and_paginated_audit(self):
        result=self.apply();batch=result['batch_id']
        first=self.importer.items(self.session,batch,limit=2)
        second=self.importer.items(self.session,batch,after=first['cursor'],limit=2)
        self.assertTrue(first['has_more']);self.assertTrue(set(r['ordinal'] for r in first['items']).isdisjoint(r['ordinal'] for r in second['items']))
        self.assertNotIn('record',first['items'][0])
        with self.store.transaction():self.store.db.execute("DELETE FROM trilium_bindings WHERE batch_id=? AND note_id='fact-note'",(batch,))
        self.assertFalse(self.importer.reconcile(self.session,batch)['unchanged'])
        self.code('ROLLBACK_MODIFIED',lambda:self.importer.rollback(self.session,batch))

    def test_v2_upgrade_failure_rolls_back_to_intact_v1(self):
        target=Path(self.temp.name)/'failed-upgrade.db';sql=(ROOT/'seraph_platform/schema.sql').read_text()
        db=sqlite3.connect(target);db.executescript(sql)
        db.execute('INSERT INTO platform_meta VALUES (?,?)',('schema_digest',hashlib.sha256(sql.encode()).hexdigest()));db.commit();db.close()
        original=Path.read_text
        def invalid(path,*args,**kwargs):
            result=original(path,*args,**kwargs)
            return result+'CREATE TABLE unfinished (' if path.name=='migration_v2.sql' else result
        with patch.object(Path,'read_text',invalid):self.code('SCHEMA_VERSION',lambda:PlatformStore(target))
        db=sqlite3.connect(target)
        try:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'1')
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='import_batches'").fetchone())
        finally:db.close()

    def test_note_map_classifies_fact_sync_key_without_guessing_entity_name(self):
        data=fixture();data['notes'][1]['attributes']=[{'type':'label','name':'syncKey','value':'1'}]
        result=self.apply(data)
        self.assertNotIn('review',result['counts'])
        self.assertEqual(len(self.importer.note_mappings(self.session,result['batch_id'],'fact-note')),1)

    def test_larger_synthetic_dataset_reimport_and_rollback(self):
        data={'entities':[{'entity_id':i,'name':f'Host {i}','entity_type':'host'} for i in range(1,101)],
              'facts':[{'fact_id':i,'content':f'Observation {i}'} for i in range(1,301)],
              'relations':[{'relation_id':i,'source_entity':i%100+1,'target_entity':(i+1)%100+1,'relation':'uses','fact_id':i} for i in range(1,301)]}
        report=self.apply(data)
        self.assertEqual(report['counts'],{'input':700,'imported':700})
        self.assertEqual(report['foreign_key_violations'],0)
        self.assertEqual(self.apply(data),report)
        self.assertEqual(self.importer.rollback(self.session,report['batch_id'])['state'],'rolled_back')

    def test_manifest_metadata_preserved_and_metadata_tamper_detected(self):
        data=fixture();data['capture']={'source_instance':'fixture-only','captured_at':'2026-11-29T00:00:00Z'}
        result=self.apply(data);batch=result['batch_id']
        self.assertEqual(json.loads(self.store.db.execute('SELECT metadata_json FROM import_batches WHERE id=?',(batch,)).fetchone()[0])['capture'],data['capture'])
        with self.store.transaction():self.store.db.execute("UPDATE import_batches SET metadata_json='{}' WHERE id=?",(batch,))
        self.assertFalse(self.importer.reconcile(self.session,batch)['accounted'])

    def test_note_entity_conflict_does_not_silently_add_second_binding(self):
        data=fixture();data['notes'][0]['attributes']=[{'type':'label','name':'entityId','value':'2'}]
        result=self.apply(data)
        self.assertIn('AMBIGUOUS_NOTE_BINDING',result['review_reasons'])
        refs=self.importer.note_mappings(self.session,result['batch_id'],'entity-note')
        self.assertEqual(len(refs),1)
        self.assertEqual(refs[0]['entity_id'],self.importer.mappings(self.session,result['batch_id'],'entity',1)[0]['entity_id'])

    def test_withdrawn_scope_does_not_leak_state_to_ungranted_principal(self):
        result=self.apply();batch=result['batch_id']
        key=self.importer.mappings(self.session,batch,'fact',1)[0]['assertion_id']
        user=Session(self.store.provision_principal(self.session,'ungranted'))
        self.importer.rollback(self.session,batch)
        self.code('NOT_FOUND',lambda:self.store.get_assertion(user,self.scope,key))

    def test_explicit_fact_directory_classifies_synckey_without_note_map(self):
        data=fixture();data['note_map']=[]
        data['notes'][1]['attributes']=[{'type':'label','name':'syncKey','value':'1'}]
        data['notes'][1]['parentNoteIds']=['fact-root']
        data['notes'].append({'noteId':'fact-root','type':'book','childNoteIds':['fact-note'],'attributes':[]})
        data['trilium_roles']={'fact_roots':['fact-root'],'entity_roots':[]}
        report=self.apply(data)
        self.assertNotIn('review',report['counts'])
        self.assertEqual(len(self.importer.note_mappings(self.session,report['batch_id'],'fact-note')),1)

    def test_unavailable_capture_content_is_archived_for_review_without_binding(self):
        data=fixture()
        missing={'noteId':'missing-content','type':'text','attributes':[{'type':'label','name':'entityId','value':'1'}],
                 'captureContent':{'state':'unavailable','reason':'ETAPI_NULL_BLOB','http_status':500}}
        data['notes'].append(missing)
        result=self.apply(data);batch=result['batch_id']
        self.assertEqual(result['review_reasons']['NOTE_CONTENT_NOT_EXPORTED'],1)
        self.assertTrue(result['source_records_verified'])
        row=self.store.db.execute("SELECT record_json,status FROM import_items WHERE batch_id=? AND kind='note' AND legacy_id='missing-content'",(batch,)).fetchone()
        self.assertEqual(json.loads(row['record_json']),missing)
        self.assertEqual(row['status'],'review')
        self.assertEqual(self.importer.note_mappings(self.session,batch,'missing-content'),[])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
        self.assertEqual(self.apply(data),result)

    def test_structural_book_is_not_a_missing_attachment(self):
        data=fixture();data['notes'].append({'noteId':'folder','type':'book','attributes':[]})
        report=self.apply(data)
        self.assertNotIn('ATTACHMENT_CONTENT_NOT_EXPORTED',report['review_reasons'])

    def test_conflicting_clone_directory_roles_are_not_guessed(self):
        data=fixture();data['notes'][1]['attributes']=[{'type':'label','name':'syncKey','value':'1'}]
        data['notes'][1]['parentNoteIds']=['froot','eroot']
        data['notes'] += [{'noteId':r,'type':'book','attributes':[]} for r in ['froot','eroot']]
        data['trilium_roles']={'fact_roots':['froot'],'entity_roots':['eroot']}
        report=self.apply(data)
        self.assertIn('AMBIGUOUS_NOTE_ROLE',report['review_reasons'])

    def test_explicit_directory_root_must_be_exported(self):
        data=fixture();data['trilium_roles']={'fact_roots':['not-exported']}
        self.code('IMPORT_ROLE_ROOT_MISSING',lambda:self.apply(data))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM import_batches').fetchone()[0],0)


if __name__=='__main__':unittest.main()
