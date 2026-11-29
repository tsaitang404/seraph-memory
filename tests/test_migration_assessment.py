"""Synthetic-only migration rehearsal checks; no remote source is contacted."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('migration_assessment', ROOT/'scripts/assess_platform_migration.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class MigrationAssessmentTests(unittest.TestCase):
    def test_rehearsal_keeps_candidates_unaccepted_and_classifies_incompatible_data(self):
        report=module.assess({'entities':[{'id':'a','name':'Host','type':'host'}], 'memories':[
            {'id':'one','text':'An observation'},
            {'id':'two','text':'An observation'},
            {'id':'masked','text':'[涉及凭据的内容未导入；保留来源标识]'},
            {'id':'long','text':'x'*20001},
            {'id':'orphan','text':'Missing target','subject':'a','target':'missing','predicate':'uses'},
        ]})
        self.assertEqual(report['loadedMemoryRecords'],2)
        self.assertEqual(report['uniqueAssertions'],1)
        self.assertEqual(report['acceptedL3Records'],0)
        self.assertEqual(report['sourceJobsDispatched'],2)
        self.assertEqual(report['failures'],{'memory:INPUT_INVALID':1})
        self.assertEqual(report['foreignKeyViolations'],0)
        self.assertEqual(report['integrity'],'ok')
        self.assertTrue(report['targetTemporary'])
        self.assertEqual(list((ROOT/'artifacts/migration-assessment').iterdir()),[])


if __name__=='__main__':unittest.main()
