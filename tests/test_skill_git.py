"""Actual local Git objects, transaction and provenance validation; no network."""
import base64
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import unittest
import test_platform_service as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.skills import SkillRegistry
from seraph_platform.skill_git import SkillGit,verify
from seraph_platform.skill_git_reader import read_skill


class SkillGitTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.actor=self.f.agent;self.scope=self.f.scope;self.skills=SkillRegistry(self.store);self.api=SkillGit(self.store)
        self.repo=Path(self.f.temp.name)/'repo';self.repo.mkdir();self.git('init','--quiet')
        self.export=self.api.export(self.actor,self.scope,skill_id='memory.extract')
        self.path=self.export['path'];file=self.repo/self.path;file.parent.mkdir(parents=True);file.write_text(self.export['content'])
        self.git('add','--',self.path);self.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit','--quiet','-m','Synthetic Skill')
        self.commit=self.git('rev-parse','HEAD').strip();self.proof=read_skill(self.repo,self.commit,self.path)
    def git(self,*args):
        return subprocess.check_output(['/usr/bin/git','-C',str(self.repo),*args],env={**os.environ,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_TERMINAL_PROMPT':'0'},stderr=subprocess.DEVNULL,text=True)
    def plan(self):return self.api.preview(self.actor,self.scope,repository_label='synthetic-skills',proof=self.proof)
    def apply(self,plan,op='import'):
        return self.api.import_draft(self.actor,self.scope,repository_label='synthetic-skills',proof=self.proof,plan_digest=plan['plan_digest'],expected_revision=plan['expected_revision'],reason='Review imported prompt',operation_id=op)
    def test_git_commit_path_and_content_are_verified_but_repository_trust_is_not_claimed(self):
        doc,p=verify(self.proof);self.assertEqual(doc,self.export['document']);self.assertFalse(p['repository_membership_verified']);self.assertFalse(p['signature_verified'])
        before=self.store.db.total_changes;plan=self.plan();self.assertEqual(self.store.db.total_changes,before)
        result=self.apply(plan);self.assertEqual(result['state'],'draft');self.assertEqual(self.apply(plan),result)
        self.assertEqual(self.skills.get(self.actor,self.scope,'memory.extract')['revision'],0)
        self.assertTrue(self.apply(self.plan(),'duplicate-import')['already_imported'])
        self.assertEqual(len(self.api.links(self.actor,self.scope,skill_id='memory.extract')['items']),1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.db.execute('DELETE FROM skill_git_links')
    def test_tampered_commit_tree_blob_or_wrong_path_reject_before_any_draft(self):
        for field in ('commit','trees','blob','path'):
            proof=json.loads(json.dumps(self.proof))
            if field=='trees':proof[field][0]=base64.b64encode(b'altered').decode()
            elif field=='path':proof[field]='skills/wrong/skill.json'
            else:proof[field]=base64.b64encode(b'altered').decode()
            with self.subTest(field=field),self.assertRaises(PlatformError):self.api.preview(self.actor,self.scope,repository_label='synthetic',proof=proof)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM skill_heads').fetchone()[0],0)
    def test_stale_plan_and_cross_scope_cannot_create_draft(self):
        plan=self.plan();self.skills.save_draft(self.actor,self.scope,'memory.extract',purpose='extract',instructions='Concurrent edit',expected_revision=0,reason='Changed',operation_id='concurrent')
        with self.assertRaises(PlatformError):self.apply(plan)
        with self.assertRaises(PlatformError):self.api.preview(self.actor,self.f.private,repository_label='synthetic',proof=self.proof)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM skill_git_links').fetchone()[0],0)
    def test_git_reader_never_executes_hooks_or_reads_worktree_instead_of_commit(self):
        marker=self.repo/'hook-ran';hook=self.repo/'.git/hooks/post-checkout';hook.write_text('#!/bin/sh\ntouch '+str(marker)+'\n');hook.chmod(0o700)
        (self.repo/self.path).write_text('Dirty unrelated working content')
        self.assertEqual(read_skill(self.repo,self.commit,self.path),self.proof);self.assertFalse(marker.exists())
        for path in ('../secret.json','skills/../secret.json','/skill.json','skills/.git/skill.json'):
            with self.subTest(path=path),self.assertRaises(PlatformError):read_skill(self.repo,self.commit,path)
        with self.assertRaises(PlatformError):read_skill(self.repo,'HEAD',self.path)
    def test_import_and_mapping_roll_back_together_and_reopen(self):
        plan=self.plan();self.store.db.execute("CREATE TRIGGER reject_link BEFORE INSERT ON skill_git_links BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.apply(plan)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM skill_heads').fetchone()[0],0)
        self.store.db.execute('DROP TRIGGER reject_link');result=self.apply(plan)
        other=PlatformStore(self.store.path)
        try:self.assertEqual(SkillGit(other).links(self.actor,self.scope,skill_id='memory.extract')['items'][0]['skill_revision'],result['revision'])
        finally:other.close()
    def test_http_accepts_object_proof_and_exports_only_published_content(self):
        status,r=self.f.call('skill_git_preview',repository_label='synthetic-skills',proof=self.proof);self.assertEqual(status,200)
        status,result=self.f.call('skill_git_import',repository_label='synthetic-skills',proof=self.proof,plan_digest=r['result']['plan_digest'],expected_revision=0,reason='HTTP review',operation_id='http-import');self.assertEqual(status,200)
        self.assertFalse(result['result']['published'])
        self.assertEqual(self.f.call('skill_git_export',skill_id='memory.extract',skill_revision=1)[0],404)
        self.assertEqual(self.f.call('skill_git_export',skill_id='memory.extract')[1]['result']['document']['source_revision'],0)
    def test_published_release_commit_binding_requires_exact_label_content_and_administrator(self):
        self.skills.save_draft(self.actor,self.scope,'memory.extract',purpose='extract',instructions='Reviewed release instructions',expected_revision=0,reason='Draft',operation_id='release-draft')
        release=self.skills.publish(self.f.owner,self.scope,'memory.extract',expected_revision=1,release_version='1.0.0',reason='Review',operation_id='release')
        exported=self.api.export(self.actor,self.scope,skill_id='memory.extract',skill_revision=release['revision'])
        (self.repo/self.path).write_text(exported['content']);self.git('add','--',self.path);self.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit','--quiet','-m','Release')
        proof=read_skill(self.repo,self.git('rev-parse','HEAD').strip(),self.path)
        args=dict(repository_label='synthetic-skills',proof=proof,skill_revision=2,expected_revision=2,reason='Bind reviewed release',operation_id='bind-release')
        with self.assertRaises(PlatformError):self.api.bind_release(self.actor,self.scope,**args)
        result=self.api.bind_release(self.f.owner,self.scope,**args);self.assertEqual(self.api.bind_release(self.f.owner,self.scope,**args),result)
        self.assertFalse(result['repository_membership_verified']);self.assertFalse(result['repository_written'])
        with self.assertRaises(PlatformError):self.api.bind_release(self.f.owner,self.scope,**{**args,'proof':self.proof,'operation_id':'mismatch'})
        self.assertEqual(self.api.links(self.actor,self.scope,skill_id='memory.extract')['items'][0]['direction'],'release')
    def test_sha256_git_repository_has_exact_object_proof(self):
        repo=Path(self.f.temp.name)/'sha256';repo.mkdir()
        subprocess.run(['/usr/bin/git','init','--quiet','--object-format=sha256',str(repo)],check=True,capture_output=True)
        old=self.repo;self.repo=repo
        try:
            file=repo/self.path;file.parent.mkdir(parents=True);file.write_text(self.export['content'])
            self.git('add','--',self.path);self.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit','--quiet','-m','SHA256')
            proof=read_skill(repo,self.git('rev-parse','HEAD').strip(),self.path);doc,meta=verify(proof)
            self.assertEqual(meta['algorithm'],'sha256');self.assertEqual(doc,self.export['document'])
        finally:self.repo=old
    def test_executable_or_symlink_skill_blobs_are_not_imported(self):
        file=self.repo/self.path;file.chmod(0o755);self.git('add','--',self.path);self.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit','--quiet','-m','Executable rejected')
        with self.assertRaises(PlatformError):read_skill(self.repo,self.git('rev-parse','HEAD').strip(),self.path)
        file.unlink();file.symlink_to('../outside.json');self.git('add','--',self.path);self.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit','--quiet','-m','Link rejected')
        with self.assertRaises(PlatformError):read_skill(self.repo,self.git('rev-parse','HEAD').strip(),self.path)
    def test_non_skill_json_and_changed_core_contract_are_rejected_by_reader(self):
        file=self.repo/self.path
        for index,document in enumerate(({'private_memory':'This is not a Skill'}, {**self.export['document'],'manifest':{**self.export['document']['manifest'],'permissions':'admin'}})):
            file.write_text(json.dumps(document));self.git('add','--',self.path);self.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit','--quiet','-m','Invalid document '+str(index))
            with self.assertRaises(PlatformError):read_skill(self.repo,self.git('rev-parse','HEAD').strip(),self.path)
