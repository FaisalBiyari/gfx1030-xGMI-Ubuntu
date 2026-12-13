#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only source distribution verification for a proposed future release.

Requires independently approved binary provenance and source review digests.
A successful result checks structural evidence, not legal compliance,
publisher authenticity, actual build history or hardware qualification.
Never publishes, installs, extracts archives, or runs package scripts.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile

import build_inputs as inputs
import build_provenance as provenance
import package_integrity as packages

MAX_MEMBERS = 500000
MAX_TAR = 16 * 1024**3
MAX_CONFIG = 2 * 1024**2
REVIEW_MAX = 65536
REVIEW_FIELDS = {"schema","repo_commit","binary_provenance_sha256","source_files",
                 "reviewer","source_correspondence","generated_source_and_scripts",
                 "third_party_notices","source_delivery","review_notes"}
REQUIRED = ("prepared-source.tar.gz","project-source.tar","kernel.config")


def regular(path, limit):
    st = path.lstat()
    inputs.require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= limit,
                   "invalid regular file: "+path.name)
    return st.st_size


def safe_name(name):
    p = PurePosixPath(name)
    inputs.require(not p.is_absolute() and ".." not in p.parts and
                   len(name)<=4096 and not any(ord(c)<32 or ord(c)==127 for c in name),
                   "unsafe tar member")
    return str(p)


def safe_link(name, target):
    p=PurePosixPath(target)
    inputs.require(target and not p.is_absolute() and len(target)<=4096 and
                   not any(ord(c)<32 or ord(c)==127 for c in target), "unsafe link target")
    parts=list(PurePosixPath(name).parent.parts)
    for part in p.parts:
        if part=="..":
            inputs.require(bool(parts),"link leaves archive root")
            parts.pop()
        elif part!=".":
            parts.append(part)


def member_digest(archive, member, git=False):
    h=hashlib.sha1() if git else hashlib.sha256()
    if git:
        h.update(f"blob {member.size}\0".encode())
    count=0
    with archive.extractfile(member) as stream:
        while chunk:=stream.read(1024*1024):
            count+=len(chunk)
            inputs.require(count<=member.size,"oversized archive member")
            h.update(chunk)
    inputs.require(count==member.size,"truncated archive member")
    return h.hexdigest()


def tar_inventory(path, git=False):
    regular(path,MAX_TAR)
    record={}
    seen=set()
    total=0
    with tarfile.open(path,mode="r|*") as archive:
        for member in archive:
            name=safe_name(member.name)
            inputs.require(name not in seen and len(seen)<MAX_MEMBERS,"duplicate or excessive archive members")
            seen.add(name)
            total+=member.size
            inputs.require(0<=member.size<=MAX_TAR and total<=MAX_TAR,"archive expansion limit exceeded")
            if name==".":
                inputs.require(member.isdir(),"invalid archive root")
                continue
            if member.isdir():
                if not git:
                    record[name]=dict(type="directory",mode=member.mode)
            elif member.isreg():
                digest=member_digest(archive,member,git)
                if git:
                    mode="100755" if member.mode&0o111 else "100644"
                    record[name]=(mode,digest)
                else:
                    record[name]=dict(type="file",mode=member.mode,size=member.size,sha256=digest)
            elif member.issym():
                safe_link(name,member.linkname)
                if git:
                    raw=member.linkname.encode("utf-8",errors="surrogateescape")
                    record[name]=("120000",hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest())
                else:
                    record[name]=dict(type="symlink",target=member.linkname)
            else:
                raise ValueError("unsupported archive member type")
    inputs.require(record,"empty source archive")
    # Even a matching symlink must not be used as the parent of another
    # member. Archive verification does not authorize unsafe extraction.
    for name in record:
        for parent in PurePosixPath(name).parents:
            if str(parent)==".":
                break
            if git:
                inputs.require(str(parent) not in record,"archive member nested below file/link")
            else:
                inputs.require(record.get(str(parent),{}).get("type")=="directory",
                               "archive member lacks real parent directory")
    return record


