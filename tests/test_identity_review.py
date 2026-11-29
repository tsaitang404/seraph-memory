"""Read-only review fixtures; no network, source mutation, or identity approval."""
from pathlib import Path
import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform.identity_review import CandidateMatcher, display, csv_text, render_html, fact_candidates, review_data, readonly, add_prior_context
from seraph_platform import PlatformStore, Session
from seraph_platform.importer import OfflineImporter
spec=importlib.util.spec_from_file_location('identity_review_builder',ROOT/'scripts/build_identity_review.py')
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)


def entity(key,name,kind='service',aliases=''):
    return {'entity_id':key,'name':name,'entity_type':kind,'aliases':aliases}


def note(key,title,kind='service',**extras):
    return {'noteId':key,'title':title,'type':'text','content':'Local fixture',
            'attributes':[{'type':'label','name':'entityType','value':kind}],**extras}


class CandidateTests(unittest.TestCase):
    def test_same_name_never_auto_confirms_or_hides_duplicate_candidates(self):
        n=note('n','Service');m=CandidateMatcher([entity(1,'Service'),entity(2,'Service')],[],[n],{})
        result=m.candidates(n)
        self.assertEqual(result['status'],'ambiguous_candidates')
        self.assertEqual(result['exact_name_candidate_count'],2)
        self.assertTrue(all(c['requires_review'] for c in result['candidates']))
        self.assertTrue(all(c['rank_is_probability'] is False for c in result['candidates']))

    def test_dns_record_is_not_a_domain_or_zone(self):
        n=note('n','DNS · A example.test','DNS记录')
        result=CandidateMatcher([entity(1,'example.test','domain')],[],[n],{}).candidates(n)
        self.assertEqual(result['status'],'type_conflict')
        self.assertEqual(result['candidates'][0]['type_compatibility'],'conflict')
        z=note('z','Zone · example.test','unknown')
        self.assertEqual(CandidateMatcher([entity(1,'example.test','domain')],[],[z],{}).candidates(z)['status'],'type_conflict')

    def test_alias_is_a_candidate_not_a_merge(self):
        n=note('n','服务 · alist','服务')
        result=CandidateMatcher([entity(1,'OpenList','service','alist, open-list')],[],[n],{}).candidates(n)
        self.assertEqual(result['status'],'name_candidate')
        self.assertIn('exact_alias',result['candidates'][0]['reasons'])

    def test_forward_graph_support_and_reverse_hint_are_distinguished(self):
        n=note('n','Service');n['attributes'].append({'type':'relation','name':'runs_on','value':'host','attributeId':'a'})
        h=note('host','Host','server');entities=[entity(1,'Service'),entity(2,'Host','server')]
        forward={'relation_id':1,'source_entity':1,'target_entity':2,'relation':'runs_on'}
        result=CandidateMatcher(entities,[forward],[n,h],{'host':{'2'}}).candidates(n)
        self.assertEqual(result['status'],'supported_candidate')
        self.assertEqual(result['candidates'][0]['graph_support'][0]['orientation'],'consistent')
        reverse={**forward,'source_entity':2,'target_entity':1}
        result=CandidateMatcher(entities,[reverse],[n,h],{'host':{'2'}}).candidates(n)
        self.assertEqual(result['status'],'name_candidate')
        self.assertEqual(result['candidates'][0]['graph_support'][0]['orientation'],'reverse_projection_hint')

    def test_source_type_conflict_is_not_silently_overridden(self):
        n=note('n','主机 · Host','domain')
        result=CandidateMatcher([entity(1,'Host','server')],[],[n],{}).candidates(n)
        self.assertEqual(result['status'],'source_metadata_conflict')

    def test_short_names_do_not_generate_fuzzy_noise(self):
        n=note('n','ab')
        result=CandidateMatcher([entity(1,'ac')],[],[n],{}).candidates(n)
        self.assertEqual(result['status'],'no_candidate')

    def test_fact_text_match_has_explicit_provenance_and_review_requirement(self):
        f={'fact_id':7,'title':'Fact','content':'A sufficiently long factual statement'}
        n=note('n','Older title',content='<p>A sufficiently long factual statement</p>')
        result=fact_candidates(n,[f])
        self.assertEqual(result['candidates'][0]['legacy_fact_id'],'7')
        self.assertIn('same_normalized_text_different_id',result['candidates'][0]['reasons'])
        self.assertTrue(result['candidates'][0]['requires_review'])

    def test_numeric_reference_representation_is_not_a_claim_of_deletion(self):
        n=note('n','Host',attributes=[{'type':'label','name':'syncKey','value':'001'}])
        ledger=[{'kind':'note','legacy_id':'n','status':'review','reason_code':'MISSING_ENTITY','ordinal':0,'record_json':json.dumps(n)}]
        result=review_data([entity(1,'Host','server')],[],[],[n],ledger,{}, {},{})['invalid_references'][0]
        self.assertFalse(result['absence_confirmed_in_snapshot'])
        self.assertTrue(result['representation_mismatch'])

    def test_missing_relation_fact_can_suggest_an_existing_source_without_rewriting(self):
        entities=[entity(1,'Service'),entity(2,'Host','server')]
        bad={'relation_id':1,'source_entity':1,'target_entity':2,'relation':'uses','fact_id':99}
        good={**bad,'relation_id':2,'fact_id':7}
        ledger=[{'kind':'relation','legacy_id':'1','status':'review','reason_code':'MISSING_FACT','ordinal':0,'record_json':json.dumps(bad)}]
        result=review_data(entities,[{'fact_id':7,'content':'Fact','title':'Local source'}],[bad,good],[],ledger,{}, {},{})['invalid_references'][0]
        self.assertTrue(result['absence_confirmed_in_snapshot'])
        self.assertEqual(result['fact_candidates']['candidates'][0]['legacy_fact_id'],'7')
        self.assertFalse(result['automatic_repair_allowed'])

    def test_credential_redaction_csv_formula_safety_and_html_injection(self):
        self.assertNotIn('fixture-secret',display('api_key=fixture-secret'))
        self.assertIn("'=",csv_text([{'x':'=HYPERLINK("bad")'}],['x']))
        malicious='</script><img src=x onerror=alert(1)>'
        html=render_html({'identity_candidates':[{'title':malicious}],'invalid_references':[]})
        self.assertNotIn(malicious,html)
        self.assertIn('\\u003c/script',html)
        self.assertNotIn('innerHTML',html)
        self.assertIn("connect-src 'none'",html)

    def test_website_service_granularity_is_not_a_source_conflict(self):
        n=note('n','网站 · Blog','服务')
        result=CandidateMatcher([entity(1,'Blog','service')],[],[n],{}).candidates(n)
        self.assertEqual(result['status'],'name_candidate')
        self.assertFalse(result['note_type_conflict'])
        self.assertEqual(result['candidates'][0]['type_compatibility'],'broad')

    def test_prior_export_absence_is_context_not_repair_authority(self):
        report={'invalid_references':[{'reason':'MISSING_ENTITY','missing_legacy_id':'99','deletion_reason_known':False}]}
        prior={'dataset':{'report':{'capturedAt':'2026-11-29T00:00:00Z','databaseEntities':1,'databaseFacts':0}},'entities':[{'legacyEntityId':1}],'memories':[]}
        add_prior_context(report,prior)
        context=report['invalid_references'][0]['prior_export_context']
        self.assertTrue(context['absence_observed'])
        self.assertFalse(report['prior_export']['binding_authority'])
        self.assertFalse(report['invalid_references'][0]['deletion_reason_known'])

    def test_incomplete_prior_coverage_does_not_claim_absence(self):
        report={'invalid_references':[{'reason':'MISSING_ENTITY','missing_legacy_id':'99'}]}
        prior={'dataset':{'report':{'databaseEntities':10,'databaseFacts':0}},'entities':[],'memories':[]}
        add_prior_context(report,prior)
        self.assertFalse(report['invalid_references'][0]['prior_export_context']['absence_observed'])

    def test_fact_bound_note_without_synckey_is_not_a_new_identity_target(self):
        n=note('n','Already bound fact')
        ledger=[{'kind':'note','legacy_id':'n','status':'imported','ordinal':1}]
        report=review_data([],[],[],[n],ledger,{}, {},{},bound_note_ids={'n'})
        self.assertEqual(report['identity_candidates'],[])

    def test_truncating_exact_candidates_does_not_falsely_make_one_unique(self):
        n=note('n','Same name')
        result=CandidateMatcher([entity(i,'Same name') for i in range(10)],[],[n],{}).candidates(n,limit=5)
        self.assertEqual(result['status'],'ambiguous_candidates')
        self.assertEqual(result['exact_name_candidate_count'],10)
        self.assertTrue(result['candidates_truncated'])


