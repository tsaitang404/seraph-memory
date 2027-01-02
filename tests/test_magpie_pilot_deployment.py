import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import render_magpie_pilot as pilot


class MagpiePilotDeploymentTest(unittest.TestCase):
    def setUp(self):
        self.sample = pilot.TEMPLATES / 'pilot.example.json'
        self.rows = pilot.load_plan(self.sample)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def write_plan(self, rows):
        path = self.directory / 'pilot.json'
        path.write_text(json.dumps({'instances': rows}), encoding='utf-8')
        return path

    def test_rendered_units_and_sites_use_separate_resources(self):
        rendered = pilot.render_plan(self.rows)
        for row in self.rows:
            slug = row['slug']
            stem = f'seraph-pilot-{slug}'
            paths = {role: Path(f'etc/systemd/system/{stem}-{role}.service') for role in pilot.ROLES}
            upstream, magpie, ingress, edge = (rendered[paths[role]] for role in pilot.ROLES)
            self.assertIn('PrivateNetwork=yes', upstream)
            for joined in (magpie, ingress):
                self.assertIn(f'JoinsNamespaceOf={stem}-upstream.service', joined)
                self.assertIn('PrivateNetwork=yes', joined)
                self.assertIn('CapabilityBoundingSet=\n', joined)
            self.assertIn(f'--instance-id {row["instance_id"]}', upstream)
            self.assertIn(f'Group={slug}-sp-sock', ingress)
            self.assertIn('RuntimeDirectoryMode=0750', ingress)
            self.assertIn(f'SupplementaryGroups={slug}-sp-sock', edge)
            self.assertNotIn('JoinsNamespaceOf=', edge)
            self.assertNotIn('upstream-token', edge)
            site = rendered[pilot.CONFIG / slug / 'Caddyfile']
            self.assertIn(f'import seraph_pilot_route {slug} {{$SERAPH_PILOT_EDGE_TOKEN}} /run/{stem}-ingress/mcp.sock', site)
            self.assertIn(f'@outside not remote_ip {row["client_cidr"]}', site)
            self.assertIn('admin off', site)
        self.assertNotIn('[Install]', '\n'.join(rendered.values()))

    def test_invalid_input(self):
        for field, value in (
            ('slug', '../lab'), ('scope_id', 'abc'), ('bind_ipv4', '0.0.0.0'),
            ('bind_ipv4', '1.1.1.1'), ('bind_ipv4', '::1'), ('bind_ipv4', 167772161),
            ('client_cidr', '0.0.0.0/0'), ('client_cidr', '10.72.5.21/24'),
            ('tls_name', '*.pilot.invalid'), ('tls_name', 'a.x\nimport'),
            ('tls_port', 443), ('gateway_port', True), ('upstream_port', 65536),
            ('upstream_port', self.rows[0]['gateway_port']), ('dsh_profile', 'web/../../shared'),
            ('edge_token', 'value'),
        ):
            with self.subTest(field=field, value=value):
                rows = copy.deepcopy(self.rows)
                rows[0][field] = value
                with self.assertRaises(ValueError):
                    pilot.load_plan(self.write_plan(rows))

    def test_conflicting_instances(self):
        for fields in (('slug',), ('scope_id',), ('instance_id',), ('principal_id',), ('credential_id',), ('tls_name',),
                       ('bind_ipv4', 'tls_port'), ('dsh_host', 'dsh_profile')):
            with self.subTest(fields=fields):
                rows = copy.deepcopy(self.rows)
                for field in fields:
                    rows[1][field] = rows[0][field]
                with self.assertRaisesRegex(ValueError, 'Duplicate binding'):
                    pilot.load_plan(self.write_plan(rows))

    def test_dry_run_and_stage_are_distinct(self):
        stage = self.directory / 'rendered'
        flags = [sys.executable, 'scripts/render_magpie_pilot.py', str(self.sample)]
        dry = subprocess.run(flags + ['--dry-run'], capture_output=True, text=True, check=True)
        self.assertIn('2 instance(s), 14 files', dry.stdout)
        self.assertEqual(list(self.directory.iterdir()), [])
        subprocess.run(flags + ['--stage', str(stage)], capture_output=True, check=True)
        self.assertEqual(len([path for path in stage.rglob('*') if path.is_file()]), 14)
        self.assertEqual(stage.stat().st_mode & 0o777, 0o700)
        before = {path: path.read_bytes() for path in stage.rglob('*') if path.is_file()}
        repeated = subprocess.run(flags + ['--stage', str(stage)], capture_output=True)
        self.assertNotEqual(repeated.returncode, 0)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_duplicate_json_fields_and_parse_error_do_not_echo_values(self):
        path = self.directory / 'bad.json'
        raw = '{"instances": [], "instances": "synthetic-do-not-echo"}'
        path.write_text(raw, encoding='utf-8')
        for payload in (raw, raw[:-1]):
            path.write_text(payload, encoding='utf-8')
            err = io.StringIO()
            with patch('sys.argv', ['render_magpie_pilot.py', str(path)]), patch('sys.stderr', err):
                with self.assertRaises(SystemExit) as raised:
                    pilot.main()
            self.assertEqual(raised.exception.code, 1)
            self.assertNotIn('synthetic-do-not-echo', err.getvalue())


if __name__ == '__main__':
    unittest.main()
