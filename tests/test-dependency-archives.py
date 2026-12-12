#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-only tests for dependency archive metadata and byte verification."""
import copy
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import build_inputs as b
import dependency_archives as a

PRIMARY,BASE=a.SNAPSHOTS
SHA="a"*64
DEP_SHA="b"*64
PKGS={"foo:amd64":"1:2.3-4","bar":"1.0"}


def record(name="foo",version="1:2.3-4",arch="amd64",sha=SHA,filename=None,size=123):
    filename=filename or f"pool/main/{name[0]}/{name}/{name}_{version.split(':')[-1]}_{arch}.deb"
    return f"Package: {name}\nVersion: {version}\nArchitecture: {arch}\nFilename: {filename}\nSize: {size}\nSHA256: {sha}\nDescription: fixture\n continuation\n\n"


def good_records():
    return record()+record("bar","1.0","all")


def resolve(text,pkgs=PKGS):
    return a.resolve(pkgs,[(PRIMARY,io.StringIO(text))])


class Metadata(unittest.TestCase):
    def test_checked_in_complete_archive_lock_and_bootstrap_manifest(self):
        dep=ROOT/"build-locks/resolute-amd64-dependencies.json"
        archive=ROOT/"build-locks/resolute-amd64-archives.json"
        dep_sha="a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576"
        archive_sha="748b5be15692b131566cf639ce05a5b2c64f6715baf21976dae8acf7c50e669b"
        entries=a.validate(b.read_lock(archive,archive_sha),a.dependencies(dep,dep_sha),dep_sha)
        self.assertEqual(len(entries),412)
        self.assertEqual(sum(x["size"] for x in entries.values()),600766878)
        self.assertEqual({x["snapshot"] for x in entries.values()},{PRIMARY})
        checksums=sorted((Path(e["filename"]).name,e["sha256"]) for e in entries.values())
        expected="".join(f"{sha}  {name}\n" for name,sha in checksums)
        self.assertEqual((ROOT/"build-locks/resolute-amd64-archives.SHA256SUMS").read_text(),expected)

    def test_exact_version_arch_and_base_snapshot(self):
        found=a.resolve(PKGS,[(PRIMARY,io.StringIO(record()+record(version="1:9.0"))),
                             (BASE,io.StringIO(record("bar","1.0","all")))])
        self.assertEqual(set(found),set(PKGS))
        self.assertEqual(found["foo:amd64"]["snapshot"],PRIMARY)
        self.assertEqual(found["bar"]["snapshot"],BASE)
        self.assertEqual(found["bar"]["architecture"],"all")

    def test_missing_or_status_only_records(self):
        for raw in (record(),record()+ "Package: bar\nVersion: 1.0\nArchitecture: all\nStatus: install ok installed\n\n",
                    record()+record("bar","1.1","all")):
            with self.assertRaisesRegex(ValueError,"missing exact"):
                resolve(raw)

    def test_duplicate_same_archive_accepted_conflict_rejected(self):
        self.assertEqual(resolve(good_records()+good_records()),resolve(good_records()))
        with self.assertRaisesRegex(ValueError,"conflicting"):
            resolve(good_records()+record(sha="f"*64))
        with self.assertRaisesRegex(ValueError,"conflicting"):
            a.resolve(PKGS,[(PRIMARY,io.StringIO(good_records())),
                            (BASE,io.StringIO(record(sha="f"*64)))])

    def test_bad_metadata(self):
        for raw in (record(filename="pool/main/f/foo/../foo_2.3-4_amd64.deb"),
                    record(filename="https://example.invalid/foo_2.3-4_amd64.deb"),
                    record(filename="pool/main/f/foo/notfoo_2.3-4_amd64.deb"),
                    record(sha="BAD"),record(size=0),record(arch="arm64")):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                resolve(raw+record("bar","1.0","all"))

    def test_duplicate_control_field_rejected(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):
            resolve(good_records().replace("Size: 123","Size: 123\nSize: 124",1))

    def test_lock_exact_inventory_binding(self):
        entries=resolve(good_records())
        lock=dict(schema=1,dependency_lock_sha256=DEP_SHA,archives=entries)
        self.assertEqual(a.validate(lock,PKGS,DEP_SHA),entries)
        for bad in (dict(lock,schema=True),dict(lock,dependency_lock_sha256=SHA),
                    dict(lock,archives={"foo:amd64":entries["foo:amd64"]})):
            with self.assertRaises(ValueError):
                a.validate(bad,PKGS,DEP_SHA)


class Archives(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.bundle=self.root/"archives"
        self.bundle.mkdir()
        self.path=self.bundle/"foo_2.3-4_amd64.deb"
        tree=self.root/"deb"
        (tree/"DEBIAN").mkdir(parents=True)
        (tree/"DEBIAN/control").write_text(
            "Package: foo\nVersion: 1:2.3-4\nArchitecture: amd64\nMaintainer: Fixture <test@example.invalid>\nDescription: fixture\n")
        subprocess.run(["dpkg-deb","--build",str(tree),str(self.path)],check=True,stdout=subprocess.DEVNULL)
        self.entry=resolve(record(size=self.path.stat().st_size,sha=b.digest(self.path)),{"foo:amd64":"1:2.3-4"})["foo:amd64"]

    def test_actual_deb_bytes_and_control(self):
        a.verify_one(self.path,self.entry)
        a.verify_directory({"foo:amd64":self.entry},self.bundle)
        with self.assertRaisesRegex(ValueError,"control mismatch"):
            a.verify_one(self.path,dict(self.entry,version="9.0"))
        with self.assertRaisesRegex(ValueError,"byte mismatch"):
            a.verify_one(self.path,dict(self.entry,sha256=SHA))

    def test_extra_missing_and_symlink(self):
        extra=self.bundle/"extra"
        extra.touch()
        with self.assertRaises(ValueError):
            a.verify_directory({"foo:amd64":self.entry},self.bundle)
        extra.unlink()
        saved=self.root/"saved"
        self.path.rename(saved)
        with self.assertRaises(ValueError):
            a.verify_directory({"foo:amd64":self.entry},self.bundle)
        self.path.symlink_to(saved)
        with self.assertRaises(ValueError):
            a.verify_one(self.path,self.entry)

    def test_download_checks_digest_and_identity(self):
        raw=self.path.read_bytes()
        dest=self.root/"download"
        dest.mkdir()
        class Response(io.BytesIO):
            def geturl(self): return "https://snapshot.ubuntu.com/ubuntu/archive"
        with patch.object(a,"urlopen",return_value=Response(raw)):
            self.assertEqual(a.download_one(dest,self.entry),len(raw))
        a.verify_directory({"foo:amd64":self.entry},dest)
        (dest/self.path.name).unlink()
        with patch.object(a,"urlopen",return_value=Response(raw+b"x")):
            with self.assertRaisesRegex(ValueError,"oversized"):
                a.download_one(dest,self.entry)


if __name__=="__main__":
    unittest.main(verbosity=2)
