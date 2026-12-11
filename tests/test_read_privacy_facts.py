"""Pure JSON facts must not become a temporal, evidence or authority cache."""
import json,unittest
from contextlib import nullcontext
from contextvars import copy_context
from threading import Thread
from unittest.mock import patch
from seraph_platform.core import request_authority
from seraph_platform.privacy import credential_like_json
from seraph_platform.read_privacy_facts import PrivacyReadFacts,privacy_read,_CURRENT
from seraph_platform.retrieval import Retrieval
import test_structural_union as fixtures


class PrivacyFactTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.StructuralUnionTests();h.setUp();self.addCleanup(h.doCleanups);self.f=h.f;self.store=h.reader
  self.store.clock=lambda:1800000000.
 def classify(self,owner,raw,fn=credential_like_json,**kw):
  return owner.classify(kw.get('store',self.store),kw.get('session',self.f.agent),kw.get('scope',self.f.scope),json.loads(raw),raw,fn)
 def search(self,**kw):return Retrieval(self.store).search(self.f.agent,self.f.scope,query='memory',layer='L3',**kw)
 def test_full_responses_cursor_hashes_and_conflict_reports_match_original_path(self):
  counts={};pages={}
  for enabled in (False,True):
   pages[enabled]=[];cursor=None
   gate=(nullcontext() if enabled else patch('seraph_platform.read_privacy_facts.privacy_read',side_effect=lambda *a,**kw:nullcontext(None)))
   with gate,patch('seraph_platform.retrieval.credential_like_json',wraps=credential_like_json) as check:
    while True:
     result=self.search(limit=2,cursor=cursor);pages[enabled].append(result);cursor=result['next_cursor']
     if cursor is None:break
    counts[enabled]=check.call_count
  self.assertEqual(pages[True],pages[False]);self.assertEqual(counts[True],18);self.assertEqual(counts[False],108)
  self.assertTrue(all('structural_conflicts' not in row for page in pages[True] for row in page['items']));self.assertEqual(self.store.db.total_changes,0)
 def test_opposite_polarity_conflicts_keep_the_full_native_report(self):
  fact,_=self.f.add('memory opposite',subject_id=self.h.host,predicate='value',object_value={'type':'number','value':0},polarity='negative')
  self.f.store.accept(self.f.admin,self.f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic manual acceptance',operation_id='negative-accept')
  with patch('seraph_platform.read_privacy_facts.privacy_read',side_effect=lambda *a,**kw:nullcontext(None)):native=self.search()
  actual=self.search();self.assertEqual(native,actual);warnings=[r for r in actual['items'] if r.get('requires_conflict_review')]
  self.assertEqual(len(warnings),2);self.assertTrue(all(r['structural_conflicts']['checked_counterparts']==6 for r in warnings))
 def test_raw_501_row_limit_is_unchanged_even_with_reused_json_facts(self):
  with self.f.store.transaction():
   for i in range(6,501):self.h.add(i)
  args=dict(query='memory 500',layer='L3')
  with patch('seraph_platform.read_privacy_facts.privacy_read',side_effect=lambda *a,**kw:nullcontext(None)):native=Retrieval(self.store).search(self.f.agent,self.f.scope,**args)
  actual=Retrieval(self.store).search(self.f.agent,self.f.scope,**args);self.assertEqual(native,actual);self.assertEqual(actual['total'],1)
  self.assertEqual(actual['items'][0]['structural_conflicts']['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT');self.assertFalse(actual['items'][0]['structural_conflicts']['complete']);self.assertEqual(self.store.db.total_changes,0)
 def test_exact_json_only_and_native_classifier_errors_are_never_cached(self):
  calls=[]
  def fn(body,raw):calls.append(raw);return credential_like_json(body,raw)
  clean=json.dumps({'text':'memory clean'});secret=json.dumps({'text':'memory password: synthetic-placeholder-only'})
  with self.store.transaction(read_only=True),privacy_read(self.store,self.f.agent,self.f.scope) as owner:
   self.assertFalse(self.classify(owner,clean,fn));self.assertFalse(self.classify(owner,clean,fn));self.assertTrue(self.classify(owner,secret,fn));self.assertTrue(self.classify(owner,secret,fn));self.assertEqual(len(calls),2)
   spaced=json.dumps({'text':'memory clean'},indent=2);self.classify(owner,spaced,fn);self.assertEqual(len(calls),3)
   def fail(body,raw):raise RuntimeError('synthetic classifier failure')
   for _ in range(2):
    with self.assertRaises(RuntimeError):self.classify(owner,clean,fail)
   self.assertEqual(owner.entries,{})
  self.assertTrue(owner.closed);self.assertEqual(owner.accounted,0);self.assertIsNone(_CURRENT.get())
 def test_scope_principal_and_delegated_authority_do_not_share_retained_facts(self):
  raw=json.dumps({'text':'memory clean'});calls=[]
  def fn(body,encoded):calls.append(encoded);return False
  with self.store.transaction(read_only=True),privacy_read(self.store,self.f.agent,self.f.scope) as owner:
   self.classify(owner,raw,fn)
   self.classify(owner,raw,fn,scope='different-scope');self.classify(owner,raw,fn,session=self.f.admin)
   with request_authority([self.f.scope],{'read'}):
    self.classify(owner,raw,fn)
    with privacy_read(self.store,self.f.agent,self.f.scope) as nested:self.assertIsNot(nested,owner);self.classify(nested,raw,fn)
   self.classify(owner,raw,fn);self.assertEqual(len(calls),5)
 def test_nested_savepoint_rollback_invalidates_the_old_snapshot_fact(self):
  raw=json.dumps({'text':'memory clean'});calls=[]
  def fn(body,encoded):calls.append(encoded);return False
  with self.store.transaction(read_only=True),privacy_read(self.store,self.f.agent,self.f.scope) as owner:
   self.classify(owner,raw,fn)
   with self.assertRaises(RuntimeError):
    with self.store.transaction():raise RuntimeError('Synthetic nested rollback')
   self.classify(owner,raw,fn);self.assertEqual(len(calls),2)
   with privacy_read(self.store,self.f.agent,self.f.scope) as newer:self.assertIsNone(newer)
 def test_writer_transactions_have_no_shared_read_facts(self):
  with self.f.store.transaction(),privacy_read(self.f.store,self.f.admin,self.f.scope) as owner:self.assertIsNone(owner)
  with privacy_read(self.f.store,self.f.admin,self.f.scope) as owner:self.assertIsNone(owner)
 def test_ordinary_l2_does_not_allocate_or_retain_json_facts(self):
  with patch.object(PrivacyReadFacts,'__init__',side_effect=AssertionError('L3 traversal only')):
   result=Retrieval(self.store).search(self.f.agent,self.f.scope,query='memory',layer='L2')
  self.assertEqual(result['total'],6);self.assertIsNone(_CURRENT.get())
 def test_thread_context_inheritance_cannot_use_parent_facts(self):
  raw=json.dumps({'text':'memory clean'});calls=[]
  def fn(body,encoded):calls.append(encoded);return False
  with self.store.transaction(read_only=True),privacy_read(self.store,self.f.agent,self.f.scope) as owner:
   self.classify(owner,raw,fn);context=copy_context();thread=Thread(target=lambda:context.run(self.classify,owner,raw,fn));thread.start();thread.join(5);self.assertFalse(thread.is_alive());self.classify(owner,raw,fn);self.assertEqual(len(calls),2)
 def test_entry_and_byte_limits_fall_back_without_dropping_classification(self):
  first=json.dumps({'text':'memory first'});second=json.dumps({'text':'memory second'});calls=[]
  def fn(body,raw):calls.append(raw);return credential_like_json(body,raw)
  with patch.object(PrivacyReadFacts,'ENTRIES',1),self.store.transaction(read_only=True),privacy_read(self.store,self.f.agent,self.f.scope) as owner:
   for raw in (first,second,second,first):self.assertFalse(self.classify(owner,raw,fn))
   self.assertEqual(len(calls),3);self.assertEqual(len(owner.entries),1);self.assertLessEqual(owner.peak,owner.BYTES)
  calls.clear()
  with patch.object(PrivacyReadFacts,'BYTES',PrivacyReadFacts.HEADER+200),self.store.transaction(read_only=True),privacy_read(self.store,self.f.agent,self.f.scope) as owner:
   self.classify(owner,first,fn);self.classify(owner,first,fn);self.assertEqual(len(calls),2);self.assertEqual(len(owner.entries),0);self.assertLessEqual(owner.peak,owner.BYTES)
 def test_returned_bodies_are_fresh_and_no_fact_survives_another_search(self):
  first=self.search();first['items'][0]['body']['text']='Caller-local modified body'
  with patch('seraph_platform.retrieval.credential_like_json',wraps=credential_like_json) as classifier:second=self.search()
  self.assertEqual(classifier.call_count,6);self.assertNotIn('Caller-local modified body',[row['body']['text'] for row in second['items']]);self.assertIsNone(_CURRENT.get())
 def test_native_error_propagates_and_releases_read_transaction(self):
  with patch('seraph_platform.retrieval.credential_like_json',side_effect=RuntimeError('synthetic')):
   with self.assertRaisesRegex(RuntimeError,'synthetic'):self.search()
  self.assertFalse(self.store.db.in_transaction);self.assertIsNone(_CURRENT.get())
 def test_source_update_after_a_completed_search_is_requalified(self):
  first=self.search();fact,source=self.h.facts[0];row=self.f.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(source['source_id'],)).fetchone()
  self.f.store.record_source(self.f.admin,self.f.scope,system=row['system'],external_id=row['external_id'],content='Synthetic changed source',expected_revision=1,operation_id='changed-source')
  after=self.search();self.assertEqual(first['total'],6);self.assertEqual(after['total'],5);self.assertNotIn(fact['assertion_id'],[r['assertion_id'] for r in after['items']]);self.assertEqual(self.store.db.total_changes,0)
