"""Explicit installed CKEditor renderer roundtrip, no existing Trilium data."""
import json
import copy
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

from seraph_platform.trilium_html import compose, decode, rewrite
from seraph_platform.client import ClientError

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get('SERAPH_TRILIUM_EDITOR') == '1', 'Explicit renderer test required')
class InstalledEditorTests(unittest.TestCase):
    def _roundtrip(self, trailing_newline=False, append_assertion=False):
        entity, target, assertion = (str(uuid.uuid4()) for _ in range(3))
        document = {'schema': 'seraph.trilium/1', 'entity_id': entity,
            'entity': {'name': ' Synthetic  & <host> ', 'type_key': 'host', 'description': '中文\n第二行'+ ('\n\t \xa0  \n' if trailing_newline else '')},
            'assertions': {assertion: {'status': 'accepted', 'body': {
                'kind': 'fact', 'text': '关系说明\n带证据', 'subject_id': entity,
                'predicate': 'uses', 'object_entity_id': target, 'polarity': 'positive',
                'qualifiers': {'region': '中文  \n\t\xa0', 'enabled': True}, 'episode_id': None,
                'valid_from': None, 'valid_until': None}}}}
        manual = '<h2>人工内容</h2><p><strong>保留</strong> <a href="api/attachments/fixture/download">附件</a></p>'
        scratch = ROOT/'artifacts/editor-runtime'
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            state = Path(folder).resolve()
            source = state/'input.html'
            raw=compose(document, manual_html=manual)
            if append_assertion:
                baseline=copy.deepcopy(document);baseline['assertions']={}
                raw=rewrite(compose(baseline,manual_html=manual),document)
            source.write_text(raw)
            source.chmod(0o600)
            environment = dict(os.environ, XDG_CONFIG_HOME=str(state/'config'),
                XDG_CACHE_HOME=str(state/'cache'), XDG_DATA_HOME=str(state/'share'), TMPDIR=str(state))
            environment.pop('ELECTRON_RUN_AS_NODE', None)
            run = subprocess.run(['electron45', '--ozone-platform=headless',
                str(ROOT/'integrations/trilium/editor-runtime.cjs'), str(state)],
                cwd=ROOT, env=environment, text=True, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, 'Installed editor fixture failed: '+run.stdout[-500:])
            report = json.loads(run.stdout.strip().splitlines()[-1])
            self.assertEqual(report['scope'], 'installed_editor_minimal_config')
            self.assertFalse(report['online_accessed'])
            output = (state/'output.html').read_text()
            parsed = decode(output)
            self.assertEqual(parsed.document, document)
            self.assertIn('<strong>保留</strong>', parsed.manual_html)
            self.assertIn('api/attachments/fixture/download', parsed.manual_html)

    def test_installed_editor_preserves_structured_document_and_manual_links(self):
        self._roundtrip()

    def test_trailing_newline_is_preserved_without_unmarked_filler(self):
        self._roundtrip(trailing_newline=True)

    def test_appended_bare_managed_table_survives_real_editor_serialization(self):
        self._roundtrip(append_assertion=True)


if __name__ == '__main__':
    unittest.main()
