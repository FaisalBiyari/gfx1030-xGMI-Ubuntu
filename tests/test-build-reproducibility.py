#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-only regression for exact build inputs and provenance."""
import copy
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import build_inputs as b
import build_provenance as p
import build_ci_evidence as ci
import build_changelog as changelog
import package_integrity as k

SNAPSHOT="20261125T000000Z"
LOCK=ROOT/"build-locks/linux-7.0.0-44.44.json"
# Reuse the independently exercised synthetic Debian payload fixtures.
spec=importlib.util.spec_from_file_location("package_fixtures",ROOT/"tests/test-package-integrity.py")
fixtures=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
diagnostic_spec=importlib.util.spec_from_file_location("package_diagnostic",ROOT/"scripts/diagnose-package-differences.py")
diagnostic=importlib.util.module_from_spec(diagnostic_spec)
diagnostic_spec.loader.exec_module(diagnostic)


class Inputs(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.bundle=self.root/"source"
        self.bundle.mkdir()
        self.files={}
        for name,data in (("linux_7.0.0-44.44.dsc",b"fixture"),("linux_7.0.0.orig.tar.gz",b"fixture archive")):
            (self.bundle/name).write_bytes(data)
            self.files[name]=dict(sha256=hashlib.sha256(data).hexdigest(),size=len(data))
        self.lock=dict(schema=1,source="linux",version=b.VERSION,snapshot=SNAPSHOT,
                       directory="pool/main/l/linux",files=self.files)

    def record(self):
        return "Package: linux\nVersion: "+b.VERSION+"\nDirectory: pool/main/l/linux\nChecksums-Sha256:\n"+\
            "\n".join(" "+v["sha256"]+" "+str(v["size"])+" "+k for k,v in self.files.items())+"\n"

    def test_checked_in_lock(self):
        raw=LOCK.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),"209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2")
        b.validate_source(json.loads(raw))

    def test_checked_in_dependency_lock(self):
        raw=(ROOT/"build-locks/resolute-amd64-dependencies.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),"a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576")
        lock=json.loads(raw)
        self.assertEqual(len(lock["packages"]),412)
        self.assertEqual(lock["packages"]["rustc-1.93"],"1.93.1+dfsg-0ubuntu6")
        self.assertEqual(lock["packages"]["clang-21"],"1:21.1.8-6ubuntu1")
        with patch.object(b,"installed_packages",return_value=lock["packages"]):
            b.verify_dependencies(lock)

    def test_checked_in_preparation_reference(self):
        reference=(ROOT/"build-locks/prepared-source.SHA256SUMS").read_text()
        expected={
            "SOURCE-TREE-PRISTINE.json":"c4274e95117d8624177568d87a424193008325e603d5563176a150778e43fdb5",
            "SOURCE-TREE-PREPARED.json":"758bf431dab77c83e19fce27aa4354744e24749afa2c186328c05ab3a2e7a4ab",
            "SOURCE-DELTA.json":"43d13125ff2fc2220d227e860d3f2b6c1b4b64fe8f085ac8fe272a803c5f4ada",
            "TOOLCHAIN.json":"dddc6e867282abb17f34108ec7fbcf52a4892e9305dfb23627b35bbb81686813",
        }
        self.assertEqual(len(reference.splitlines()),4)
        self.assertEqual(dict((name,sha) for sha,name in
                              (line.split("  ") for line in reference.splitlines())),expected)

    def test_source_record(self):
        self.assertEqual(b.source_record(self.record(),SNAPSHOT),self.lock)
        self.assertEqual(b.source_record(self.record()+"\n"+self.record(),SNAPSHOT),self.lock)
        for raw in (self.record().replace(b.VERSION,"7.0.0-45.45"),
                    self.record().replace("pool/main/l/linux","pool/untrusted"),
                    self.record()+ "\n"+self.record().replace(next(iter(self.files.values()))["sha256"],"f"*64)):
            with self.assertRaises(ValueError): b.source_record(raw,SNAPSHOT)

    def test_exact_bundle(self):
        b.verify_bundle(self.lock,self.bundle)
        (self.bundle/"unexpected").write_text("extra")
        with self.assertRaises(ValueError): b.verify_bundle(self.lock,self.bundle)
        (self.bundle/"unexpected").unlink()
        pth=self.bundle/"linux_7.0.0-44.44.dsc"
        pth.write_bytes(b"changed")
        with self.assertRaises(ValueError): b.verify_bundle(self.lock,self.bundle)

    def test_symlink(self):
        target=self.bundle/"linux_7.0.0-44.44.dsc"
        saved=self.root/"saved"
        target.rename(saved)
        target.symlink_to(saved)
        with self.assertRaises(ValueError): b.verify_bundle(self.lock,self.bundle)

    def test_lock_digest(self):
        path=self.root/"lock"
        path.write_bytes(b.canonical(self.lock))
        self.assertEqual(b.read_lock(path,b.digest(path)),self.lock)
        with self.assertRaises(ValueError): b.read_lock(path,"f"*64)
        path.write_text('{"schema":1,"schema":2}')
        with self.assertRaises(ValueError): b.read_lock(path,b.digest(path))

    def test_bad_source_names(self):
        for name in ("../linux_7.0.0.orig.tar.gz","linux_7.0.0-45.45.dsc","evil"):
            lock=copy.deepcopy(self.lock)
            lock["files"][name]=lock["files"].pop("linux_7.0.0-44.44.dsc")
            with self.assertRaises(ValueError): b.validate_source(lock)

    def test_dependency_inventory(self):
        observed={"gcc":"1:15.1","libc6:amd64":"2.43"}
        with patch.object(b,"installed_packages",return_value=observed):
            lock=b.dependency_lock()
            b.verify_dependencies(lock)
            for pkgs in ({"gcc":"1:15.1"},{"gcc":"1:15.2","libc6:amd64":"2.43"},
                         dict(observed,extra="1")):
                with self.assertRaises(ValueError): b.verify_dependencies(dict(lock,packages=pkgs))

    def test_dpkg_partial_state(self):
        with patch.object(b.subprocess,"check_output",return_value="gcc\t1\tinstalled\nlibc6\t2\thalf-configured\n"):
            with self.assertRaises(ValueError): b.installed_packages()


class Changelog(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.master=self.root/"debian.master/changelog"
        self.active=self.root/"debian/changelog"
        self.master.parent.mkdir()
        self.active.parent.mkdir()
        self.raw=(b"linux (7.0.0-44.44) resolute; urgency=medium\n\n"
                  b"  * Test fixture.\n\n"
                  b" -- Fixture <fixture@example.invalid>  Fri, 06 Nov 2026 00:00:00 +0000\n")
        self.master.write_bytes(self.raw)
        self.active.write_bytes(self.raw)

    def test_synchronize_both_real_changelogs(self):
        original=changelog.identity(self.master)
        changelog.apply(self.root,"4345")
        expected=self.raw.replace(b"7.0.0-44.44",k.bundle_spec("4345")[1].encode(),1)
        self.assertEqual(self.master.read_bytes(),expected)
        self.assertEqual(self.active.read_bytes(),expected)
        self.assertEqual(changelog.verify(self.root,"4345"),original[2])
        self.assertEqual(changelog.identity(self.active)[1],k.bundle_spec("4345")[1])

    def test_in_tree_alias_updated_only_once(self):
        self.active.unlink()
        self.active.symlink_to("../debian.master/changelog")
        changelog.apply(self.root,"4345")
        self.assertTrue(self.active.is_symlink())
        changelog.verify(self.root,"4345")

    def test_wrong_active_version_refused_before_writing(self):
        self.active.write_bytes(self.raw.replace(b"7.0.0-44.44",b"7.0.0-45.45"))
        with self.assertRaises(ValueError): changelog.apply(self.root,"4345")
        self.assertEqual(self.master.read_bytes(),self.raw)

    def test_wrong_active_timestamp_refused_before_writing(self):
        self.active.write_bytes(self.raw.replace(b"00:00:00",b"01:00:00"))
        with self.assertRaises(ValueError): changelog.apply(self.root,"4345")
        self.assertEqual(self.master.read_bytes(),self.raw)

    def test_outside_symlink_refused(self):
        with tempfile.TemporaryDirectory() as external:
            target=Path(external)/"changelog"
            target.write_bytes(self.raw)
            self.active.unlink()
            self.active.symlink_to(target)
            with self.assertRaises(ValueError): changelog.apply(self.root,"4345")
            self.assertEqual(target.read_bytes(),self.raw)
            self.assertEqual(self.master.read_bytes(),self.raw)

    def test_verify_refuses_active_version_regression(self):
        changelog.apply(self.root,"4345")
        self.active.write_bytes(self.raw)
        with self.assertRaises(ValueError): changelog.verify(self.root,"4345")


class Provenance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.Integrity.setUpClass()

    @classmethod
    def tearDownClass(cls):
        fixtures.Integrity.tearDownClass()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)

    def test_tree_delta_covers_content_mode_and_symlinks(self):
        tree=self.root/"tree"
        tree.mkdir()
        (tree/"file").write_text("before")
        (tree/"link").symlink_to("file")
        before=p.inventory(tree)
        (tree/"file").write_text("after")
        (tree/"file").chmod(0o700)
        (tree/"link").unlink()
        (tree/"new").write_text("new")
        after=p.inventory(tree)
        changes=p.delta(before,after)
        self.assertEqual(set(changes),{"file","link","new"})
        self.assertIsNone(changes["link"]["after"])
        self.assertIsNone(changes["new"]["before"])
        self.assertEqual(changes["file"]["after"]["mode"],0o700)

    def fixture(self,name,mutation=False,archive_lock=False):
        out=self.root/name
        out.mkdir()
        for fname,value in (("SOURCE-LOCK.json",{}),("DEPENDENCY-LOCK.json",{}),
                            ("SOURCE-TREE-PRISTINE.json",{}),("SOURCE-TREE-PREPARED.json",{}),
                            ("SOURCE-DELTA.json",{}),("TOOLCHAIN.json",{})):
            p.write_new(out/fname,value)
        if archive_lock:
            shutil.copyfile(ROOT/"build-locks/resolute-amd64-dependencies.json",out/"DEPENDENCY-LOCK.json")
            shutil.copyfile(ROOT/"build-locks/resolute-amd64-archives.json",out/"DEPENDENCY-ARCHIVES.json")
        expected=k.bundle_spec("4345")[2]
        for i,(fname,(pkg,arch)) in enumerate(expected.items()):
            if mutation and i==0:
                fixtures.Integrity.make_deb(out/fname,pkg,arch,k.bundle_spec("4345")[1],depends="libc6")
            else:
                shutil.copyfile(fixtures.Integrity.good/fname,out/fname)
        (out/"SHA256SUMS").write_text("".join(b.digest(out/fname)+"  "+fname+"\n" for fname in sorted(expected)))
        p.seal(out,b.digest(out/"SOURCE-LOCK.json"),b.digest(out/"DEPENDENCY-LOCK.json"),
               b.digest(out/"SOURCE-TREE-PREPARED.json"),b.digest(out/"SOURCE-DELTA.json"),
               b.digest(out/"TOOLCHAIN.json"),"a"*40,123,8,"4345")
        return out

    def test_common_header_preflight_uses_real_package_identity(self):
        name=next(iter(k.bundle_spec("4345")[2]))
        out=self.root/name
        shutil.copyfile(fixtures.Integrity.good/name,out)
        k.check_common_header(out,"4345")
        wrong=out.with_name(name.replace(k.bundle_spec("4345")[1],"7.0.0-44.44"))
        shutil.copyfile(out,wrong)
        with self.assertRaises(ValueError): k.check_common_header(wrong,"4345")
        # Merely renaming stock-version bytes to the expected filename cannot pass.
        out.unlink()
        fixtures.Integrity.make_deb(out,"linux-headers-7.0.0-4345","all","7.0.0-44.44")
        with self.assertRaises(ValueError): k.check_common_header(out,"4345")

    def test_compare_actual_bundles(self):
        a,b=self.fixture("first"),self.fixture("second")
        result=p.compare(p.verify(a),p.verify(b))
        self.assertEqual(result["status"],"MATCH")
        self.assertEqual(len(result["packages"]),5)
        self.assertEqual(result["provenance_authenticity"],"UNVERIFIED")

    def test_archive_bound_pair_and_legacy_gate(self):
        first,second=self.fixture("first",archive_lock=True),self.fixture("second",archive_lock=True)
        left,right=p.verify(first),p.verify(second)
        self.assertEqual(p.compare(left,right,require_archive_lock=True)["dependency_archive_lock"],"MATCH")
        legacy=p.verify(self.fixture("legacy"))
        with self.assertRaises(ValueError): p.compare(legacy,legacy,require_archive_lock=True)
        with self.assertRaises(ValueError): p.compare(left,legacy)

    def public_fixture(self,name,mutation=False):
        out=self.fixture(name,mutation=mutation,archive_lock=True)
        shutil.copyfile(ROOT/"build-locks/linux-7.0.0-44.44.json",out/"SOURCE-LOCK.json")
        (out/"BUILD-PROVENANCE.json").unlink()
        p.seal(out,b.digest(out/"SOURCE-LOCK.json"),b.digest(out/"DEPENDENCY-LOCK.json"),
               b.digest(out/"SOURCE-TREE-PREPARED.json"),b.digest(out/"SOURCE-DELTA.json"),
               b.digest(out/"TOOLCHAIN.json"),"a"*40,1793928211,4,"4345")
        return out

    def test_public_evidence_only_exact_hashes(self):
        left=ci.make_evidence(self.public_fixture("a"),ROOT,"a"*40,"a")
        right=ci.make_evidence(self.public_fixture("b"),ROOT,"a"*40,"b")
        self.assertEqual(set(left),set(ci.FIELDS)|{"schema","variant","archive_lock_sha256","packages"})
        result=ci.compare(left,right,ROOT,"a"*40)
        self.assertEqual(result["status"],"MATCH")
        self.assertEqual(result["cross_runner_raw_archive_rehash"],"NOT_PERFORMED")
        self.assertEqual(len(result["packages"]),5)
        self.assertNotIn(str(self.root),json.dumps(left))

    def test_public_evidence_rejects_changed_package_bytes(self):
        left=ci.make_evidence(self.public_fixture("a"),ROOT,"a"*40,"a")
        right=ci.make_evidence(self.public_fixture("b",mutation=True),ROOT,"a"*40,"b")
        with self.assertRaises(ValueError): ci.compare(left,right,ROOT,"a"*40)

    def test_public_evidence_requires_actual_validated_bundle(self):
        out=self.public_fixture("a")
        next(out.glob("*.deb")).write_bytes(b"corrupted")
        with self.assertRaises(ValueError): ci.make_evidence(out,ROOT,"a"*40,"a")
        with self.assertRaises(ValueError):
            ci.make_evidence(self.fixture("legacy"),ROOT,"a"*40,"a")

    def test_public_evidence_refuses_extra_fields_or_wrong_identity(self):
        record=ci.make_evidence(self.public_fixture("a"),ROOT,"a"*40,"a")
        for field,value in (("private_path","/private"),("variant","b"),("jobs",True),
                            ("archive_lock_sha256","f"*64),("repo_commit","f"*40)):
            invalid=dict(record,**{field:value})
            with self.subTest(field=field),self.assertRaises(ValueError):
                ci.validate(invalid,ROOT,"a"*40,"a")
        invalid=copy.deepcopy(record)
        invalid["packages"].pop(next(iter(invalid["packages"])))
        with self.assertRaises(ValueError): ci.validate(invalid,ROOT,"a"*40,"a")

    def test_archive_lock_tampering(self):
        out=self.fixture("archive",archive_lock=True)
        record=p.verify(out)
        lock=out/"DEPENDENCY-ARCHIVES.json"
        obj=json.loads(lock.read_bytes())
        obj["archives"].pop(next(iter(obj["archives"])))
        lock.write_bytes(b.canonical(obj))
        record["artifacts"][lock.name]=dict(size=lock.stat().st_size,sha256=b.digest(lock))
        (out/"BUILD-PROVENANCE.json").write_bytes(b.canonical(record))
        with self.assertRaises(ValueError): p.verify(out)

    def test_diagnostic_actual_matching_packages(self):
        first,second=self.fixture("first"),self.fixture("second")
        report=diagnostic.diagnose(first,second)
        self.assertEqual(report["status"],"MATCH")
        self.assertEqual(report["package_differences"],{})
        self.assertEqual(report["qualification"],"NOT_ESTABLISHED_BY_DIAGNOSTIC")

    def test_diagnostic_actual_changed_control_archive(self):
        first,second=self.fixture("first"),self.fixture("second",mutation=True)
        report=diagnostic.diagnose(first,second)
        self.assertEqual(report["status"],"DIFFERENT")
        self.assertEqual(len(report["package_differences"]),1)
        change=next(iter(report["package_differences"].values()))
        self.assertIn("control",change["control"]["content_examples"])
        self.assertFalse(change["archive_encoding_difference_possible"])
        self.assertEqual(report["input_differences"],[])
        # The diagnostic neither rewrites packages nor creates new manifests.
        p.verify(first)
        p.verify(second)

    def test_diagnostic_classifies_content_metadata_and_order(self):
        a={"one":{"sha256":"a","mode":420},"two":{"sha256":"b","mode":420},"gone":{}}
        b={"one":{"sha256":"a","mode":448},"two":{"sha256":"c","mode":420},"new":{}}
        change=diagnostic.compare_members((a,list(a)),(b,list(reversed(b))))
        self.assertEqual(change["metadata_examples"],["one"])
        self.assertEqual(change["content_examples"],["two"])
        self.assertEqual(change["removed_examples"],["gone"])
        self.assertEqual(change["added_examples"],["new"])
        self.assertFalse(change["order_matches"])

    def test_diagnostic_refuses_corrupted_bundle(self):
        first,second=self.fixture("first"),self.fixture("second")
        next(second.glob("*.deb")).write_bytes(b"not an archive")
        with self.assertRaises(ValueError): diagnostic.diagnose(first,second)

    def test_diagnostic_bounds_examples(self):
        a={str(i):{} for i in range(101)}
        change=diagnostic.compare_members((a,list(a)),({},[]))
        self.assertEqual(change["removed_count"],101)
        self.assertEqual(len(change["removed_examples"]),100)

    def test_changed_artifact_rejected(self):
        out=self.fixture("first")
        f=next(out.glob("*.deb"))
        f.write_bytes(b"modified")
        with self.assertRaises(ValueError): p.verify(out)

    def test_distinct_sealed_bytes_rejected(self):
        a,b=self.fixture("first"),self.fixture("second",True)
        with self.assertRaises(ValueError): p.compare(p.verify(a),p.verify(b))

    def test_unexpected_output_rejected(self):
        out=self.fixture("first")
        (out/"unexpected").write_text("extra")
        with self.assertRaises(ValueError): p.verify(out)

    def test_forged_manifest_cannot_bypass_debian_payload_validation(self):
        out=self.fixture("first")
        record=p.verify(out)
        name=next(iter(k.bundle_spec("4345")[2]))
        (out/name).write_bytes(b"not a Debian archive")
        record["artifacts"][name]=dict(size=(out/name).stat().st_size,sha256=b.digest(out/name))
        (out/"SHA256SUMS").write_text("".join(b.digest(out/n)+"  "+n+"\n"
                                             for n in sorted(k.bundle_spec("4345")[2])))
        record["artifacts"]["SHA256SUMS"]=dict(size=(out/"SHA256SUMS").stat().st_size,
                                                 sha256=b.digest(out/"SHA256SUMS"))
        (out/"BUILD-PROVENANCE.json").write_bytes(b.canonical(record))
        with self.assertRaises((ValueError,b.subprocess.SubprocessError)):
            p.verify(out)

    def test_invalid_build_parameters_rejected(self):
        out=self.fixture("first")
        record=p.verify(out)
        record["jobs"]=True
        (out/"BUILD-PROVENANCE.json").write_bytes(b.canonical(record))
        with self.assertRaises(ValueError): p.verify(out)


if __name__=="__main__":
    unittest.main(verbosity=2)
