"""Synthetic roundtrip only; caller owns explicit remote authorization and cleanup."""
import os
from pathlib import Path
from seraph_platform import PlatformStore,Session
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_intents import TriliumWriteIntents
from seraph_platform.trilium_push_queue import TriliumPushQueue
from seraph_platform.trilium_html import compose,decode,rewrite
from seraph_platform.retrieval import Retrieval
from seraph_platform.client import ClientError


def validate_roundtrip(database,*,endpoint,resolver,seed,edit,note_id='seraphMemoryValidation'):
    database=Path(database)
    if (not database.is_absolute() or database.parent.resolve()!=database.parent
            or not database.parent.is_dir() or database.parent.stat().st_uid!=os.getuid()
            or database.parent.stat().st_mode&0o077 or database.exists() or database.is_symlink()
            or any(Path(str(database)+suffix).exists() or Path(str(database)+suffix).is_symlink() for suffix in ('-wal','-shm','-journal'))
            or note_id!='seraphMemoryValidation'):
        raise ValueError('Fresh synthetic database in a private owned directory and approved note required')
    instance='seraph-validation';reference='secret://validation/trilium'
    store=PlatformStore(database)
    try:
        owner=Session(store.bootstrap('Synthetic sync validation','Synthetic owner')['principal_id'])
        scope=store.create_scope(owner,'Synthetic sync validation')
        initial='<p>Synthetic validation only</p>'
        OfflineImporter(store).import_data(owner,scope,instance_id=instance,data={
            'entities':[{'entity_id':1,'name':'Synthetic service','entity_type':'service','noteId':note_id}],
            'facts':[],'notes':[{'noteId':note_id,'title':'Seraph 同步验收','type':'text','mime':'text/html',
                'isProtected':False,'attributes':[],'content':initial}]})
        entity=LegacyAccess(store).resolve(owner,scope,instance_id=instance,kind='entity',legacy_id='1')['targets'][0]['id']
        target=store.create_entity(owner,scope,namespace=instance,external_key='target',type_key='host',name='Synthetic host',operation_id='target')['entity_id']
        source=store.record_source(owner,scope,system=instance,external_id='evidence',content='Synthetic original relation',operation_id='source')
        fact=store.create_assertion(owner,scope,body={'text':'Synthetic original relation','subject_id':entity,'predicate':'uses','object_entity_id':target},source_id=source['source_id'],source_revision=1,operation_id='fact')['assertion_id']
        store.accept(owner,scope,fact,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic validation',operation_id='accept')
        sync=TriliumMapping(store);document=sync.snapshot(owner,scope,entity)['document']
        manual='<p><strong>合成手工内容保留</strong></p>'
        seed(note_id,compose(document,manual_html=manual))
        connector=TriliumConnector(endpoint,instance,reference,resolver,allow_writes=True)
        observed=connector.observe(note_id)
        assert decode(observed.content).document==document
        mapping=sync.bind(owner,scope,instance_id=instance,entity_id=entity,note_id=note_id,
            note_document=document,manual_html=manual,remote_revision=observed.blob_id,operation_id='bind')['mapping_id']
        TriliumConnections(store).configure(owner,scope,instance_id=instance,endpoint=endpoint,credential_ref=reference,
            enabled=True,mode='read_write',expected_revision=0,reason='Synthetic validation only',operation_id='configure')
        store.revise_entity(owner,scope,entity,name='Synthetic platform correction',description='平台修订',expected_revision=1,reason='Synthetic validation',operation_id='platform-edit')
        prepared=connector.prepare_mapping(sync,owner,scope,mapping_id=mapping,expected_revision=1,operation_id='push-observe')
        intent=TriliumWriteIntents(store).stage(owner,scope,plan_id=prepared['plan_id'],configuration_revision=1,reason='Synthetic validation',operation_id='stage')['intent_id']
        lane=TriliumPushQueue(store,resolver=resolver,enabled=True)
        job=lane.enqueue(owner,scope,intent_id=intent,operation_id='enqueue')
        completed=lane.process_one(owner,scope)
        assert completed['id']==job['id'] and completed['state']=='succeeded' and completed['result']['state']=='confirmed'
        pushed=connector.observe(note_id)
        assert decode(pushed.content).document['entity']['description']=='平台修订' and manual in pushed.content
        corrected=decode(pushed.content).document
        corrected['entity']['description']='Trilium 合成修订'
        corrected['assertions'][fact]['body']['text']='Synthetic corrected relation'
        edited=rewrite(pushed.content,corrected)
        edit(note_id,edited)
        try:
            connector.compare_replace(note_id=note_id,expected_blob_id=pushed.blob_id,expected_content=pushed.content,content='<p>Must never overwrite latest edit</p>')
        except ClientError as error:assert error.code=='TRILIUM_NOTE_CHANGED'
        else:raise AssertionError('Stale CAS was accepted')
        latest=connector.observe(note_id);assert latest.content==edited
        reverse=connector.prepare_mapping(sync,owner,scope,mapping_id=mapping,expected_revision=2,operation_id='pull-observe')
        assert reverse['plan']['direction']=='pull' and reverse['plan']['status']=='proposal'
        assert store.get_entity(owner,scope,entity)['description']=='平台修订'
        arguments=dict(plan_id=reverse['plan_id'],expected_revision=2,expected_remote_revision=latest.blob_id,reason='Synthetic external revision',operation_id='apply-pull')
        applied=sync.apply_pull(owner,scope,**arguments);assert applied['applied'] and applied==sync.apply_pull(owner,scope,**arguments)
        assert store.get_entity(owner,scope,entity)['description']=='Trilium 合成修订'
        assert store.get_assertion(owner,scope,fact,1)['body']['text']=='Synthetic original relation'
        assert store.get_assertion(owner,scope,fact)['body']['text']=='Synthetic corrected relation'
        assert Retrieval(store).search(owner,scope,query='Synthetic corrected relation',layer='L3')['total']==1
        store.close();store=PlatformStore(database)
        assert store.get_entity(owner,scope,entity)['description']=='Trilium 合成修订'
        assert store.get_source(owner,scope,applied['source_id'],1)['content']==edited
        assert not store.db.execute('PRAGMA foreign_key_check').fetchall()
        assert store.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        return {'push_confirmed':True,'manual_html_preserved':True,'stale_write_rejected':True,
            'external_revision_pull_verified':True,'pull_receipt_idempotent':True,'old_fact_revision_preserved':True,
            'l3_retrieval_verified':True,'reopen_verified':True,'synthetic_data_only':True,'editor_ui_verified':False}
    finally:store.close()
