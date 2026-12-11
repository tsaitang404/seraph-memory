"""Reject inconsistent release documentation before a source archive is written."""
import unittest
from scripts.build_arch_package import validate_schema_documentation,package_architecture

class PackageMetadataTests(unittest.TestCase):
    def test_native_architecture_is_explicit_and_legacy_any_stays_readable(self):
        self.assertEqual(package_architecture("arch=('x86_64')",'x86_64'),'x86_64')
        self.assertEqual(package_architecture("arch=('any')",'aarch64'),'any')
        for recipe,machine in [("arch=('x86_64')",'aarch64'),('missing','x86_64')]:
            with self.assertRaises(SystemExit):package_architecture(recipe,machine)
    def test_current_documentation(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        validate_schema_documentation((root/'seraph_platform/core.py').read_text(),(root/'packaging/arch/README.package.md').read_text())
    def test_mismatch_and_missing_version_refuse_sealing(self):
        for core,readme in [("SCHEMA_VERSION = '52'",'核心（schema 50）'),("SCHEMA_VERSION = '52'",'missing'),('missing','核心（schema 52）')]:
            with self.assertRaises(SystemExit):validate_schema_documentation(core,readme)
