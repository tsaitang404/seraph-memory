"""Evidence extraction over immutable sources with a synthetic model fixture."""
import json
import unittest
from test_retrieval import RetrievalTests
from test_model_transport import configuration
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.extraction import Extraction


class FixtureLanguage:
    def __init__(self): self.calls=0;self.mode='valid';self.hook=None;self.last_input=None
    def language(self,values,*,instructions,content):
        self.calls+=1;self.last_input=content
        request=json.loads(content);source=request['source']
        if self.hook: self.hook()
        quote=next(line for line in source.splitlines() if line.strip())
        start=source.index(quote)
        claim={'body':{'text':quote},'evidence':{'start':start,'end':start+len(quote),'quote':quote}}
        if self.mode=='bad-span': claim['evidence']['end']-=1
        if self.mode=='structured':
            claim['body'].update(subject_id=request['entities'][0]['id'],predicate='uses',object_entity_id=request['entities'][1]['id'])
        if self.mode=='unknown-entity': claim['body'].update(subject_id='invented-id',predicate='uses',object_entity_id='invented-target')
        facts=[claim]
        if self.mode=='invalid-second': facts.append({'body':{'text':quote,'confidence':1},'evidence':dict(claim['evidence'])})
        if self.mode=='malformed': return '{broken'
        return json.dumps({'schema':'seraph.extraction/1','facts':facts})


