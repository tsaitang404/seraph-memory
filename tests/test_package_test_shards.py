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

    def test_changed_discovery_is_rejected_before_running(self):
        with tempfile.TemporaryDirectory() as directory:
            status, count, output = runner.run_shard(0, [], directory, '0' * 64)
        self.assertNotEqual(status, 0)
        self.assertIsNone(count)
        self.assertIn('shard discovery digest differs from parent', output)

    def test_selection_keeps_duplicate_case_ids_and_rejects_missing_cases(self):
        case = unittest.FunctionTestCase(lambda: None)
        case.id = lambda: 'test_example.Case.test_one'
        another = unittest.FunctionTestCase(lambda: None)
        another.id = lambda: 'test_other.Case.test_two'
        original = [case, another, case]
        selected = runner.selected_cases(original, ['test_example'])
        self.assertEqual(len(selected), 2)
        self.assertNotEqual(runner.digest(selected), runner.digest([case]))


if __name__ == '__main__':
    unittest.main()