def git_inventory(repo,commit):
    inputs.require(isinstance(commit,str) and re.fullmatch(r"[0-9a-f]{40}",commit),
                   "invalid commit")
    actual=subprocess.check_output(["git","-C",str(repo),"rev-parse",commit+"^{commit}"],
                                   text=True,timeout=30).strip()
    inputs.require(actual==commit,"missing exact build commit")
    raw=subprocess.check_output(["git","-C",str(repo),"ls-tree","-rz","--full-tree",commit],
                                timeout=30)
    result={}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        meta,name=entry.split(b"\t",1)
        mode,kind,sha=meta.decode("ascii").split()
        name=name.decode("utf-8",errors="surrogateescape")
        inputs.require(safe_name(name)==name and name not in result and kind=="blob" and
                       mode in ("100644","100755","120000") and re.fullmatch(r"[0-9a-f]{40}",sha),
                       "unsupported or duplicate Git source entry")
        result[name]=(mode,sha)
    inputs.require(result,"empty Git source tree")
    return result


def package_config(path,name):
    proc=subprocess.Popen(["dpkg-deb","--fsys-tarfile",str(path)],stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL)
    found=None
    try:
        with tarfile.open(fileobj=proc.stdout,mode="r|") as archive:
            for member in archive:
                if safe_name(member.name)!=name:
                    continue
                inputs.require(found is None and member.isreg() and 0<member.size<=MAX_CONFIG,
                               "invalid or duplicate package configuration")
                with archive.extractfile(member) as stream:
                    found=stream.read(MAX_CONFIG+1)
                inputs.require(len(found)==member.size,"invalid config bytes")
        while proc.stdout.read(1024*1024):
            pass
        inputs.require(proc.wait(timeout=30)==0 and found is not None,"required config not found")
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return found


def verify_review(review,build_digest,commit):
    inputs.require(isinstance(review,dict) and set(review)==REVIEW_FIELDS and
                   type(review["schema"]) is int and review["schema"]==1 and
                   review["repo_commit"]==commit and review["binary_provenance_sha256"]==build_digest,
                   "review is not bound to this binary build")
    for field in ("source_correspondence","generated_source_and_scripts","third_party_notices","source_delivery"):
        inputs.require(review[field]=="APPROVED_BY_REVIEWER","unapproved review gate: "+field)
    for field,limit in (("reviewer",256),("review_notes",4096)):
        value=review[field]
        inputs.require(isinstance(value,str) and 0<len(value.strip())<=limit,
                       "missing accountable review field: "+field)
    entries=review["source_files"]
    inputs.require(isinstance(entries,dict) and set(entries) in
                   (set(REQUIRED),set(REQUIRED)|{"additional-source.tar.gz"}),
                   "invalid source file review set")
    for name,entry in entries.items():
        inputs.require(isinstance(entry,dict) and set(entry)=={"size","sha256"} and
                       type(entry["size"]) is int and 0<entry["size"]<=MAX_TAR and
                       isinstance(entry["sha256"],str) and inputs.SHA.fullmatch(entry["sha256"]),
                       "invalid reviewed file identity: "+name)
    return entries


