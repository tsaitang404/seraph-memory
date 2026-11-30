"""Opt-in real Hermes prompt readers after native profile delivery; no model calls.

The source path must be selected explicitly. Synthetic profile home only; never
inspect a real session or infer that production Agent sessions have reloaded.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import test_profile_apply as fixtures


@unittest.skipUnless(os.environ.get('SERAPH_HERMES_SOURCE'), 'Explicit Hermes checkout required')
class ProfilePromptLifecycleTests(unittest.TestCase):
    def test_delivered_profile_enters_new_prompt_and_existing_memory_snapshot_stays_frozen(self):
        fixture=fixtures.ApplyTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture._deliver()
        code='''
import sys,json,os
from pathlib import Path
params=json.load(sys.stdin)
source=Path(params['source']).resolve();home=Path(params['home']).resolve()
os.environ['HERMES_HOME']=str(home)
sys.path.insert(0,str(source))
from agent import prompt_builder
from tools import memory_tool_store
assert Path(prompt_builder.__file__).resolve().is_relative_to(source)
assert Path(memory_tool_store.__file__).resolve().is_relative_to(source)
from hermes_constants import get_hermes_home
assert Path(get_hermes_home()).resolve()==home
MemoryStore=memory_tool_store.MemoryStore
store=MemoryStore();store.load_from_disk()
first=store.format_for_system_prompt('user')
assert 'Desired USER.md' in first
soul=prompt_builder.load_soul_md(home_override=home)
assert 'Desired SOUL.md' in soul
# Save the actual first build as a host would; writing files cannot change it.
frozen=soul+'\\n'+first
(home/'SOUL.md').write_text('Synthetic next-session identity')
(home/'memories/USER.md').write_text('Synthetic next-session preference')
assert store.format_for_system_prompt('user')==first
assert 'Synthetic next-session' not in frozen
fresh=MemoryStore();fresh.load_from_disk()
assert 'Synthetic next-session preference' in fresh.format_for_system_prompt('user')
assert 'Desired USER.md' not in fresh.format_for_system_prompt('user')
assert 'Synthetic next-session identity' in prompt_builder.load_soul_md(home_override=home)
print(json.dumps({'real_hermes_readers':True,'new_prompt_reads_delivered_profile':True,
 'old_user_snapshot_frozen':True,'fresh_snapshot_reads_changes':True,
 'production_session_checked':False,'model_called':False}))
'''
        params={'source':os.environ['SERAPH_HERMES_SOURCE'],'home':str(fixture.home)}
        run=subprocess.run([os.environ.get('SERAPH_HERMES_PYTHON',sys.executable),'-I','-B','-c',code],input=json.dumps(params),text=True,capture_output=True,timeout=30)
        # No profile text or upstream diagnostics in test failures.
        self.assertEqual(run.returncode,0,'Real Hermes prompt-reader acceptance failed; inspect the selected host version without exposing profile contents.')
        result=json.loads(run.stdout.strip().splitlines()[-1])
        self.assertTrue(result['new_prompt_reads_delivered_profile'])
        self.assertTrue(result['old_user_snapshot_frozen'])
        self.assertTrue(result['fresh_snapshot_reads_changes'])
        self.assertFalse(result['production_session_checked'])
        self.assertFalse(result['model_called'])
