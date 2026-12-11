"""Real cache replacement guards retain explicit obligations without semantic claims."""
import json,unittest
import test_memory_cache as fixtures
from seraph_platform import PlatformError
from seraph_platform.processing import CacheProcessing
from seraph_platform.compression_protection import protected_parts,validate_preservation,OPEN,CLOSE


class CompressionProtectionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
 def create(self,prefix,**kw):
  self.original=prefix+'\nKeep this decision. '+('Transient detail. '*50)
  return self.f.create(content=self.original,capacity_chars=400,**kw)['cache_id']
 def head(self,key):return self.f.cache.get(self.f.agent,self.f.scope,key)
 def manual(self,key,content,revision=1):
  return CacheProcessing(self.f.store).manual_summary(self.f.agent,self.f.scope,cache_id=key,content=content,expected_revision=revision,
   expected_processing_revision=1,expected_model_revision=1,reason='Synthetic protected summary',operation_id='protected-manual-'+str(revision))
 def test_model_omission_fails_and_original_archive_and_head_remain(self):
  key=self.create('- [ ] Verify the migration before shutdown.')
  result=self.f.compress();self.assertEqual(result['state'],'failed')
  self.assertEqual(self.head(key)['content'],self.original);self.assertEqual(self.head(key)['revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT error_code FROM jobs WHERE kind=\'memory.compress\'').fetchone()[0],'COMPRESSION_PROTECTED')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM cache_compressions').fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM l1_archives').fetchone()[0],1)
 def test_model_preserves_block_markers_and_open_tasks_with_continuation(self):
  block=OPEN+'\nDo not restart Hermes.\n'+CLOSE
  task='- [ ] Verify service\n  Retain the existing access path.';prefix=block+'\n'+task
  key=self.create(prefix);calls=[]
  def language(values,*,instructions,content):
   request=json.loads(content);calls.append(request)
   self.assertEqual(request['protected_parts'],[block,task]);self.assertIn('verbatim',instructions)
   return json.dumps(dict(schema='seraph.compression/1',items=[dict(text=prefix,evidence=[dict(start=0,end=len(prefix),quote=prefix)])]))
  self.f.cache.transport.language=language
  self.assertEqual(self.f.compress()['state'],'succeeded');self.assertEqual(len(calls),1)
  self.assertEqual(self.head(key)['content'],prefix);self.assertEqual(protected_parts(self.head(key)['content']),[block,task])
 def test_manual_omission_is_atomic_and_does_not_enqueue_extraction(self):
  key=self.create('- [ ] Verify the migration.',auto_compress=False);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.manual(key,'Keep decision.')
  self.assertEqual(error.exception.code,'COMPRESSION_PROTECTED');self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_manual_preserves_constraint_and_second_summary_cannot_drop_it(self):
  block=OPEN+'\nPreserve service access.\n'+CLOSE
  key=self.create(block,auto_compress=False)
  processing=CacheProcessing(self.f.store);processing.enqueue(self.f.agent,self.f.scope,cache_id=key,action='extract',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,operation_id='protected-prepare-extract')
  self.f.extract_pending();self.assertEqual(self.manual(key,block+'\nKeep decision.')['state'],'succeeded')
  self.assertEqual(self.head(key)['revision'],2);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.manual(key,'Keep decision.',revision=2)
  self.assertEqual(error.exception.code,'COMPRESSION_PROTECTED');self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_unbalanced_and_nested_blocks_fail_before_model_request(self):
  for prefix in (OPEN+'\nunfinished',CLOSE,OPEN+'\n'+OPEN+'\n'+CLOSE+'\n'+CLOSE):
   with self.subTest(prefix=prefix):
    key=self.create(prefix,name='memory/protected-'+str(len(prefix))+'.md',operation_id='protected-'+str(len(prefix)))
    calls=self.f.transport.calls;self.assertEqual(self.f.compress()['state'],'failed')
    self.assertEqual(self.f.transport.calls,calls);self.assertEqual(self.head(key)['revision'],1)
 def test_completed_tasks_are_not_unfinished_but_open_numbered_tasks_are(self):
  original='- [x] Finished\n1. [ ] Retest\n  Do not disconnect\n\nOrdinary detail'
  self.assertEqual(protected_parts(original),['1. [ ] Retest\n  Do not disconnect'])
  validate_preservation(original,'1. [ ] Retest\n  Do not disconnect')
  with self.assertRaises(PlatformError):validate_preservation(original,'1. [x] Retest\n  Do not disconnect')
 def test_ordinary_prose_remains_unverified_instead_of_claiming_semantic_coverage(self):
  self.assertEqual(protected_parts('An important plain prose sentence.'),[])
  validate_preservation('An important plain prose sentence.','A summary.')
 def test_credential_like_protected_content_is_not_sent_to_model(self):
  key=self.create(OPEN+'\npassword=synthetic-not-a-real-secret\n'+CLOSE)
  self.assertEqual(self.f.compress()['state'],'failed')
  self.assertEqual(self.f.transport.calls,0);self.assertEqual(self.head(key)['revision'],1)
