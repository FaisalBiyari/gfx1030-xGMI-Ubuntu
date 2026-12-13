#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
spec=importlib.util.spec_from_file_location("correlate",ROOT/"scripts/correlate-historical-source.py")
c=importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class Correlation(unittest.TestCase):
    def test_actual_debian_payload_overlap_and_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            tree=root/"deb"
            (tree/"DEBIAN").mkdir(parents=True)
            pkg="linux-headers-7.0.0-4344"
            (tree/"DEBIAN/control").write_text(
                f"Package: {pkg}\nVersion: 7.0.0-44.44\nArchitecture: all\n"
                "Maintainer: Fixture <test@example.invalid>\nDescription: fixture\n")
            src=tree/"usr/src"/pkg
            src.mkdir(parents=True)
            for name,data in (("same.h",b"same"),("changed.h",b"after"),
                              ("generated.h",b"generated"),("COPYING",b"notice")):
                (src/name).write_bytes(data)
            def entry(data,changed=False):
                return dict(type="file",size=len(data),sha256=hashlib.sha256(data).hexdigest(),changed=changed)
            candidate={"same.h":entry(b"same",True),"changed.h":entry(b"before",True)}
            out=root/(pkg+"_7.0.0-44.44_all.deb")
            subprocess.run(["dpkg-deb","--build",str(tree),str(out)],check=True,stdout=subprocess.DEVNULL)
            report=c.compare_archive(out,candidate,"4344")
            self.assertEqual(report["matched_source_files"],1)
            self.assertEqual(report["different_source_files"],1)
            self.assertEqual(report["unmatched_header_files"],2)
            self.assertEqual(report["changed_source_matches"],["same.h"])
            self.assertEqual(report["changed_source_differences"],["changed.h"])
            self.assertEqual(report["notices"],[dict(kind="copying",size=6,sha256=hashlib.sha256(b"notice").hexdigest())])

    def test_exact_config_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            tree=root/"deb"
            (tree/"DEBIAN").mkdir(parents=True)
            pkg="linux-modules-7.0.0-4344-generic"
            (tree/"DEBIAN/control").write_text(
                f"Package: {pkg}\nVersion: 7.0.0-44.44\nArchitecture: amd64\n"
                "Maintainer: Fixture <test@example.invalid>\nDescription: fixture\n")
            (tree/"boot").mkdir()
            raw=b"CONFIG_FIXTURE=y\n"
            (tree/"boot/config-7.0.0-4344-generic").write_bytes(raw)
            out=root/(pkg+"_7.0.0-44.44_amd64.deb")
            subprocess.run(["dpkg-deb","--build",str(tree),str(out)],check=True,stdout=subprocess.DEVNULL)
            report=c.compare_archive(out,{},"4344")
            self.assertEqual(report["configs"],{"boot":dict(size=len(raw),sha256=hashlib.sha256(raw).hexdigest())})


if __name__=="__main__":
    unittest.main(verbosity=2)
