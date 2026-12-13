#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-only regression for read-only historical asset audit."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("historical", ROOT/"scripts/audit-historical-assets.py")
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class Inventory(unittest.TestCase):
    def test_checked_in_inventory(self):
        releases = a.read_inventory(ROOT/"release-audit/historical-assets.json")
        self.assertEqual(sum(len(r["assets"]) for r in releases), 29)
        self.assertEqual(sum(x["size"] for r in releases for x in r["assets"]), 920305369)
        self.assertEqual(sum(x["name"].endswith(".deb") for r in releases for x in r["assets"]), 21)

    def test_wrong_identity(self):
        for name in ("linux-headers-7.0.0-4344_7.0.0-44.44_amd64.deb",
                     "linux-headers-7.0.0-4344_7.0.0-4344.44_all.deb",
                     "linux-headers-7.0.0-4145_7.0.0-44.44_all.deb"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                a.package_identity(name, "4344")

    def test_invalid_inventory(self):
        original = json.loads((ROOT/"release-audit/historical-assets.json").read_bytes())
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"inventory"
            for name in ("../escape", "foo/bar", "https://invalid.example/a"):
                record = json.loads(json.dumps(original))
                record["releases"][0]["assets"][0]["name"] = name
                path.write_text(json.dumps(record))
                with self.assertRaises(ValueError):
                    a.read_inventory(path)
            path.write_text('{"schema":1,"schema":2}')
            with self.assertRaises(ValueError):
                a.read_inventory(path)

    def test_https_origin(self):
        for url in ("https://github.com/owner/repo/releases/download/v1/asset",
                    "https://release-assets.githubusercontent.com/example"):
            self.assertEqual(a.safe_url(url), url)
        for url in ("http://github.com/a", "https://github.com.invalid/a",
                    "https://github.com:123/a", "https://user@github.com/a",
                    "file:///tmp/a"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                a.safe_url(url)


class Archive(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root/"linux-headers-7.0.0-4344_7.0.0-44.44_all.deb"
        self.tree = self.root/"fixture"
        (self.tree/"DEBIAN").mkdir(parents=True)
        (self.tree/"DEBIAN/control").write_text(
            "Package: linux-headers-7.0.0-4344\nVersion: 7.0.0-44.44\n"
            "Architecture: all\nMaintainer: Fixture <test@example.invalid>\nDescription: fixture\n")
        # Deliberately fail if executed; inspection must never execute it.
        script = self.tree/"DEBIAN/postinst"
        script.write_text("#!/bin/sh\nexit 97\n")
        script.chmod(0o755)
        doc = self.tree/"usr/share/doc/linux-headers-7.0.0-4344"
        doc.mkdir(parents=True)
        (doc/"copyright").write_text("synthetic notice\n")
        (doc/"COPYING").symlink_to("copyright")
        config = self.tree/"usr/src/linux-headers-7.0.0-4344/.config"
        config.parent.mkdir(parents=True)
        config.write_text("CONFIG_FIXTURE=y\n")
        subprocess.run(["dpkg-deb","--build",str(self.tree),str(self.path)],
                       check=True, stdout=subprocess.DEVNULL)
        raw = self.path.read_bytes()
        self.asset = dict(name=self.path.name, size=len(raw),
                          github_reported_sha256=hashlib.sha256(raw).hexdigest())

    def test_actual_archive_audit_no_install(self):
        a.verify_bytes(self.path, self.asset)
        report = a.inspect_package(self.path, "4344")
        self.assertEqual(report["payload"]["regular_notice_files"], 1)
        self.assertEqual(report["payload"]["linked_notice_files"], 1)
        self.assertEqual(report["payload"]["config_files"], 1)
        self.assertEqual(report["control"]["maintainer_scripts"], 1)
        self.assertEqual(report["license_compliance"], "UNVERIFIED")

    def test_wrong_control_version(self):
        path = self.tree/"DEBIAN/control"
        path.write_text(path.read_text().replace("7.0.0-44.44", "7.0.0-45.45"))
        subprocess.run(["dpkg-deb","--build",str(self.tree),str(self.path)],
                       check=True, stdout=subprocess.DEVNULL)
        with self.assertRaises(ValueError):
            a.inspect_package(self.path, "4344")

    def test_corruption_and_symlink_refused(self):
        with self.assertRaises(ValueError):
            a.verify_bytes(self.path, dict(self.asset, github_reported_sha256="a"*64))
        saved = self.root/"saved"
        self.path.rename(saved)
        self.path.symlink_to(saved)
        with self.assertRaises(ValueError):
            a.verify_bytes(self.path, self.asset)

    def test_checksum_manifest_coverage(self):
        manifest = self.root/"SHA256SUMS"
        line = self.asset["github_reported_sha256"]+"  ./"+self.path.name+"\n"
        manifest.write_text(line)
        self.assertEqual(a.check_manifest(manifest, [self.asset])["status"], "MATCH")
        manifest.write_text("a"*64+"  "+self.path.name+"\n")
        discrepancy=a.check_manifest(manifest, [self.asset])
        self.assertEqual(discrepancy["mismatch_details"], [{
            "name": self.path.name,
            "published_sha256": "a"*64,
            "verified_sha256": self.asset["github_reported_sha256"],
        }])
        for raw in ("", line+line, line+"bad\n", "a"*64+"  "+self.path.name+"\n",
                    line+"a"*64+"  unknown.deb\n"):
            manifest.write_text(raw)
            self.assertEqual(a.check_manifest(manifest, [self.asset])["status"], "REVIEW_REQUIRED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
