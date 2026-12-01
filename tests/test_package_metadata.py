"""Reject inconsistent release documentation before a source archive is written."""
import unittest
from scripts.build_arch_package import validate_schema_documentation

class PackageMetadataTests(unittest.TestCase):
    def test_current_documentation(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        validate_schema_documentation((root/'seraph_platform/core.py').read_text(),(root/'packaging/arch/README.package.md').read_text())
    def test_mismatch_and_missing_version_refuse_sealing(self):
        for core,readme in [("SCHEMA_VERSION = '52'",'核心（schema 50）'),("SCHEMA_VERSION = '52'",'missing'),('missing','核心（schema 52）')]:
            with self.assertRaises(SystemExit):validate_schema_documentation(core,readme)
