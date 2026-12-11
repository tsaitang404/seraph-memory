"""Exact metadata history cannot turn damaged or stopped tags into empty state."""
import unittest
from unittest.mock import patch
import test_platform_core as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.knowledge_views import KnowledgeViews,TAG_SYSTEM

class TagHistoryTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.entity=self.f.entity()['entity_id'];self.api=KnowledgeViews(self.f.store)
 def get(self,**kw):return self.api.tags_get(self.f.agent,self.f.scope,entity_id=self.entity,**kw)
 def set(self,tags,version=0):return self.api.tags_set(self.f.agent,self.f.scope,entity_id=self.entity,tags=tags,expected_revision=version,reason='Synthetic canonical label history',operation_id='tag-history-'+str(version))
 def test_exact_history_zero_clear_and_reopen_preserve_current_head(self):
  zero=self.get();first=self.set([' HOST ','生产']);second=self.set([],1);before=list(self.f.store.db.iterdump())
  self.assertEqual(self.get(tags_revision=0),zero);self.assertEqual(self.get(tags_revision=1),first);self.assertEqual(self.get(),second);self.assertEqual(list(self.f.store.db.iterdump()),before)
  other=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:self.assertEqual(KnowledgeViews(other).tags_get(self.f.agent,self.f.scope,entity_id=self.entity,tags_revision=1),first)
  finally:other.close()
 def test_falsey_or_noncanonical_source_is_not_silently_repaired_to_empty(self):
  for index,raw in enumerate(('{}','null','false','0','["x","x"]','["HOST"]','["z","a"]','[""]','["a",1]','["password=synthetic-private"]','["'+'a'*5000+'"]')):
   self.f.store.record_source(self.f.agent,self.f.scope,system=TAG_SYSTEM,external_id=self.entity,content=raw,expected_revision=index,operation_id='invalid-tag-history-'+str(index))
   before=list(self.f.store.db.iterdump())
   with self.assertRaises(PlatformError) as error:self.get()
   self.assertEqual(error.exception.code,'IMPORT_INTEGRITY');self.assertEqual(list(self.f.store.db.iterdump()),before)
  with self.assertRaises(PlatformError):self.set(['replacement'],index+1)
 def test_unicode_expansion_from_existing_writer_is_valid_history(self):
  saved=self.set(['\ufdfa'*4,'\u00a8','\u03aa\u0315\u0300']);self.assertGreater(max(map(len,saved['tags'])),64);self.assertEqual(self.get(),saved);self.assertEqual(self.get(tags_revision=1),saved)
 def test_invalid_or_unavailable_revisions_and_foreign_scope_do_not_mutate(self):
  self.set(['production']);f=self.f;before=list(f.store.db.iterdump())
  for selected in (-1,True,1.5,'1',2**63,99):
   with self.assertRaises(PlatformError):self.get(tags_revision=selected)
  with self.assertRaises(PlatformError):self.api.tags_get(f.agent,f.private,entity_id=self.entity,tags_revision=0)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_source_read_tamper_fails_hash_check_without_rewriting_source(self):
  saved=self.set(['production']);f=self.f;native=f.store.get_source;before=list(f.store.db.iterdump())
  def tampered(*args,**kw):return dict(native(*args,**kw),content='[]')
  with patch.object(f.store,'get_source',side_effect=tampered),self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'IMPORT_INTEGRITY');self.assertEqual(list(f.store.db.iterdump()),before);self.assertEqual(self.get(),saved)
 def test_stopped_tag_source_does_not_fall_back_to_empty(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  self.set(['production']);f=self.f;source=f.store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=? AND external_id=?',(f.scope,TAG_SYSTEM,self.entity)).fetchone()[0]
  requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic label source stop',operation_id='tag-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='tag-stop-apply',confirm_local_stop=True)
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED')
  with self.assertRaises(PlatformError):self.set(['replacement'],1)
  self.assertEqual(self.get(tags_revision=0)['revision'],0)
 def test_noncanonical_identity_is_rejected_not_reported_as_empty_metadata(self):
  saved=self.set(['production']);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.tags_get(self.f.agent,self.f.scope,entity_id=' '+self.entity+' ')
  with self.assertRaises(PlatformError):self.api.tags_set(self.f.agent,self.f.scope,entity_id=' '+self.entity+' ',tags=['production'],expected_revision=1,reason='Padded identity',operation_id='padded-tag-no-change')
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.get(),saved)

 def test_legacy_casefold_output_need_not_be_idempotent_as_literal_text(self):
  import unicodedata
  saved=self.set(['\u03aa\u0315\u0300']);value=saved['tags'][0]
  self.assertNotEqual(value,unicodedata.normalize('NFKC',value).casefold());before=list(self.f.store.db.iterdump());self.assertEqual(self.get(),saved);self.assertEqual(list(self.f.store.db.iterdump()),before)
