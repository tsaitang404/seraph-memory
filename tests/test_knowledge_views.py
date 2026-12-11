import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.service import ToolService
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.worker import PipelineWorker


class KnowledgeViewsTests(unittest.TestCase):
    def test_historical_detail_uses_selected_version_review_with_global_cas_preserved(self):
        evidence=[{'source_id':self.source['source_id'],'source_revision':1}]
        self.views.review.assess(self.owner,self.scope,self.claim,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.8,evidence=evidence,reason='First version checked',operation_id='review-first')
        self.store.revise_assertion(self.owner,self.scope,self.claim,body=dict(self.body,text='Changed second version'),source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Second version',operation_id='detail-second')
        self.views.review.assess(self.owner,self.scope,self.claim,assertion_revision=2,expected_review_revision=1,status='rejected',confidence=.2,evidence=evidence,reason='Second version rejected',operation_id='review-second')
        before=self.store.db.total_changes
        old=self.views.detail(self.agent,self.scope,assertion_id=self.claim,assertion_revision=1)
        current=self.views.detail(self.agent,self.scope,assertion_id=self.claim)
        self.assertEqual(old['review']['assertion_revision'],1);self.assertEqual(old['review']['status'],'verified');self.assertEqual(old['review']['confidence'],.8)
        self.assertEqual(old['review']['selected_review_revision'],1);self.assertEqual(old['review']['review_revision'],2)
        self.assertEqual(old['review']['current_assertion_revision'],2)
        self.assertEqual(current['review']['status'],'rejected');self.assertEqual(current['review']['confidence'],.2)
        default=self.views.review.get(self.agent,self.scope,self.claim)
        self.assertEqual(default['assertion_revision'],2);self.assertNotIn('selected_review_revision',default)
        self.assertEqual(self.store.db.total_changes,before)
        with self.assertRaises(PlatformError) as error:
            self.views.review.assess(self.owner,self.scope,self.claim,assertion_revision=1,expected_review_revision=2,status='verified',confidence=1,evidence=evidence,reason='Historical write forbidden',operation_id='historical-write')
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')

    def test_unreviewed_history_does_not_borrow_current_confidence(self):
        self.store.revise_assertion(self.owner,self.scope,self.claim,body=dict(self.body,text='Second version'),source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Second version',operation_id='review-later')
        self.views.review.assess(self.owner,self.scope,self.claim,assertion_revision=2,expected_review_revision=0,status='verified',confidence=.9,evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='Only current checked',operation_id='only-current')
        old=self.views.detail(self.agent,self.scope,assertion_id=self.claim,assertion_revision=1)
        self.assertEqual(old['review']['status'],'unassessed');self.assertIsNone(old['review']['confidence'])
        self.assertEqual(old['review']['selected_review_revision'],0)

    def setUp(self):
        root=Path(__file__).resolve().parents[1]/'artifacts/knowledge-view-tests';root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.path=Path(self.temp.name)/'db';self.store=PlatformStore(self.path)
        self.owner=Session(self.store.bootstrap('Synthetic','Owner')['principal_id']);self.scope=self.store.create_scope(self.owner,'Shared');self.private=self.store.create_scope(self.owner,'Private')
        self.agent=Session(self.store.provision_principal(self.owner,'Reader'));self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read','write'])
        self.views=KnowledgeViews(self.store)
        self.a=self.store.create_entity(self.owner,self.scope,namespace='test',external_key='a',type_key='host',name='Host A',operation_id='entity-a')['entity_id']
        self.b=self.store.create_entity(self.owner,self.scope,namespace='test',external_key='b',type_key='service',name='Service B',operation_id='entity-b')['entity_id']
        self.source=self.store.record_source(self.owner,self.scope,system='test',external_id='evidence',content='Original independently supplied evidence',operation_id='source')
        self.body={'kind':'fact','text':'Host A runs Service B','subject_id':self.a,'predicate':'runs','object_entity_id':self.b}
        self.claim=self.store.create_assertion(self.owner,self.scope,body=self.body,source_id=self.source['source_id'],source_revision=1,operation_id='claim')['assertion_id']
    def tearDown(self):self.store.close();self.temp.cleanup()
    def accept(self):return self.store.accept(self.owner,self.scope,self.claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Human-reviewed synthetic evidence',operation_id='accept')
    def layout(self):return {'version':1,'layout':'manual','regions':[{'tag':'host','x':470,'y':360,'radius':310,'visible':False}],'positions':[{'id':self.a,'x':500,'y':400}],'viewport':{'zoom':1.2,'x':30,'y':20}}
    def edit(self,layer='L2',operation='edit',**extra):return self.views.edit(self.owner,self.scope,assertion_id=self.claim,body=dict(self.body,text='Corrected Host A runs Service B'),evidence_text='User supplied correction evidence',expected_assertion_revision=1,expected_acceptance_revision=1 if layer=='L3' else 0,layer=layer,reason='Synthetic correction',operation_id=operation,**extra)
    def test_l2_audit_confidence_and_evidence_are_not_acceptance(self):
        data=self.views.list(self.owner,self.scope);self.assertEqual(data['total'],1);self.assertIsNone(data['items'][0]['review']['confidence']);self.assertIsNone(data['items'][0]['accepted_revision'])
        detail=self.views.detail(self.owner,self.scope,assertion_id=self.claim);self.assertEqual(detail['evidence'][0]['preview'],'Original independently supplied evidence');self.assertEqual(detail['evidence'][0]['system'],'test')
        self.views.review.assess(self.owner,self.scope,self.claim,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.8,evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='Human checked evidence',operation_id='assess')
        self.assertEqual(self.views.list(self.owner,self.scope,min_confidence=.9)['total'],0);self.assertEqual(self.views.list(self.owner,self.scope,status='verified')['total'],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
    def test_filters_and_paging_are_scoped_and_parameterized(self):
        self.assertEqual(self.views.list(self.owner,self.scope,query='Host A')['total'],1)
        self.assertEqual(self.views.list(self.owner,self.scope,query="' OR 1=1 --")['total'],0)
        self.assertEqual(self.views.list(self.owner,self.private)['total'],0)
        with self.assertRaises(PlatformError):self.views.list(self.agent,self.private)
    def test_graph_candidates_and_l3_use_separate_revisions(self):
        self.assertEqual(self.views.graph(self.owner,self.scope,include_candidates=False)['edges'],[])
        self.accept();self.edit()
        graph=self.views.graph(self.owner,self.scope);self.assertEqual({(e['revision'],e['layer']) for e in graph['edges']},{(1,'L3'),(2,'L2')})
        self.assertEqual(len({e['assertion_id'] for e in graph['edges']}),1)
    def test_l2_edit_preserves_accepted_version_and_replays_without_new_evidence(self):
        self.accept();first=self.edit();self.assertEqual(first,self.edit())
        self.assertEqual(self.store.get_accepted(self.owner,self.scope,self.claim)['revision'],1)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,self.claim)['revision'],2)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM sources WHERE system='user.correction/1'").fetchone()[0],1)
        self.assertIsNone(self.views.review.get(self.owner,self.scope,self.claim)['confidence'])
    def test_l3_manual_edit_updates_same_identity_and_retains_history(self):
        self.accept();self.edit(layer='L3')
        current=self.store.get_accepted(self.owner,self.scope,self.claim);self.assertEqual(current['revision'],2)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,self.claim,1)['body']['text'],self.body['text'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],1)
    def test_l3_object_shape_roundtrip_keeps_identity_history_and_acceptance_cas(self):
        self.accept()
        original_body=self.store.get_assertion(self.owner,self.scope,self.claim)['body']
        property_body=dict(original_body,text='Host A is enabled',predicate='enabled')
        property_body.pop('object_entity_id');property_body['object_value']={'type':'boolean','value':False}
        first=self.views.edit(self.owner,self.scope,assertion_id=self.claim,body=property_body,evidence_text='Synthetic boolean correction',expected_assertion_revision=1,expected_acceptance_revision=1,layer='L3',reason='Correct object shape',operation_id='shape-l3-property')
        self.assertEqual(first['revision'],2)
        self.assertEqual(self.store.get_accepted(self.owner,self.scope,self.claim)['body'],property_body)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,self.claim,1)['body'],original_body)
        self.assertIsNone(self.views.detail(self.owner,self.scope,assertion_id=self.claim)['review']['confidence'])
        before=list(self.store.db.iterdump())
        with self.assertRaises(PlatformError) as caught:
            self.views.edit(self.owner,self.scope,assertion_id=self.claim,body=self.body,evidence_text='Stale acceptance correction',expected_assertion_revision=2,expected_acceptance_revision=1,layer='L3',reason='Stale correction',operation_id='shape-l3-stale')
        self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.store.db.iterdump()))
        self.views.edit(self.owner,self.scope,assertion_id=self.claim,body=self.body,evidence_text='Synthetic relation correction',expected_assertion_revision=2,expected_acceptance_revision=2,layer='L3',reason='Restore relation shape',operation_id='shape-l3-entity')
        self.assertEqual(self.store.get_accepted(self.owner,self.scope,self.claim)['revision'],3)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,self.claim)['body'],original_body)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,self.claim,2)['body'],property_body)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],2)

    def test_ambiguous_manual_object_shape_rolls_back_all_native_writes(self):
        self.accept();before=list(self.store.db.iterdump())
        for layer in ('L2','L3'):
            with self.subTest(layer=layer),self.assertRaises(PlatformError):
                self.views.edit(self.owner,self.scope,assertion_id=self.claim,body=dict(self.body,object_value={'type':'string','value':'ambiguous'}),evidence_text='Ambiguous synthetic correction',expected_assertion_revision=1,expected_acceptance_revision=1,layer=layer,reason='Reject two object shapes',operation_id='shape-ambiguous-'+layer)
            self.assertEqual(before,list(self.store.db.iterdump()))

    def test_invalid_body_rolls_back_correction_source(self):
        count=self.store.db.execute('SELECT count(*) FROM sources').fetchone()[0]
        with self.assertRaises(PlatformError):self.views.edit(self.owner,self.scope,assertion_id=self.claim,body=dict(self.body,subject_id='missing'),evidence_text='Evidence',expected_assertion_revision=1,expected_acceptance_revision=0,layer='L2',reason='Test',operation_id='invalid')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM sources').fetchone()[0],count)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,self.claim)['revision'],1)
    def test_l3_cannot_overwrite_newer_candidate_or_bypass_accept_permission(self):
        self.accept();self.edit()
        with self.assertRaises(PlatformError):self.edit(layer='L3',operation='stale')
        with self.assertRaises(PlatformError):self.views.edit(self.agent,self.scope,assertion_id=self.claim,body=self.body,evidence_text='Evidence',expected_assertion_revision=2,expected_acceptance_revision=1,layer='L3',reason='Test',operation_id='no-grant')
    def test_held_knowledge_cannot_be_relabelled_as_fresh_manual_evidence(self):
        with patch('seraph_platform.knowledge_views.source_held',return_value=True):
            with self.assertRaises(PlatformError) as caught:self.edit()
        self.assertEqual(caught.exception.code,'MIGRATION_REVIEW_REQUIRED');self.assertEqual(self.store.db.execute("SELECT count(*) FROM sources WHERE system='user.correction/1'").fetchone()[0],0)
    def test_tags_canonical_multi_membership_and_cas(self):
        result=self.views.tags_set(self.owner,self.scope,entity_id=self.a,tags=['Host','host','生产'],expected_revision=0,reason='Classify',operation_id='tags')
        self.assertEqual(result['tags'],['host','生产']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],2)
        with self.assertRaises(PlatformError):self.views.tags_set(self.owner,self.scope,entity_id=self.a,tags=[],expected_revision=0,reason='stale',operation_id='stale-tags')
    def test_layout_reopen_and_principal_isolation(self):
        result=self.views.view_set(self.owner,self.scope,document=self.layout(),expected_revision=0,operation_id='layout');self.assertEqual(result['revision'],1)
        self.assertEqual(self.views.view_get(self.agent,self.scope)['revision'],0)
        self.store.close();self.store=PlatformStore(self.path);self.views=KnowledgeViews(self.store);self.assertEqual(self.views.view_get(self.owner,self.scope)['value'],self.layout())
        with self.assertRaises(PlatformError):self.views.view_set(self.owner,self.scope,document=self.layout(),expected_revision=0,operation_id='stale-layout')
    def test_layout_cannot_reference_other_scopes_or_nonfinite_coordinates(self):
        other=self.store.create_entity(self.owner,self.private,namespace='test',external_key='private',type_key='host',name='Private',operation_id='private')['entity_id'];value=self.layout();value['positions'][0]['id']=other
        with self.assertRaises(PlatformError):self.views.view_set(self.owner,self.scope,document=value,expected_revision=0,operation_id='cross-scope')
        value=self.layout();value['regions'][0]['radius']=float('nan')
        with self.assertRaises(PlatformError):self.views.view_set(self.owner,self.scope,document=value,expected_revision=0,operation_id='nan')
        self.assertEqual(self.views.view_get(self.owner,self.scope)['revision'],0)
    def test_metadata_does_not_stale_trilium_or_start_extraction(self):
        before=TriliumMapping(self.store).snapshot(self.owner,self.scope,self.a)
        self.views.tags_set(self.owner,self.scope,entity_id=self.a,tags=['host'],expected_revision=0,reason='Classify',operation_id='tags')
        self.views.view_set(self.owner,self.scope,document=self.layout(),expected_revision=0,operation_id='layout')
        self.assertEqual(TriliumMapping(self.store).snapshot(self.owner,self.scope,self.a),before)
        from seraph_platform.worker import EXTRACTABLE_SYSTEMS
        self.assertNotIn('platform.entity-tags/1',EXTRACTABLE_SYSTEMS);self.assertNotIn('platform.graph-view/1',EXTRACTABLE_SYSTEMS)
        from seraph_platform.trust import EvidenceTrust
        from seraph_platform.archives import SourceArchives
        row=self.store.db.execute("SELECT id,current_revision FROM sources WHERE system='platform.graph-view/1'").fetchone()
        archived=SourceArchives(self.store).ensure(self.owner,self.scope,row[0],row[1])
        self.assertTrue(EvidenceTrust(self.store).lineage(self.scope,archived,1)['invalid_ancestor'])
    def test_profile_configuration_does_not_stale_knowledge_sync_or_recall_cursor(self):
        from seraph_platform.profiles import Profiles
        from seraph_platform.retrieval import Retrieval
        self.store.create_assertion(self.owner,self.scope,body={'text':'Host A independent extra knowledge'},source_id=self.source['source_id'],source_revision=1,operation_id='extra-claim')
        retrieval=Retrieval(self.store);page=retrieval.search(self.owner,self.scope,query='Host A',limit=1)
        self.assertIsNotNone(page['next_cursor'])
        before=TriliumMapping(self.store).snapshot(self.owner,self.scope,self.a)
        profiles=Profiles(self.store);preset=profiles.create(self.owner,self.scope,name='User preference',description='',operation_id='profile')['preset_id']
        profiles.file_create(self.owner,self.scope,preset_id=preset,path='SOUL.md',category='identity',visibility='private',content='Configuration only',enabled=True,load_order=10,operation_id='profile-file')
        profiles.select(self.owner,self.scope,preset_id=preset,expected_revision=0,expected_preset_revision=2,reason='Choose configuration',operation_id='profile-selection')
        self.assertEqual(TriliumMapping(self.store).snapshot(self.owner,self.scope,self.a),before)
        later=retrieval.search(self.owner,self.scope,query='Host A',limit=1,cursor=page['next_cursor'])
        self.assertEqual(len(later['items']),1);self.assertEqual(later['watermark'],page['watermark'])

    def test_generic_source_tool_cannot_bypass_metadata_validation(self):
        service=ToolService(self.store,[])
        with self.assertRaises(PlatformError) as caught:service._record_source(self.owner,self.scope,system='platform.graph-view/1',external_id=self.owner.principal_id,content='{}',operation_id='bypass')
        self.assertEqual(caught.exception.code,'CACHE_MANAGED')
        descriptors={v['name']:v for v in service.descriptors()};self.assertEqual(descriptors['graph_tags_set']['inputSchema']['properties']['tags']['type'],'array')
    def test_promotion_does_not_invent_review_identity_or_evidence(self):
        result=self.views.promote(self.owner,self.scope,assertion_id=self.claim,expected_assertion_revision=1,expected_acceptance_revision=0,operation_id='promote')
        self.assertNotEqual(result['action'],'accepted');self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)

    def test_audit_lists_mask_credential_marked_bodies_and_do_not_save_redactions(self):
        body=dict(self.body,text='token: fictional-credential-for-unit-test')
        protected=self.store.create_assertion(self.owner,self.scope,body=dict(body,predicate='protected'),source_id=self.source['source_id'],source_revision=1,operation_id='protected')['assertion_id']
        listed=self.views.list(self.owner,self.scope);detail=self.views.detail(self.owner,self.scope,assertion_id=protected)
        self.assertNotIn('fictional-credential',json.dumps(listed));self.assertNotIn('fictional-credential',json.dumps(detail));self.assertTrue(detail['protected_content'])
        self.assertNotIn(protected,{e['assertion_id'] for e in self.views.graph(self.owner,self.scope)['edges']})
        with self.assertRaises(PlatformError) as caught:self.views.edit(self.owner,self.scope,assertion_id=protected,body=detail['record']['body'],evidence_text='Correction evidence',expected_assertion_revision=1,expected_acceptance_revision=0,layer='L2',reason='Test',operation_id='redacted-edit')
        self.assertEqual(caught.exception.code,'CREDENTIAL_CONTENT')



    def test_unlinked_entity_remains_scoped_editable_and_layout_survives_new_reader(self):
        orphan=self.store.create_entity(self.owner,self.scope,namespace='test',external_key='orphan',type_key='host',name='Unlinked host',operation_id='orphan-entity')['entity_id']
        private=self.store.create_entity(self.owner,self.private,namespace='test',external_key='private-orphan',type_key='host',name='Private orphan',operation_id='private-orphan-entity')['entity_id']
        before=self.store.db.total_changes
        graph=self.views.graph(self.agent,self.scope,include_candidates=False)
        self.assertIn(orphan,{node['id'] for node in graph['nodes']})
        self.assertNotIn(private,{node['id'] for node in graph['nodes']})
        self.assertFalse(any(orphan in (edge['subject'],edge['target']) for edge in graph['edges']))
        self.assertEqual(self.store.db.total_changes,before)
        assertions=self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0]
        saved=self.views.entity_edit(self.agent,self.scope,entity_id=orphan,name='Renamed unlinked host',description='Synthetic scoped resource',type_key='host',tags=['production'],expected_revision=1,expected_tags_revision=0,reason='Synthetic edit',operation_id='orphan-edit')
        self.assertEqual(saved['entity']['entity_id'],orphan)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],assertions)
        layout=self.layout();layout['positions']=[{'id':orphan,'x':420,'y':320}]
        self.views.view_set(self.agent,self.scope,document=layout,expected_revision=0,operation_id='orphan-layout')
        reader=self.store.open_reader()
        try:self.assertEqual(KnowledgeViews(reader).view_get(self.agent,self.scope)['value']['positions'],layout['positions'])
        finally:reader.close()
        with self.assertRaises(PlatformError):
            self.views.entity_edit(self.agent,self.scope,entity_id=private,name='Forbidden',description='',type_key='host',tags=[],expected_revision=1,expected_tags_revision=0,reason='Scope boundary',operation_id='forbidden-orphan-edit')


if __name__=='__main__':unittest.main()
