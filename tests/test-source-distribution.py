#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic source-distribution gate; never a real release approval."""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import build_inputs as inputs
import build_provenance as provenance
import package_integrity as packages


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate=load("source_gate",ROOT/"scripts/verify-source-distribution.py")
fixtures=load("deb_fixture",ROOT/"tests/test-package-integrity.py")


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.Integrity.setUpClass()
        cls.addClassCleanup(fixtures.Integrity.tearDownClass)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.repo=self.root/"repo"
        self.repo.mkdir()
        self.source=self.root/"source"
        self.source.mkdir()
        self.out=self.root/"binary"
        shutil.copytree(fixtures.Integrity.good,self.out)
        self.base=self.source/"base"
        self.base.mkdir()
        self.tree=self.root/"prepared"
        self.tree.mkdir()
        (self.tree/"COPYING").write_text("fixture license")
        (self.tree/"Makefile").write_text("fixture make")
        (self.tree/"LICENSES").mkdir()
        (self.tree/"LICENSES/example").write_text("fixture notice")
        (self.tree/"license-link").symlink_to("LICENSES/example")
        with tarfile.open(self.source/"prepared-source.tar.gz","w:gz") as archive:
            archive.add(self.tree,arcname=".")
        for path in ("LICENSE","scripts/build-kernel.sh","scripts/install-debs.sh"):
            dest=self.repo/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_text("fixture project\n")
        locks=self.repo/"build-locks"
        locks.mkdir()
        source_files={}
        for name in ("linux_7.0.0-44.44.dsc","linux_7.0.0.orig.tar.gz","linux_7.0.0-44.44.diff.gz"):
            path=self.base/name
            path.write_text("synthetic "+name)
            source_files[name]=dict(size=path.stat().st_size,sha256=inputs.digest(path))
        lock=dict(schema=1,source="linux",version="7.0.0-44.44",snapshot="20261125T000000Z",
                  directory="pool/main/l/linux",files=source_files)
        provenance.write_new(locks/"linux-7.0.0-44.44.json",lock)
        for name in ("resolute-amd64-dependencies.json","resolute-amd64-archives.json"):
            shutil.copyfile(ROOT/"build-locks"/name,locks/name)
        def git(*args):
            return subprocess.check_output(["git","-C",str(self.repo),*args],stderr=subprocess.DEVNULL)
        git("init")
        git("add",".")
        git("-c","user.name=Fixture","-c","user.email=test@example.invalid","commit","-m","synthetic")
        self.commit=git("rev-parse","HEAD").decode().strip()
        (self.source/"project-source.tar").write_bytes(git("archive","--format=tar",self.commit))
        (self.source/"kernel.config").write_text(fixtures.CONFIG)
        for origin,dest in (("linux-7.0.0-44.44.json","SOURCE-LOCK.json"),
                            ("resolute-amd64-dependencies.json","DEPENDENCY-LOCK.json"),
                            ("resolute-amd64-archives.json","DEPENDENCY-ARCHIVES.json")):
            shutil.copyfile(locks/origin,self.out/dest)
        inventory=provenance.inventory(self.tree)
        for name,value in (("SOURCE-TREE-PRISTINE.json",inventory),
                           ("SOURCE-TREE-PREPARED.json",inventory),
                           ("SOURCE-DELTA.json",{}),("TOOLCHAIN.json",{"fixture":True})):
            provenance.write_new(self.out/name,value)
        d=lambda n:inputs.digest(self.out/n)
        provenance.seal(self.out,d("SOURCE-LOCK.json"),d("DEPENDENCY-LOCK.json"),
                        d("SOURCE-TREE-PREPARED.json"),d("SOURCE-DELTA.json"),d("TOOLCHAIN.json"),
                        self.commit,1793928211,4,fixtures.ABI)
        self.build_sha=d("BUILD-PROVENANCE.json")
        self.review=dict(schema=1,repo_commit=self.commit,binary_provenance_sha256=self.build_sha,
                         source_files={},reviewer="Synthetic fixture, not approval",
                         review_notes="Synthetic test only.")
        for field in ("source_correspondence","generated_source_and_scripts","third_party_notices","source_delivery"):
            self.review[field]="APPROVED_BY_REVIEWER"
        self.reseal_review()

    def reseal_review(self):
        self.review["source_files"]={name:dict(size=(self.source/name).stat().st_size,
                                               sha256=inputs.digest(self.source/name))
                                     for name in gate.REQUIRED}
        path=self.source/"SOURCE-REVIEW.json"
        path.write_bytes(inputs.canonical(self.review))
        self.review_sha=inputs.digest(path)

    def verify(self):
        return gate.verify(self.source,self.out,self.repo,self.build_sha,self.review_sha)

    def test_valid_synthetic_gate(self):
        report=self.verify()
        self.assertEqual(report["result"],"STRUCTURAL_SOURCE_EVIDENCE_VERIFIED")
        self.assertEqual(report["license_compliance"],"NOT_DETERMINED_BY_TOOL")
        self.assertEqual(report["publication"],"NOT_PERFORMED")

    def test_unapproved_or_wrong_review_identity(self):
        path=self.source/"SOURCE-REVIEW.json"
        old=path.read_bytes()
        path.write_bytes(old+b"\n")
        with self.assertRaises(ValueError): self.verify()
        self.review["source_delivery"]="PENDING"
        self.reseal_review()
        with self.assertRaises(ValueError): self.verify()

    def test_exact_config_checked_even_if_review_resealed(self):
        (self.source/"kernel.config").write_text("CONFIG_FIXTURE=y\n")
        self.reseal_review()
        with self.assertRaisesRegex(ValueError,"config bytes differ"):
            self.verify()

    def test_modified_prepared_tree_rejected_with_resealed_review(self):
        (self.tree/"COPYING").write_text("changed")
        with tarfile.open(self.source/"prepared-source.tar.gz","w:gz") as archive:
            archive.add(self.tree,arcname=".")
        self.reseal_review()
        with self.assertRaisesRegex(ValueError,"prepared source archive differs"):
            self.verify()

    def test_missing_project_source_rejected(self):
        subprocess.run(["git","-C",str(self.repo),"archive","--format=tar",
                        "-o",str(self.source/"project-source.tar"),self.commit,"LICENSE"],check=True)
        self.reseal_review()
        with self.assertRaisesRegex(ValueError,"project archive differs"):
            self.verify()

    def test_rejects_escape_link_and_duplicate_members(self):
        path=self.root/"unsafe.tar"
        for members in (("escape",),("duplicate","duplicate")):
            with tarfile.open(path,"w") as archive:
                for name in members:
                    entry=tarfile.TarInfo(name)
                    if name=="escape":
                        entry.type=tarfile.SYMTYPE
                        entry.linkname="../outside"
                        archive.addfile(entry)
                    else:
                        entry.size=1
                        archive.addfile(entry,io.BytesIO(b"x"))
            with self.assertRaises(ValueError):
                gate.tar_inventory(path)

    def test_extra_source_and_tampered_base_refused(self):
        extra=self.source/"extra"
        extra.write_text("unknown")
        with self.assertRaises(ValueError): self.verify()
        extra.unlink()
        next(self.base.iterdir()).write_text("wrong")
        with self.assertRaises(ValueError): self.verify()


if __name__=="__main__":
    unittest.main(verbosity=2)
