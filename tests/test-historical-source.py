#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Regression tests for source-candidate reconstruction, no legacy code execution."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
spec = importlib.util.spec_from_file_location("reconstruct", ROOT/"scripts/reconstruct-historical-source.py")
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class Reconstruction(unittest.TestCase):
    def test_exact_historical_tag_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            for tag, (_, _, _, level) in r.RELEASES.items():
                dest = Path(temp)/tag
                checksums = r.stage_patches(ROOT, tag, dest)
                self.assertEqual(len(list(dest.rglob("*.patch"))), 11+level)
                self.assertEqual(len(checksums), 11+level+int(level==2))
                self.assertFalse((dest/r.LEGACY).exists())

    def test_alignment_refuses_drift(self):
        self.assertEqual(r.alignment("size += max(r_size, align);\n"),
                         "size += ALIGN(r_size, align);\n")
        for text in ("", "size += ALIGN(r_size, align);",
                     "size += max(r_size, align);\nsize += max(r_size, align);"):
            with self.assertRaises(ValueError):
                r.alignment(text)

    def test_historical_changelog_master_edit(self):
        raw = "linux (7.0.0-44.44) resolute; urgency=medium\n\n  * Example.\n"
        self.assertEqual(r.changelog(raw, "7.0.0-4044.44+local"),
                         raw.replace("7.0.0-44.44", "7.0.0-4044.44+local"))
        with self.assertRaises(ValueError):
            r.changelog(raw.replace("44.44", "45.45"), "7.0.0-4044.44+local")

    def test_identity_reconstruction(self):
        raw = '  KBUILD_BUILD_VERSION="$(uploadnum)" \\\n  OTHER=1\n'
        self.assertEqual(r.identity(raw),
                         '  KBUILD_BUILD_VERSION="$(uploadnum)" \\\n'
                         '  KBUILD_BUILD_USER="builder" \\\n'
                         '  KBUILD_BUILD_HOST="localhost" \\\n  OTHER=1\n')
        with self.assertRaises(ValueError):
            r.identity(raw+raw)

    def test_strict_patch_application_and_already_present(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/"src"
            source.mkdir()
            (source/"example").write_text("before\n")
            patch = root/"change.patch"
            patch.write_text("--- a/example\n+++ b/example\n@@ -1 +1 @@\n-before\n+after\n")
            self.assertEqual(r.apply_patch(source, patch), "APPLIED")
            self.assertEqual((source/"example").read_text(), "after\n")
            self.assertEqual(r.apply_patch(source, patch, allow_present=True), "ALREADY_PRESENT")
            with self.assertRaises(subprocess.CalledProcessError):
                r.apply_patch(source, patch)

    def test_refuses_edit_outside_candidate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/"src"
            source.mkdir()
            external = root/"external"
            external.write_text("before")
            (source/"link").symlink_to(external)
            with self.assertRaises(ValueError):
                r.edit_file(source.resolve(), "link", lambda text: "after")
            self.assertEqual(external.read_text(), "before")


if __name__ == "__main__":
    unittest.main(verbosity=2)