class ReadonlyAuditTests(unittest.TestCase):
    def setUp(self):
        scratch=ROOT/'artifacts/identity-review-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.temp.cleanup)
        self.dir=Path(self.temp.name)

    def fixture(self):
        source=self.dir/'source.db';db=sqlite3.connect(source)
        db.executescript('CREATE TABLE entities(entity_id INTEGER PRIMARY KEY,name TEXT,entity_type TEXT,aliases TEXT); CREATE TABLE facts(fact_id INTEGER PRIMARY KEY,content TEXT,title TEXT); CREATE TABLE entity_relations(relation_id INTEGER PRIMARY KEY,source_entity INTEGER,target_entity INTEGER,relation TEXT,fact_id INTEGER); CREATE TABLE fact_entities(fact_id INTEGER,entity_id INTEGER); CREATE TABLE note_map(note_id TEXT,fact_id INTEGER);')
        db.execute("INSERT INTO entities VALUES (1,'Service','service','Svc')")
        db.execute("INSERT INTO facts VALUES (1,'Fixture fact','Fixture')");db.commit();db.close()
        notes=[note('free','Service'),note('dangling','Old host','server',attributes=[{'type':'label','name':'entityType','value':'server'},{'type':'label','name':'syncKey','value':'999'}])]
        notes_path=self.dir/'notes.json';notes_path.write_text(json.dumps({'notes':notes}))
        target=self.dir/'target.db';store=PlatformStore(target)
        ids=store.bootstrap('Fixture','Owner');session=Session(ids['principal_id']);scope=store.create_scope(session,'isolated')
        from seraph_platform.importer import read_legacy_sqlite
        importer=OfflineImporter(store);result=importer.import_data(session,scope,instance_id='fixture',data=read_legacy_sqlite(source,notes))
        importer.rollback(session,result['batch_id']);store.close()
        return source,notes_path,target

    def test_full_audit_is_readonly_and_covers_both_lists(self):
        source,notes,target=self.fixture();before=[p.read_bytes() for p in (source,notes,target)]
        report=builder.audit_and_review(source,notes,target)
        self.assertEqual(len(report['identity_candidates']),1)
        self.assertEqual(len(report['invalid_references']),1)
        self.assertTrue(report['invalid_references'][0]['absence_confirmed_in_snapshot'])
        self.assertEqual([p.read_bytes() for p in (source,notes,target)],before)

    def test_source_or_ledger_drift_is_rejected(self):
        source,notes,target=self.fixture();db=sqlite3.connect(source)
        db.execute("INSERT INTO facts VALUES (2,'New fact','New')");db.commit();db.close()
        with self.assertRaisesRegex(ValueError,'reconciliation'):builder.audit_and_review(source,notes,target)

    def test_pending_wal_is_refused_instead_of_ignored(self):
        path=self.dir/'pending.db';Path(str(path)+'-wal').write_bytes(b'pending')
        with self.assertRaisesRegex(ValueError,'pending WAL'):readonly(path)

    def test_review_regeneration_does_not_overwrite_manual_edits(self):
        out=self.dir/'review';files={'review.csv':'original'}
        builder.write_reports(out,files,{'input':'fixture'})
        self.assertEqual((out/'review.csv').stat().st_mode & 0o777,0o600)
        (out/'review.csv').write_text('manual decision')
        with self.assertRaisesRegex(ValueError,'edited'):builder.write_reports(out,{'review.csv':'new'},{'input':'fixture'},True)
        self.assertEqual((out/'review.csv').read_text(),'manual decision')


if __name__=='__main__':unittest.main()
