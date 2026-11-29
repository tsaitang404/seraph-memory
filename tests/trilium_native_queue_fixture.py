"""Subprocess protocol for the installed-Core test; synthetic fixtures only."""
import hashlib
import json
import sys
import os
from pathlib import Path
if os.environ.get('SERAPH_PLATFORM_TEST_SITE'):
    sys.path.insert(0,os.environ['SERAPH_PLATFORM_TEST_SITE'])
from types import SimpleNamespace
from unittest.mock import patch
from seraph_platform import PlatformStore
import seraph_platform
if os.environ.get('SERAPH_PLATFORM_TEST_SITE'):
    assert Path(seraph_platform.__file__).resolve().is_relative_to(Path(os.environ['SERAPH_PLATFORM_TEST_SITE']))
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_push_queue import TriliumPushQueue
from seraph_platform.trilium_intents import TriliumWriteIntents
from seraph_platform.trilium_html import compose,decode,rewrite
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.retrieval import Retrieval
import test_trilium_pull as fixtures


def main():
    config=json.loads(sys.stdin.readline())
    case=fixtures.TriliumPullTests();case.setUp()
    fixture=SimpleNamespace(f=case,raw=compose(case.document,manual_html=case.manual))
    TriliumConnections(case.store).configure(case.session,case.scope,instance_id='fixture',endpoint=config['endpoint'],
        credential_ref='secret://fixture',enabled=True,mode='read_write',expected_revision=0,
        reason='Native fixture only',operation_id='native-configure')
    case.store.revise_entity(case.session,case.scope,case.entity,name='Platform correction',description='中文\n',
        expected_revision=1,reason='Fixture',operation_id='native-platform-edit')
    baseline=case.sync.get(case.session,case.scope,mapping_id=case.mapping)['revision']
    try:
        print(json.dumps({'phase':'seed','content':fixture.raw}),flush=True)
        assert json.loads(sys.stdin.readline())=={'seeded':True}
        connector=TriliumConnector(config['endpoint'],'fixture','secret://fixture',lambda _:config['token'])
        prepared=connector.prepare_mapping(fixture.f.sync,fixture.f.session,fixture.f.scope,
            mapping_id=fixture.f.mapping,expected_revision=baseline,operation_id='native-observe')
        fixture.plan=prepared['plan_id']
        intent=TriliumWriteIntents(case.store).stage(case.session,case.scope,plan_id=prepared['plan_id'],
            configuration_revision=1,reason='Reviewed native fixture proposal',operation_id='native-stage')['intent_id']
        lane=TriliumPushQueue(fixture.f.store,resolver=lambda _:config['token'],enabled=True)
        job=lane.enqueue(fixture.f.session,fixture.f.scope,intent_id=intent,operation_id='native-enqueue')
        completed=lane.process_one(fixture.f.session,fixture.f.scope)
        assert completed['id']==job['id'] and completed['state']=='succeeded'
        assert completed['result']['state']=='confirmed' and completed['result']['revision']==baseline+1
        attempt=fixture.f.store.db.execute('SELECT error_code,state FROM trilium_push_observations').fetchone()
        assert tuple(attempt)==('TRILIUM_TRANSPORT_ERROR','target_present')
        observed=connector.observe('unbound')
        stored=TriliumWriteIntents(fixture.f.store).get(fixture.f.session,fixture.f.scope,intent_id=intent)
        assert observed.content==stored['target_content']
        assert '<strong>保留</strong>' in observed.content
        reopened=PlatformStore(fixture.f.path)
        try:
            restored=TriliumPushQueue(reopened,resolver=lambda _:config['token'],enabled=True)
            assert restored.queue.get(fixture.f.session,fixture.f.scope,job['id'])['state']=='succeeded'
            assert restored.delivery.send(fixture.f.session,fixture.f.scope,intent_id=intent,
                operation_id='trilium-queued-send:'+job['id'])==completed['result']
        finally:reopened.close()
        # Emulate an existing user's edit through the native BNote API, not
        # through our CAS writer. This is deliberately not an editor UI test.
        document=decode(observed.content).document
        document['entity']['description']='Native note correction\n中文\n'
        document['assertions'][case.fact]['body']['text']='Native relation correction'
        edited=rewrite(observed.content,document)
        print(json.dumps({'phase':'edit','content':edited,'expected_content':observed.content,
            'expected_blob_id':observed.blob_id}),flush=True)
        assert json.loads(sys.stdin.readline())=={'edited':True}
        reverse=connector.prepare_mapping(fixture.f.sync,fixture.f.session,fixture.f.scope,
            mapping_id=fixture.f.mapping,expected_revision=baseline+1,operation_id='native-reverse-observe')
        assert reverse['plan']['direction']=='pull' and reverse['plan']['status']=='proposal'
        # Observation is a proposal, never an automatic L3 correction.
        assert fixture.f.store.get_entity(fixture.f.session,fixture.f.scope,fixture.f.entity)['description']=='中文\n'
        assert case.store.get_assertion(case.session,case.scope,case.fact)['body']['text']=='Original relation'
        proof=fixture.f.sync.get_html_observation(fixture.f.session,fixture.f.scope,plan_id=reverse['plan_id'])
        assert proof['content']==edited
        # The exact observed native blob revision, not a guessed hash alias.
        current_remote=connector.observe('unbound')
        assert current_remote.content==edited
        args=dict(plan_id=reverse['plan_id'],expected_revision=baseline+1,expected_remote_revision=current_remote.blob_id,
            reason='Reviewed native fixture edit',operation_id='native-apply-pull')
        original_accept=case.store.accept
        source_count=case.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        def interrupted_accept(*values,**keywords):
            original_accept(*values,**keywords)
            raise RuntimeError('Synthetic reverse transaction interruption')
        with patch.object(case.store,'accept',side_effect=interrupted_accept):
            try:case.sync.apply_pull(case.session,case.scope,**args)
            except RuntimeError:pass
            else:raise AssertionError('Reverse interruption was not reached')
        assert case.store.get_assertion(case.session,case.scope,case.fact)['body']['text']=='Original relation'
        assert case.store.get_entity(case.session,case.scope,case.entity)['description']=='中文\n'
        assert case.sync.get(case.session,case.scope,mapping_id=case.mapping)['revision']==baseline+1
        assert case.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]==source_count
        applied=fixture.f.sync.apply_pull(fixture.f.session,fixture.f.scope,**args)
        assert applied['applied'] and applied['revision']==baseline+2
        assert applied==fixture.f.sync.apply_pull(fixture.f.session,fixture.f.scope,**args)
        source=fixture.f.store.get_source(fixture.f.session,fixture.f.scope,applied['source_id'],1)
        assert source['content']==edited
        assert fixture.f.store.get_entity(fixture.f.session,fixture.f.scope,fixture.f.entity)['description']==document['entity']['description']
        assert case.store.get_assertion(case.session,case.scope,case.fact)['body']['text']=='Native relation correction'
        assert case.store.get_assertion(case.session,case.scope,case.fact,1)['body']['text']=='Original relation'
        found=Retrieval(case.store).search(case.session,case.scope,query='Native relation correction',layer='L3')
        assert found['total']==1 and found['items'][0]['confidence'] is None
        assert Retrieval(case.store).search(case.session,case.scope,query='Original relation',layer='L3')['total']==0
        reopened=PlatformStore(fixture.f.path)
        try:
            assert reopened.get_entity(fixture.f.session,fixture.f.scope,fixture.f.entity)['description']==document['entity']['description']
            assert reopened.get_source(fixture.f.session,fixture.f.scope,applied['source_id'],1)['content']==edited
            assert reopened.get_assertion(case.session,case.scope,case.fact)['body']['text']=='Native relation correction'
            assert Retrieval(reopened).search(case.session,case.scope,query='Native relation correction',layer='L3')['total']==1
        finally:reopened.close()
        print(json.dumps({'phase':'done','state':'succeeded','lost_reply_recovered':True,
            'restart_restored':True,'native_pull_verified':True,'reverse_rollback_verified':True,
            'content_hash':hashlib.sha256(edited.encode()).hexdigest()}),flush=True)
    finally:case.doCleanups()


if __name__=='__main__':
    try:main()
    except Exception:
        print(json.dumps({'phase':'failed','code':'NATIVE_QUEUE_FIXTURE_FAILED'}),flush=True)
        sys.exit(1)
