"""The Arch check must retain every discovered unittest and fail closed."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'run_package_tests.py'
spec = importlib.util.spec_from_file_location('run_package_tests', SCRIPT)
assert spec is not None and spec.loader is not None
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class PackageShardTests(unittest.TestCase):
    def test_plan_rejects_missing_discovered_cases(self):
        with mock.patch.object(unittest.TestLoader, 'loadTestsFromNames', return_value=unittest.TestSuite()):
            with self.assertRaisesRegex(RuntimeError, 'shards differ from discovery'):
                runner.plan(3)

    def test_failed_shard_is_observable(self):
        with tempfile.TemporaryDirectory() as directory:
            status, count, output = runner.run_shard(0, ['test_no_such_package_module'], directory)
        self.assertNotEqual(status, 0)
        self.assertEqual(count, 1)
        self.assertIn('FAILED', output)


if __name__ == '__main__':
    unittest.main()