class ExtractionTests(RetrievalTests):
    def test_segment_selection_computes_unicode_offsets_without_model_counting(self):
        from seraph_platform.extraction import evidence_segments
        content='前文\r\n用户使用 Arch Linux。\n最后一行。'
        segments=evidence_segments(content);chosen=segments[1];quote='用户使用 Arch Linux。'
        output=json.dumps({'schema':'seraph.extraction/1','facts':[{'body':{'text':quote},
            'evidence':{'segment_id':chosen['id'],'quote':quote}}]})
        facts=self.extraction._validate(output,content,segments=segments)
        evidence=facts[0]['evidence']
        self.assertEqual(content[evidence['start']:evidence['end']],quote)
        self.assertEqual(evidence['start'],4)

    def test_segment_selection_rejects_ambiguous_fabricated_or_masked_evidence(self):
        from seraph_platform.extraction import evidence_segments
        content='aaaa\n第二段事实。\npassword=synthetic-sensitive\n'
        segments=evidence_segments(content)
        for segment,quote in [(segments[0]['id'],'aa'),('missing','第二段事实。'),
                              (segments[1]['id'],'没有出现过的文本'),(segments[1]['id'],'synthetic-sensitive')]:
            output=json.dumps({'schema':'seraph.extraction/1','facts':[{'body':{'text':quote},
                'evidence':{'segment_id':segment,'quote':quote}}]})
            with self.assertRaises(PlatformError):self.extraction._validate(output,content,segments=segments)

    def setUp(self):
        super().setUp()
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write','work'])
        ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=0,reason='Fixture',operation_id='model')
        self.transport=FixtureLanguage();self.extraction=Extraction(self.store,transport=self.transport)
        self.source=self.store.record_source(self.admin,self.scope,system='L1',external_id='file',content='Service uses Host.',operation_id='source')

    def enqueue(self,source=None):
        return self.extraction.enqueue(self.agent,self.scope,source_id=(source or self.source)['source_id'],source_revision=1,model_revision=1)

    def process(self): return self.extraction.run_one(self.agent,self.scope)

    def test_extract_persists_evidence_and_retries_reuse_identity(self):
        first=self.enqueue();self.assertEqual(first,self.enqueue())
        completed=self.process()
        self.assertEqual(completed['state'],'succeeded')
        self.assertEqual(len(completed['result']['ingested']),1)
        self.assertEqual(self.process(),{'state':'idle'})
        second=self.store.record_source(self.admin,self.scope,system='L1',external_id='second',content='Service uses Host.',operation_id='source-second')
        self.enqueue(second); again=self.process()
        self.assertEqual(completed['result']['ingested'][0]['assertion_id'],again['result']['ingested'][0]['assertion_id'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],2)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)

    def test_invalid_span_or_json_fails_without_partial_ingestion(self):
        for mode in ('bad-span','malformed'):
            self.transport.mode=mode
            source=self.store.record_source(self.admin,self.scope,system='L1',external_id=mode,content='A source claim.',operation_id='source-'+mode)
            self.enqueue(source)
            completed=self.process()
            self.assertEqual(completed['state'],'failed')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)

    def test_bad_second_claim_rolls_back_first_and_its_receipt(self):
        self.transport.mode='invalid-second';self.enqueue()
        completed=self.process()
        self.assertEqual(completed['state'],'failed')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],0)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id LIKE 'extract:%'").fetchone())

    def test_unknown_entity_is_reviewed_without_creating_objects(self):
        self.transport.mode='unknown-entity';self.enqueue();completed=self.process()
        self.assertEqual(completed['state'],'succeeded')
        self.assertEqual(completed['result']['review'][0]['reason'],'ENTITY_ID_UNRESOLVED')
        self.assertEqual(completed['result']['ingested'],[])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)

    def test_source_change_during_model_call_supersedes_result(self):
        self.enqueue()
        self.transport.hook=lambda:self.store.record_source(self.admin,self.scope,system='L1',external_id='file',content='Updated source.',expected_revision=1,operation_id='source-update')
        self.assertEqual(self.process()['state'],'superseded')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)

    def test_credential_lines_are_masked_before_model_without_offset_drift(self):
        source=self.store.record_source(self.admin,self.scope,system='L1',external_id='sensitive',content='password=synthetic-do-not-send\nA harmless memory claim.',operation_id='sensitive-source')
        self.enqueue(source);completed=self.process()
        self.assertNotIn('synthetic-do-not-send',self.transport.last_input)
        self.assertEqual(completed['state'],'succeeded')
        claim=self.store.db.execute('SELECT span_start,span_end FROM extraction_claims').fetchone()
        self.assertEqual(claim['span_start'],len('password=synthetic-do-not-send\n'))

    def test_near_duplicate_is_reviewed_instead_of_automatic_merge(self):
        sentence='This is a long operational memory claim about server deployments in production.'
        self.store.record_source(self.admin,self.scope,system='L1',external_id='file',content=sentence,expected_revision=1,operation_id='long-source')
        current=self.extraction.enqueue(self.agent,self.scope,source_id=self.source['source_id'],source_revision=2,model_revision=1)
        first=self.process()
        source=self.store.record_source(self.admin,self.scope,system='L1',external_id='similar',content=sentence[:-1]+'!',operation_id='similar-source')
        self.enqueue(source);second=self.process()
        self.assertEqual(second['result']['review'][0]['reason'],'NEAR_DUPLICATE')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)

    def test_exact_identity_reuse_does_not_require_similarity_scan(self):
        from unittest.mock import patch
        sentence='This is a long operational memory claim about server deployments in production.'
        first_source=self.store.record_source(self.admin,self.scope,system='L1',external_id='exact-first',content=sentence,operation_id='exact-first-source')
        self.enqueue(first_source);first=self.process()['result']['ingested'][0]
        second_source=self.store.record_source(self.admin,self.scope,system='L1',external_id='exact-second',content=sentence,operation_id='exact-second-source')
        self.enqueue(second_source)
        with patch('seraph_platform.extraction.NEAR_SCAN_ROWS',0):result=self.process()['result']
        self.assertEqual(result['review'],[])
        self.assertEqual(result['ingested'][0]['assertion_id'],first['assertion_id'])
        self.assertEqual(result['ingested'][0]['revision'],first['revision'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],2)

    def test_historical_identity_still_requires_review_when_scan_is_bypassed(self):
        from unittest.mock import patch
        sentence='This is a long operational memory claim about server deployments in production.'
        source=self.store.record_source(self.admin,self.scope,system='L1',external_id='historical',content=sentence,operation_id='historical-source')
        self.enqueue(source);first=self.process()['result']['ingested'][0]
        self.store.revise_assertion(self.admin,self.scope,first['assertion_id'],body={'text':'A different current knowledge identity.'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic correction',operation_id='historical-correction')
        other=self.store.record_source(self.admin,self.scope,system='L1',external_id='historical-repeat',content=sentence,operation_id='historical-repeat-source')
        self.enqueue(other)
        with patch('seraph_platform.extraction.NEAR_SCAN_ROWS',0):result=self.process()['result']
        self.assertEqual(result['review'][0]['reason'],'IDENTITY_AMBIGUOUS')
        self.assertEqual(result['ingested'],[])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],1)

    def test_similarity_budget_ignores_incompatible_claim_conditions(self):
        from unittest.mock import patch
        sentence='This is a long operational memory claim about server deployments in production.'
        target,_=self.add(sentence)
        for index,fields in enumerate(({'kind':'hypothesis'},{'polarity':'negative'},{'episode_id':'other'},
                       {'valid_from':'2026-01-01T00:00:00Z'}, {'valid_until':'2099-01-01T00:00:00Z'})):
            self.add(sentence+str(index),**fields)
        entity=self.store.create_entity(self.admin,self.scope,namespace='fixture',external_key='near-host',type_key='host',name='Host',operation_id='near-host')['entity_id']
        self.add(sentence,subject_id=entity,predicate='uses',object_value={'type':'string','value':'example'})
        body,_=self.store._body(self.scope,{'text':sentence[:-1]+'!'})
        with patch('seraph_platform.extraction.NEAR_SCAN_ROWS',1):
            self.assertEqual(self.extraction._near(self.scope,body),[target['assertion_id']])

    def test_similarity_candidate_after_budget_is_not_treated_as_no_match(self):
        from unittest.mock import patch
        sentence='This is a long operational memory claim about server deployments in production.'
        texts=[sentence,'An unrelated but sufficiently long operational memory statement about backups.']
        entries=[(self.add(value)[0]['assertion_id'],value) for value in texts]
        # Match the second row in the actual scan order, beyond the one-row budget.
        beyond=sorted(entries)[1][1]
        body,_=self.store._body(self.scope,{'text':beyond[:-1]+'!'})
        with patch('seraph_platform.extraction.NEAR_SCAN_ROWS',1):
            with self.assertRaises(PlatformError) as caught:self.extraction._near(self.scope,body)
        self.assertEqual(caught.exception.code,'NEAR_DUPLICATE_SCAN_INCOMPLETE')

    def test_incomplete_similarity_scan_holds_proposal_without_ingesting(self):
        from unittest.mock import patch
        sentence='This is a long operational memory claim about server deployments in production.'
        source=self.store.record_source(self.admin,self.scope,system='L1',external_id='bounded',content=sentence,operation_id='bounded-source')
        self.enqueue(source);self.process()
        other=self.store.record_source(self.admin,self.scope,system='L1',external_id='bounded-other',content=sentence[:-1]+'!',operation_id='bounded-other-source')
        with patch('seraph_platform.extraction.NEAR_SCAN_ROWS',0):
            self.enqueue(other);result=self.process()
        self.assertEqual(result['state'],'succeeded')
        self.assertEqual(result['result']['review'][0]['reason'],'NEAR_DUPLICATE_SCAN_INCOMPLETE')
        self.assertEqual(result['result']['ingested'],[])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        body,_=self.store._body(self.scope,{'text':sentence})
        with patch('seraph_platform.extraction.NEAR_SCAN_BYTES',0):
            with self.assertRaises(PlatformError) as caught:self.extraction._near(self.scope,body)
        self.assertEqual(caught.exception.code,'NEAR_DUPLICATE_SCAN_INCOMPLETE')

    def test_verified_entity_ids_are_reused_without_creating_a_second_graph(self):
        entity_ids=[]
        for key in ('service','host'):
            entity_ids.append(self.store.create_entity(self.admin,self.scope,namespace='fixture',external_key=key,type_key=key,name=key,operation_id='entity-'+key)['entity_id'])
        self.transport.mode='structured'
        self.extraction.enqueue(self.agent,self.scope,source_id=self.source['source_id'],source_revision=1,model_revision=1,entity_ids=entity_ids)
        completed=self.process()
        self.assertEqual(len(completed['result']['ingested']),1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],2)
        fact=self.store.get_assertion(self.agent,self.scope,completed['result']['ingested'][0]['assertion_id'])
        self.assertIn(fact['body']['subject_id'],entity_ids)

    def test_model_change_from_another_connection_is_not_blocked_and_cannot_commit(self):
        from seraph_platform import PlatformStore
        other=PlatformStore(self.store.path);self.addCleanup(other.close)
        self.enqueue()
        def change():
            values=configuration();values['language']['model']='updated'
            ModelConfiguration(other).configure(self.admin,self.scope,values=values,expected_revision=1,reason='Changed during call',operation_id='change-config')
        self.transport.hook=change
        self.assertEqual(self.process()['state'],'superseded')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)

    def test_read_revocation_during_model_call_cannot_apply_results(self):
        self.enqueue()
        self.transport.hook=lambda:self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['write','work'])
        with self.assertRaises(PlatformError): self.process()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)

    def test_model_cannot_quote_only_a_secret_value_from_a_masked_line(self):
        original='password=synthetic'+chr(10)+'A harmless memory.'
        start=original.index('synthetic')
        output=json.dumps({'schema':'seraph.extraction/1','facts':[{'body':{'text':'synthetic'},'evidence':{'start':start,'end':start+9,'quote':'synthetic'}}]})
        with self.assertRaises(PlatformError) as exc:self.extraction._validate(output,original)
        self.assertEqual(exc.exception.code,'EXTRACTION_SECRET')


    def retract(self, source=None, store=None):
        from seraph_platform.trust import EvidenceTrust
        source=source or self.source;store=store or self.store
        return EvidenceTrust(store).source_attest(self.admin,self.scope,source['source_id'],
            source_revision=1,expected_attestation_revision=0,status='retracted',origin_family='fixture',
            origin_ref='fixture:withdrawal',reason='Explicit fixture withdrawal',operation_id='withdraw')

    def test_withdrawn_source_cannot_enqueue(self):
        self.retract()
        with self.assertRaises(PlatformError) as exc:self.enqueue()
        self.assertEqual(exc.exception.code,'SOURCE_REVIEW_REQUIRED')
        self.assertEqual(self.transport.calls,0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],1) # source review propagation only

    def test_queued_source_withdrawal_prevents_model_call(self):
        job=self.enqueue();self.retract()
        self.assertEqual(self.process()['state'],'failed')
        self.assertEqual(self.extraction.get(self.agent,self.scope,job['id'])['error_code'],'SOURCE_REVIEW_REQUIRED')
        self.assertEqual(self.transport.calls,0)

    def test_withdrawal_during_model_call_blocks_commit_from_other_connection(self):
        from seraph_platform import PlatformStore
        other=PlatformStore(self.store.path);self.addCleanup(other.close)
        job=self.enqueue();self.transport.hook=lambda:self.retract(store=other)
        self.assertEqual(self.process()['state'],'failed')
        self.assertEqual(self.transport.calls,1)
        self.assertEqual(self.extraction.get(self.agent,self.scope,job['id'])['error_code'],'SOURCE_REVIEW_REQUIRED')
        for table in ('assertions','extraction_claims'):
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)

    def test_archive_parent_withdrawal_prevents_extraction(self):
        from seraph_platform.archives import SourceArchives
        archived=SourceArchives(self.store).ensure(self.agent,self.scope,self.source['source_id'],1)
        job=self.enqueue({'source_id':archived});self.retract()
        self.assertEqual(self.process()['state'],'failed')
        self.assertEqual(self.transport.calls,0)
        self.assertEqual(self.extraction.get(self.agent,self.scope,job['id'])['error_code'],'SOURCE_REVIEW_REQUIRED')


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(ExtractionTests(name) for name in (
        'test_withdrawn_source_cannot_enqueue',
        'test_queued_source_withdrawal_prevents_model_call',
        'test_withdrawal_during_model_call_blocks_commit_from_other_connection',
        'test_archive_parent_withdrawal_prevents_extraction',
        'test_extract_persists_evidence_and_retries_reuse_identity',
        'test_invalid_span_or_json_fails_without_partial_ingestion',
        'test_bad_second_claim_rolls_back_first_and_its_receipt',
        'test_unknown_entity_is_reviewed_without_creating_objects',
        'test_source_change_during_model_call_supersedes_result',
        'test_credential_lines_are_masked_before_model_without_offset_drift',
        'test_near_duplicate_is_reviewed_instead_of_automatic_merge',
        'test_incomplete_similarity_scan_holds_proposal_without_ingesting',
        'test_similarity_budget_ignores_incompatible_claim_conditions',
        'test_similarity_candidate_after_budget_is_not_treated_as_no_match',
        'test_exact_identity_reuse_does_not_require_similarity_scan',
        'test_historical_identity_still_requires_review_when_scan_is_bypassed',
        'test_verified_entity_ids_are_reused_without_creating_a_second_graph',
        'test_model_change_from_another_connection_is_not_blocked_and_cannot_commit',
        'test_read_revocation_during_model_call_cannot_apply_results',
        'test_model_cannot_quote_only_a_secret_value_from_a_masked_line'))