def verify(source,out,repo,build_digest,review_digest):
    for directory in (source,out,repo):
        inputs.require(directory.is_dir() and not directory.is_symlink(),"invalid source/build/repo directory")
    inputs.require(source.resolve()!=out.resolve(),"source and binary output must be separate")
    record_path=out/"BUILD-PROVENANCE.json"
    regular(record_path,4*1024**2)
    inputs.require(inputs.SHA.fullmatch(build_digest) and inputs.digest(record_path)==build_digest,
                   "unapproved build provenance")
    record=provenance.verify(out)
    inputs.require("DEPENDENCY-ARCHIVES.json" in record["artifacts"],"archive-bound build required")
    review_path=source/"SOURCE-REVIEW.json"
    regular(review_path,REVIEW_MAX)
    review=inputs.read_lock(review_path,review_digest)
    entries=verify_review(review,build_digest,record["repo_commit"])
    inputs.require({p.name for p in source.iterdir()}==set(entries)|{"SOURCE-REVIEW.json","base"},
                   "unexpected or missing source distribution files")
    for name,entry in entries.items():
        path=source/name
        inputs.require(regular(path,MAX_TAR)==entry["size"] and inputs.digest(path)==entry["sha256"],
                       "reviewed source artifact mismatch: "+name)
    for relative,digest in (
        ("build-locks/linux-7.0.0-44.44.json",record["source_lock_sha256"]),
        ("build-locks/resolute-amd64-dependencies.json",record["dependency_lock_sha256"]),
        ("build-locks/resolute-amd64-archives.json",record["artifacts"]["DEPENDENCY-ARCHIVES.json"]["sha256"]),
    ):
        raw=subprocess.check_output(["git","-C",str(repo),"show",record["repo_commit"]+":"+relative],
                                    timeout=30)
        inputs.require(hashlib.sha256(raw).hexdigest()==digest,
                       "build lock not identical to exact Git commit: "+relative)
    lock=inputs.read_lock(out/"SOURCE-LOCK.json",record["source_lock_sha256"])
    inputs.verify_bundle(lock,source/"base")
    prepared=tar_inventory(source/"prepared-source.tar.gz")
    expected=provenance.read_inventory(out/"SOURCE-TREE-PREPARED.json")
    inputs.require(prepared==expected,"prepared source archive differs from recorded build inputs")
    for name in ("COPYING","Makefile","LICENSES"):
        inputs.require(name in prepared,"missing required kernel source/license path: "+name)
    project=tar_inventory(source/"project-source.tar",git=True)
    inputs.require(project==git_inventory(repo,record["repo_commit"]),
                   "project archive differs from exact Git tree")
    for name in ("LICENSE","scripts/build-kernel.sh","scripts/install-debs.sh"):
        inputs.require(name in project,"missing project license/build/install input: "+name)
    if "additional-source.tar.gz" in entries:
        tar_inventory(source/"additional-source.tar.gz")
    krel,_,expected_packages=packages.bundle_spec(record["abi"])
    configs={}
    for name,(pkg,_) in expected_packages.items():
        if pkg=="linux-modules-"+krel:
            configs["modules"]=package_config(out/name,"boot/config-"+krel)
        elif pkg=="linux-headers-"+krel:
            configs["headers"]=package_config(out/name,"usr/src/linux-headers-"+krel+"/.config")
    config_path=source/"kernel.config"
    regular(config_path,MAX_CONFIG)
    raw=config_path.read_bytes()
    inputs.require(configs=={"modules":raw,"headers":raw},"distributed config bytes differ")
    return dict(schema=1,repo_commit=record["repo_commit"],abi=record["abi"],
                binary_provenance_sha256=build_digest,source_review_sha256=review_digest,
                source_files=entries,base_source_sha256=record["source_lock_sha256"],
                result="STRUCTURAL_SOURCE_EVIDENCE_VERIFIED",
                reviewer_assertions="EXTERNALLY_APPROVED_DIGEST_REQUIRED_NOT_INDEPENDENTLY_ATTESTED",
                license_compliance="NOT_DETERMINED_BY_TOOL",
                publication="NOT_PERFORMED",hardware_qualification="NOT_TESTED")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--binary-output",type=Path,required=True)
    p.add_argument("--repo",type=Path,required=True)
    p.add_argument("--approved-build-sha256",required=True)
    p.add_argument("--approved-review-sha256",required=True)
    a=p.parse_args()
    try:
        report=verify(a.source,a.binary_output,a.repo,a.approved_build_sha256,a.approved_review_sha256)
        print(json.dumps(report,sort_keys=True,indent=2))
        return 0
    except (OSError,ValueError,TypeError,KeyError,tarfile.TarError,subprocess.SubprocessError) as exc:
        print("SOURCE_DISTRIBUTION_GATE_FAILURE:",exc,file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
