"""Run with python -m unittest discover -s packaging/arch -p 'test_repro.py'."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import repro


class ReproTests(unittest.TestCase):
    def setUp(self):
        self.name = "tiny-1-1-any.pkg.tar.zst"
        self.pkg = {"sha256": "1"*64, "buildinfo": "2"*64, "env": "3"*64}
        self.a = {"format": 1, "revision": "a"*40, "epoch": 123,
                  "sources": {"src": "4"*64}, "config": {"makepkg.conf": "5"*64},
                  "recipe": "6"*64, "packages": {self.name: self.pkg}}
        self.b = copy.deepcopy(self.a)

    def result(self):
        return repro.compare(self.a, self.b)["status"]

    def test_complete(self):
        self.assertEqual(self.result(), "MATCH")

    def test_bytes(self):
        self.pkg["sha256"] = "f"*64
        self.assertEqual(self.result(), "DIFFERENT")

    def test_split(self):
        name = "tiny-doc-1-1-any.pkg.tar.zst"
        self.a["packages"][name] = self.pkg
        self.assertEqual(self.result(), "DIFFERENT")
        self.assertEqual(repro.compare(self.a, self.b)["missing"], [name])
        self.assertEqual(repro.compare(self.b, self.a)["extra"], [name])

    def test_toolchain_changed(self):
        self.pkg.update(env="a"*64, sha256="b"*64)
        self.assertEqual(self.result(), "INCONCLUSIVE")

    def test_generated_config_drift(self):
        self.a["config"]["build/makepkg.conf"] = "d"*64
        self.b["config"]["build/makepkg.conf"] = "e"*64
        self.assertEqual(self.result(), "INCONCLUSIVE")

    def test_source(self):
        self.b["sources"]["src"] = "0"*64
        self.assertEqual(self.result(), "SOURCE_DIFFERENT")

    def test_revision_and_epoch(self):
        self.a.update(revision="b"*40, epoch=235)
        self.assertEqual(self.result(), "INCONCLUSIVE")

    def test_bad_hash(self):
        self.pkg["sha256"] = ""
        with self.assertRaises(ValueError):
            self.result()

    def test_missing(self):
        self.b["packages"].clear()
        with self.assertRaises(ValueError):
            self.result()

    def test_regular_packages_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            recipe = root / "PKGBUILD"
            recipe.write_text("pkgname=tiny")
            (root / self.name).write_bytes(b"archive")
            (root / (self.name + ".sig")).write_bytes(b"detached")
            info = {"pkgbuild_sha256sum": ["6"*64], "builddate": ["123"]}
            with patch.object(repro, "sha", return_value="6"*64), patch.object(
                    repro, "read_info", return_value=(info, "2"*64, "3"*64)):
                result = repro.snapshot(root, recipe, [], "a"*40, 123, root / "makepkg.conf")
                self.assertEqual(result["config"]["build/makepkg.conf"], "6"*64)
                self.assertEqual(list(result["packages"]), [self.name])
                with self.assertRaises(ValueError):
                    repro.snapshot(root, recipe, [], "a"*40, 456)


if __name__ == "__main__":
    unittest.main()
