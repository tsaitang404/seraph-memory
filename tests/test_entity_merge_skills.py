"""Local Skill/Git history and pinned processing versions survive correction."""
import json,os,subprocess,unittest
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformError,JobQueue
from seraph_platform.skills import SkillRegistry
from seraph_platform.skill_git import SkillGit
from seraph_platform.skill_git_reader import read_skill
from seraph_platform.skill_identity_retention import SKILL_TABLES,skill_reference_contract
from seraph_platform.cache import MemoryCache
from seraph_platform.processing import CacheProcessing
import test_entity_merge_core as fixtures

class SkillRetentionTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.CoreMergeTests();h.setUp();self.addCleanup(h.doCleanups)
  f=self.f=h.f;self.skills=SkillRegistry(f.store);self.git=SkillGit(f.store)
  self.instructions='Synthetic instructions for host '+h.ids[0]+'. Preserve uncertainty.'
  self.skills.save_draft(f.admin,f.scope,'memory.extract',purpose='extract',instructions=self.instructions,expected_revision=0,reason='Synthetic draft',operation_id='merge-skill-draft')
  self.skills.publish(f.admin,f.scope,'memory.extract',expected_revision=1,release_version='1.0.0',reason='Synthetic reviewed release',operation_id='merge-skill-release')
  self.cache=MemoryCache(f.store).create(f.admin,f.scope,name='memory/SKILL.md',content='Synthetic work input',auto_compress=False,operation_id='merge-skill-cache')['cache_id']
  h.plan=h.preview()
 def snapshot(self):return {t:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in sorted(SKILL_TABLES)}
 def undo(self):return self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='core-merge',reason='Synthetic keep Skill state',operation_id='skill-merge-undo')
 def local_proof(self):
  f=self.f;root=Path(f.temp.name)/'skill-repository';root.mkdir();export=self.git.export(f.admin,f.scope,skill_id='memory.extract')
  target=root/export['path'];target.parent.mkdir(parents=True);target.write_text(export['content'])
  env={**os.environ,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_TERMINAL_PROMPT':'0'}
  def git(*args):return subprocess.check_output(['/usr/bin/git','-C',str(root),*args],env=env,stderr=subprocess.DEVNULL,text=True).strip()
  git('init','--quiet');git('add','--',export['path']);git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit','--quiet','-m','Synthetic local Skill')
  return read_skill(root,git('rev-parse','HEAD'),export['path'])
 def bind_offline(self):
  f=self.f;proof=self.local_proof();plan=self.git.preview(f.admin,f.scope,repository_label='synthetic-skills',proof=proof)
  return self.git.bind_release(f.admin,f.scope,repository_label='synthetic-skills',proof=proof,skill_revision=2,expected_revision=plan['expected_revision'],reason='Synthetic offline release link',operation_id='merge-offline-release')
 def test_merge_and_compensation_preserve_skill_versions_and_cache_pins(self):
  f=self.f;before=self.snapshot()
  with patch.object(SkillRegistry,'get',side_effect=AssertionError('Correction must not read Skill instructions')):self.h.apply();self.undo()
  self.assertEqual(self.snapshot(),before);self.assertEqual(self.skills.get(f.admin,f.scope,'memory.extract')['manifest']['instructions'],self.instructions)
  self.assertEqual(CacheProcessing(f.store).bindings_get(f.admin,f.scope,cache_id=self.cache)['skills']['extract']['revision'],2)
 def test_later_release_survives_compensation_without_rebinding_existing_cache(self):
  f=self.f;self.h.apply()
  self.skills.save_draft(f.admin,f.scope,'memory.extract',purpose='extract',instructions='Synthetic later instructions',expected_revision=2,reason='Synthetic new draft',operation_id='skill-later-draft')
  self.skills.publish(f.admin,f.scope,'memory.extract',expected_revision=3,release_version='1.1.0',reason='Synthetic later release',operation_id='skill-later-release')
  after=self.snapshot();self.undo();self.assertEqual(self.snapshot(),after);self.assertEqual(self.skills.get(f.admin,f.scope,'memory.extract')['revision'],4)
  self.assertEqual(CacheProcessing(f.store).bindings_get(f.admin,f.scope,cache_id=self.cache)['skills']['extract']['revision'],2)
 def test_actual_local_git_inclusion_receipt_survives_without_attesting_remote_trust(self):
  f=self.f;self.bind_offline();self.h.plan=self.h.preview();before=self.snapshot();self.h.apply();self.undo();self.assertEqual(self.snapshot(),before)
  links=self.git.links(f.admin,f.scope,skill_id='memory.extract');self.assertEqual(len(links['items']),1)
  gate=self.h.preview()['scope_reference_contract']['skill_reference_contract'];self.assertFalse(gate['repository_trust_changed']);self.assertFalse(gate['remote_git_operation_performed'])
 def test_pending_remote_request_remains_separately_blocked(self):
  f=self.f;job=JobQueue(f.store).enqueue(f.admin,f.scope,kind='synthetic.git-read',dedupe_key='skill-git-request',payload={});JobQueue(f.store).cancel(f.admin,f.scope,job['id'])
  f.store.db.execute('INSERT INTO git_repository_requests VALUES (?,?,?,?,?,?,?)',(job['id'],f.scope,f.admin.principal_id,1,'a'*64,'Synthetic pending Git marker',f.store.clock()))
  gate=self.h.preview()['scope_reference_contract'];self.assertFalse(gate['supported']);self.assertIn('git_repository_requests',gate['unreviewed_tables'])
  with self.assertRaises(PlatformError):self.h.apply()
 def test_new_skill_columns_and_unscoped_remote_provenance_bridges_require_review(self):
  f=self.f;self.bind_offline();link=f.store.db.execute('SELECT id FROM skill_git_links').fetchone()[0]
  job=JobQueue(f.store).enqueue(f.admin,f.scope,kind='synthetic.git-read',dedupe_key='skill-observation',payload={});JobQueue(f.store).cancel(f.admin,f.scope,job['id'])
  f.store.db.execute('INSERT INTO git_repository_requests VALUES (?,?,?,?,?,?,?)',(job['id'],f.scope,f.admin.principal_id,1,'b'*64,'Synthetic observation marker',f.store.clock()))
  f.store.db.execute('INSERT INTO git_repository_observations VALUES (?,?,?,?,?,?,?,?,?,?,?)',(job['id'],f.scope,1,'synthetic-skills','https://example.invalid/repo','main','a'*40,'skills/memory.extract/skill.json','c'*64,f.admin.principal_id,f.store.clock()))
  f.store.db.execute('INSERT INTO skill_git_link_observations VALUES (?,?)',(link,job['id']))
  with f.store.transaction(read_only=True):gate=skill_reference_contract(f.store,f.scope)
  self.assertFalse(gate['supported']);self.assertIn('REMOTE_GIT_BINDING_REVIEW_REQUIRED',gate['reason_codes'])
  f.store.db.execute('ALTER TABLE skill_revisions ADD COLUMN unreviewed_entity_id TEXT')
  with f.store.transaction(read_only=True):self.assertIn('SKILL_REFERENCE_SCHEMA_UNREVIEWED',skill_reference_contract(f.store,f.scope)['reason_codes'])
 def test_contract_requires_snapshot_and_preview_contains_no_instructions(self):
  with self.assertRaises(PlatformError):skill_reference_contract(self.f.store,self.f.scope)
  value=self.h.preview();self.assertNotIn(self.instructions,json.dumps(value));self.assertFalse(value['execution_available'])
 def test_other_scopes_remote_bridge_does_not_block_or_disclose_current_skill_state(self):
  f=self.f;other=f.store.create_scope(f.admin,'Synthetic separate Skill scope');proof=self.local_proof()
  plan=self.git.preview(f.admin,other,repository_label='separate-skills',proof=proof)
  linked=self.git.import_draft(f.admin,other,repository_label='separate-skills',proof=proof,plan_digest=plan['plan_digest'],expected_revision=plan['expected_revision'],reason='Synthetic separate import',operation_id='separate-skill-import')
  job=JobQueue(f.store).enqueue(f.admin,other,kind='synthetic.git-read',dedupe_key='separate-observation',payload={});JobQueue(f.store).cancel(f.admin,other,job['id'])
  f.store.db.execute('INSERT INTO git_repository_requests VALUES (?,?,?,?,?,?,?)',(job['id'],other,f.admin.principal_id,1,'d'*64,'Synthetic separate marker',f.store.clock()))
  f.store.db.execute('INSERT INTO git_repository_observations VALUES (?,?,?,?,?,?,?,?,?,?,?)',(job['id'],other,1,'separate-skills','https://example.invalid/separate','main','a'*40,'skills/memory.extract/skill.json','e'*64,f.admin.principal_id,f.store.clock()))
  f.store.db.execute('INSERT INTO skill_git_link_observations VALUES (?,?)',(linked['link_id'],job['id']))
  value=self.h.preview();self.assertTrue(value['scope_reference_contract']['supported']);self.assertNotIn(other,json.dumps(value))
  before=self.snapshot();self.h.apply();self.assertEqual(self.snapshot(),before)
