"""Opt-in Core integration against the pacman-owned pinned local Trilium build."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid
from seraph_platform.trilium_html import compose,decode

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get('SERAPH_TRILIUM_RUNTIME') == '1','Explicit installed Trilium runtime required')
class InstalledTriliumTests(unittest.TestCase):
    def test_native_sqlite_becca_conditional_write_rollback_and_attachments(self):
        scratch = ROOT/'artifacts/trilium-runtime'
        scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            state = Path(folder).resolve()
            entity = str(uuid.uuid4())
            old = {'schema':'seraph.trilium/1','entity_id':entity,
                   'entity':{'name':'Synthetic host','description':'原始说明','type_key':'host'},'assertions':{}}
            desired = copy.deepcopy(old)
            desired['entity']['description'] = '人工修订说明'
            manual = '<p><strong>原文保留</strong><a href="api/attachments/ATTACHMENT_ID/download">附件</a></p>'
            fixture = state/'fixture.json'
            fixture.write_text(json.dumps({'original':compose(old,manual_html=manual),
                                          'desired':compose(desired,manual_html=manual)},ensure_ascii=False))
            fixture.chmod(0o600)
            environment = dict(os.environ,ELECTRON_RUN_AS_NODE='1',
                XDG_CONFIG_HOME=str(state/'config'),XDG_CACHE_HOME=str(state/'cache'),
                XDG_DATA_HOME=str(state/'share'),TMPDIR=str(state))
            run = subprocess.run(['electron45',str(ROOT/'integrations/trilium/installed-runtime.cjs'),str(state)],
                cwd=ROOT,env=environment,text=True,capture_output=True,timeout=30)
            self.assertEqual(run.returncode,0,'Pinned installed Trilium Core verification failed: '+run.stdout.strip().splitlines()[-1])
            result = json.loads(run.stdout.strip().splitlines()[-1])
            for key in ('conditional_update','replay_no_new_events','concurrent_edit_preserved',
                        'rollback_database_and_becca','attachment_preserved','root_untouched','default_gate_blocked'):
                self.assertTrue(result[key],key)
            self.assertTrue(result['native_script_api'])
            self.assertTrue(result['native_etapi_auth'])
            self.assertTrue(result['native_etapi_revocation'])
            self.assertTrue(result['local_http_core_verified'])
            self.assertTrue(result['native_script_module_verified'])
            self.assertTrue(result['native_write_scope_verified'])
            self.assertTrue(result['installed_express_parsers_verified'])
            self.assertTrue(result['native_custom_route_verified'])
            self.assertTrue(result['python_connector_verified'])
            self.assertTrue(result['native_platform_queue_verified'])
            self.assertTrue(result['native_platform_pull_verified'])
            self.assertEqual(result['scope'],'installed_core_sqlite_only')
            self.assertFalse(result['http_auth_verified'])
            self.assertFalse(result['editor_verified'])
            self.assertFalse(result['online_accessed'])
            self.assertEqual(result['journal_mode'],'wal')
            final = (state/'final.html').read_text()
            self.assertEqual(hashlib.sha256(final.encode()).hexdigest(),result['final_content_hash'])
            parsed = decode(final)
            self.assertEqual(parsed.document,desired)
            self.assertIn('<strong>原文保留</strong>',parsed.manual_html)
            self.assertIn('Concurrent human paragraph',parsed.manual_html)
            restarted = subprocess.run(['electron45',str(ROOT/'integrations/trilium/installed-runtime.cjs'),str(state),'--reopen'],
                cwd=ROOT,env=environment,text=True,capture_output=True,timeout=30)
            self.assertEqual(restarted.returncode,0,'Read-only Trilium Core restart verification failed')
            report = json.loads(restarted.stdout.strip().splitlines()[-1])
            self.assertTrue(report['restart_data_restored'])
            self.assertTrue(report['attachment_preserved'])
            self.assertFalse(report['online_accessed'])


if __name__ == '__main__':
    unittest.main()
