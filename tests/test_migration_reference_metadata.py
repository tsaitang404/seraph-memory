"""Metadata inspection must never emit configuration or shell argument values."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('migration_reference_inspector',ROOT/'scripts/inspect_migration_references.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class MetadataTests(unittest.TestCase):
    def test_assignment_secrets_and_shell_bodies_do_not_escape(self):
        secret='synthetic-private-value-123456789'
        value=module.summarize_unit_text('[Service]\nEnvironment="SERAPH_API_TOKEN='+secret+'" "SERAPH_API_PORT=8787"\n'
            'ExecStart=/usr/bin/python /private/app.py --token='+secret+' --port 8787\n'
            'ExecStartPre=/usr/bin/bash -c "echo '+secret+'; exit 78"\n')
        encoded=json.dumps(value)
        for forbidden in (secret,'/private/app.py','echo','8787'):
            self.assertNotIn(forbidden,encoded)
        self.assertEqual(value['environment_key_names'],['SERAPH_API_PORT','SERAPH_API_TOKEN'])
        self.assertEqual(value['flag_names'],['--port','--token'])
        self.assertTrue(value['opaque_execution']);self.assertTrue(value['explicit_exit_78_marker'])

    def test_malformed_values_and_nonstandard_executable_are_not_exported(self):
        secret='synthetic-secret-not-a-system-executable'
        value=module.summarize_unit_text('Environment="unfinished\nExecStart=/private/'+secret+'\n# token=value\n')
        self.assertNotIn(secret,json.dumps(value))
        self.assertEqual(value['system_executables'],[])
        self.assertEqual(value['environment_key_names'],[])
        self.assertTrue(value['opaque_execution'])

    def test_python_exit_guard_marker_and_environment_reference(self):
        value=module.summarize_unit_text('EnvironmentFile=/home/example/.hermes/.env\n'
            'ExecStartPre=/usr/bin/python -c "raise SystemExit(78)"\n')
        self.assertTrue(value['explicit_exit_78_marker'])
        self.assertTrue(value['references_default_hermes_env'])
        self.assertNotIn('/home/example',json.dumps(value))
        compile(module.REMOTE,'remote-reference-inspection','exec')

    def test_timeout_does_not_relay_partial_config_or_create_report(self):
        import tempfile,subprocess
        from unittest.mock import patch
        (ROOT/'artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            output=Path(directory)/'metadata.json'
            timeout=subprocess.TimeoutExpired('ssh',120,output=b'synthetic-secret-output',stderr=b'synthetic-secret-error')
            with patch('sys.argv',['inspector','--host','soul','--output',str(output)]), \
                 patch.object(module.subprocess,'run',side_effect=timeout):
                with self.assertRaises(SystemExit) as error:module.main()
            self.assertNotIn('synthetic-secret',str(error.exception))
            self.assertFalse(output.exists())
