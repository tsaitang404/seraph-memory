"""Actual HTTPS fast-forward push of deterministic processing-Skill commits."""
import base64,copy,hashlib,json,subprocess,unittest
from pathlib import Path
import test_git_repository as fixtures
from seraph_platform import PlatformError
from seraph_platform.git_writer import GitWriter,validate_candidate,entries,raw_tree,commit_bytes
from seraph_platform.skill_git import object_id
from seraph_platform.skills import SkillRegistry

class WriterTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RepositoryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.cert,self.password,self.seen=self.f.server();self.repo=Path(self.f.f.f.temp.name)/'web/repo.git'
        subprocess.run(['/usr/bin/git','-C',str(self.repo),'config','http.receivepack','true'],check=True,capture_output=True)
        self.writer=GitWriter(scratch=self.f.scratch,resolver=lambda ref:self.password,ca_file=self.cert)
        self.skills=SkillRegistry(self.f.store);self.skills.save_draft(self.f.owner,self.f.scope,'memory.extract',purpose='extract',instructions='Reviewed publication instructions',expected_revision=0,reason='Synthetic release',operation_id='draft')
        self.skills.publish(self.f.owner,self.f.scope,'memory.extract',expected_revision=1,release_version='1.0.0',reason='Synthetic approval',operation_id='release')
        self.export=self.f.f.api.export(self.f.owner,self.f.scope,skill_id='memory.extract',skill_revision=2)
        self.identity=hashlib.sha256(b'Synthetic publication').hexdigest();self.timestamp=1800000000;self.base=self.f.f.commit
    def prepare(self):return self.writer.prepare(self.f.values,self.base,self.export['document'],self.export['content'],self.identity,self.timestamp)
    def git(self,*args):return subprocess.check_output(['/usr/bin/git','-C',str(self.repo),*args],text=True,stderr=subprocess.DEVNULL).strip()
    def test_prepare_is_read_only_deterministic_and_push_confirms_exact_commit(self):
        plan=self.prepare();self.assertEqual(plan,self.prepare());self.assertEqual(self.git('rev-parse',self.f.values['branch']),self.base)
        attempts=[];result=self.writer.push(self.f.values,plan,self.export['document'],self.export['content'],before_push=lambda:attempts.append(True))
        self.assertEqual(result['state'],'confirmed');self.assertEqual(len(attempts),1);self.assertEqual(self.git('rev-parse',self.f.values['branch']),plan['proof']['commit_id'])
        self.assertEqual(self.git('rev-parse',plan['proof']['commit_id']+'^'),self.base)
        again=self.writer.push(self.f.values,plan,self.export['document'],self.export['content'],before_push=lambda:attempts.append(True));self.assertEqual(again['state'],'confirmed');self.assertEqual(len(attempts),1)
        self.assertEqual(list(self.f.scratch.iterdir()),[])
    def test_new_skill_path_preserves_existing_skill_and_unrelated_tree_entries(self):
        self.skills.save_draft(self.f.owner,self.f.scope,'project.extract',purpose='extract',instructions='Project-specific published extraction',expected_revision=0,reason='New Skill',operation_id='project-draft')
        self.skills.publish(self.f.owner,self.f.scope,'project.extract',expected_revision=1,release_version='1.0.0',reason='Review',operation_id='project-release')
        exported=self.f.f.api.export(self.f.owner,self.f.scope,skill_id='project.extract',skill_revision=2)
        plan=self.writer.prepare(self.f.values,self.base,exported['document'],exported['content'],self.identity,self.timestamp);self.assertIsNone(plan['previous_content'])
        old=self.git('show',self.base+':skills/memory.extract/skill.json')
        self.writer.push(self.f.values,plan,exported['document'],exported['content'])
        self.assertEqual(self.git('show',plan['proof']['commit_id']+':skills/memory.extract/skill.json'),old)
        self.assertEqual(json.loads(self.git('show',plan['proof']['commit_id']+':'+exported['path'])),exported['document'])
    def test_candidate_with_an_extra_file_is_rejected_even_when_all_object_hashes_match(self):
        plan=self.prepare();forged=copy.deepcopy(plan);proof=forged['proof'];root=entries(base64.b64decode(proof['trees'][0]),20);root[b'unapproved.json']=(b'100644',object_id('blob',base64.b64decode(proof['blob']),'sha1'))
        new_root=raw_tree(root);proof['trees'][0]=base64.b64encode(new_root).decode()
        raw=commit_bytes(object_id('tree',new_root,'sha1'),self.base,self.identity,self.timestamp,self.export['document']['skill_id'],self.export['document']['release_version'])
        proof['commit']=base64.b64encode(raw).decode();proof['commit_id']=object_id('commit',raw,'sha1')
        with self.assertRaises(PlatformError) as caught:validate_candidate(forged,self.export['document'],self.base,self.identity,self.timestamp)
        self.assertEqual(caught.exception.code,'GIT_PUBLICATION_SCOPE')
    def advance(self):
        tree=self.git('rev-parse',self.base+'^{tree}')
        commit=self.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit-tree',tree,'-p',self.base,'-m','Concurrent branch update')
        self.git('update-ref',self.f.values['branch'],commit,self.base);return commit
    def test_branch_change_before_push_is_not_overwritten(self):
        plan=self.prepare();other=self.advance()
        with self.assertRaises(PlatformError) as caught:self.writer.push(self.f.values,plan,self.export['document'],self.export['content'])
        self.assertEqual(caught.exception.code,'GIT_REF_CHANGED');self.assertEqual(self.git('rev-parse',self.f.values['branch']),other)
    def test_branch_change_after_preflight_is_protected_by_exact_tip_lease(self):
        plan=self.prepare();other=[]
        with self.assertRaises(PlatformError) as caught:self.writer.push(self.f.values,plan,self.export['document'],self.export['content'],before_push=lambda:other.append(self.advance()))
        self.assertEqual(caught.exception.code,'GIT_PUSH_UNKNOWN');self.assertEqual(self.git('rev-parse',self.f.values['branch']),other[0])
        self.assertEqual(self.writer.observe(self.f.values,plan)['state'],'conflict')

    def test_lost_acknowledgement_is_recovered_by_read_without_another_push(self):
        plan=self.prepare();observe=self.writer.observe;attempts=[]
        def lost(*args,**kwargs):
            from seraph_platform.core import fail
            fail('GIT_FETCH_FAILED','Synthetic lost acknowledgement')
        self.writer.observe=lost
        with self.assertRaises(PlatformError) as caught:
            self.writer.push(self.f.values,plan,self.export['document'],self.export['content'],before_push=lambda:attempts.append(True))
        self.assertEqual(caught.exception.code,'GIT_PUSH_UNKNOWN')
        self.assertEqual(self.git('rev-parse',self.f.values['branch']),plan['proof']['commit_id'])
        self.writer.observe=observe
        self.assertEqual(self.writer.observe(self.f.values,plan)['state'],'confirmed')
        self.writer.push(self.f.values,plan,self.export['document'],self.export['content'],before_push=lambda:attempts.append(True))
        self.assertEqual(attempts,[True])
    def test_confirmation_is_historical_membership_when_branch_has_advanced(self):
        plan=self.prepare();self.writer.push(self.f.values,plan,self.export['document'],self.export['content'])
        self.base=plan['proof']['commit_id'];descendant=self.advance()
        result=self.writer.observe(self.f.values,plan)
        self.assertEqual(result['state'],'confirmed');self.assertEqual(result['tip'],descendant)
        self.assertEqual(result['proof']['commit_id'],plan['proof']['commit_id'])
    def test_invalid_content_and_base_encoding_fail_before_remote_write(self):
        with self.assertRaises(PlatformError):
            self.writer.prepare(self.f.values,self.base,self.export['document'],'{}',self.identity,self.timestamp)
        self.assertEqual(self.seen,[])
        plan=self.prepare();plan['base_trees'][0]+='!'
        with self.assertRaises(PlatformError):
            self.writer.push(self.f.values,plan,self.export['document'],self.export['content'])
        self.assertEqual(self.git('rev-parse',self.f.values['branch']),self.base)
