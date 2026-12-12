#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Deterministic source-tree evidence and build-output provenance."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import build_inputs as inputs
import dependency_archives as archives
import package_integrity as packages


def inventory(root):
    root = root.resolve(strict=True)
    inputs.require(root.is_dir(), "tree root is not a directory")
    result = {}
    def fail(exc):
        raise exc
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=fail):
        for name in sorted(dirs + names):
            path = Path(directory) / name
            key = path.relative_to(root).as_posix()
            info = path.lstat()
            mode = stat.S_IMODE(info.st_mode)
            if stat.S_ISLNK(info.st_mode):
                result[key] = dict(type="symlink", target=os.readlink(path))
                if name in dirs:
                    dirs.remove(name)
            elif stat.S_ISDIR(info.st_mode):
                result[key] = dict(type="directory", mode=mode)
            elif stat.S_ISREG(info.st_mode):
                result[key] = dict(type="file", mode=mode, size=info.st_size, sha256=inputs.digest(path))
            else:
                raise ValueError("unsupported source-tree object: " + key)
    return result


def delta(before, after):
    return {p: dict(before=before.get(p), after=after.get(p))
            for p in sorted(set(before) | set(after)) if before.get(p) != after.get(p)}


def write_new(path, value):
    with path.open("xb") as f:
        f.write(inputs.canonical(value))


def read_inventory(path):
    with path.open("r") as f:
        value = json.load(f, object_pairs_hook=inputs.unique)
    inputs.require(isinstance(value, dict), "invalid source inventory")
    return value


def tools():
    commands = {
        "gcc": ["gcc", "--version"], "g++": ["g++", "--version"],
        "ld": ["ld", "--version"], "clang": ["clang", "--version"],
        "rustc": ["rustc", "-vV"], "make": ["make", "--version"],
        "dpkg": ["dpkg", "--version"], "pahole": ["pahole", "--version"],
        "fakeroot": ["fakeroot", "--version"], "git": ["git", "--version"],
        "python3": ["python3", "--version"], "zstd": ["zstd", "--version"],
    }
    result = {}
    for key, argv in commands.items():
        import shutil
        path = shutil.which(argv[0])
        inputs.require(path is not None, "missing tool " + key)
        output = subprocess.check_output(argv, stderr=subprocess.STDOUT, text=True, timeout=30)
        result[key] = dict(sha256=inputs.digest(Path(path).resolve(strict=True)), version=output.strip())
    return result


def verify_archive_lock(out, artifacts, deps_lock):
    name="DEPENDENCY-ARCHIVES.json"
    if name not in artifacts:
        return None
    pkgs=archives.dependencies(out/"DEPENDENCY-LOCK.json",deps_lock)
    digest=artifacts[name]["sha256"]
    archives.validate(inputs.read_lock(out/name,digest),pkgs,deps_lock)
    return digest


def seal(out, source_lock, deps_lock, source_tree, source_delta, toolchain, repo_commit, epoch, jobs, abi):
    inputs.require(bool(inputs.SHA.fullmatch(source_lock)) and bool(inputs.SHA.fullmatch(deps_lock)),
                   "missing approved input digest")
    inputs.require(len(repo_commit)==40 and all(c in "0123456789abcdef" for c in repo_commit),
                   "missing repository commit")
    for name in ("SOURCE-LOCK.json", "DEPENDENCY-LOCK.json", "SOURCE-TREE-PRISTINE.json",
                 "SOURCE-TREE-PREPARED.json", "SOURCE-DELTA.json", "TOOLCHAIN.json"):
        inputs.require((out / name).is_file(), "missing build evidence: " + name)
    inputs.require(inputs.digest(out/"SOURCE-LOCK.json")==source_lock and
                   inputs.digest(out/"DEPENDENCY-LOCK.json")==deps_lock,
                   "copied lock differs from approved input")
    inputs.require(inputs.digest(out/"SOURCE-TREE-PREPARED.json")==source_tree and
                   inputs.digest(out/"SOURCE-DELTA.json")==source_delta and
                   inputs.digest(out/"TOOLCHAIN.json")==toolchain, "build evidence drift")
    artifacts = {}
    for p in sorted(out.iterdir()):
        st=p.lstat()
        inputs.require(stat.S_ISREG(st.st_mode), "unexpected build output object")
        artifacts[p.name]=dict(size=st.st_size, sha256=inputs.digest(p))
    verify_archive_lock(out,artifacts,deps_lock)
    _, _, expected = packages.bundle_spec(abi)
    inputs.require("SHA256SUMS" in artifacts and {x for x in artifacts if x.endswith(".deb")}==set(expected),
                   "missing or extra sealed package")
    sums=packages.parse_manifest((out/"SHA256SUMS").read_bytes(),expected,artifacts["SHA256SUMS"]["sha256"])
    inputs.require(all(artifacts[k]["sha256"]==v for k,v in sums.items()), "package manifest mismatch")
    inputs.require(type(epoch) is int and epoch>0 and type(jobs) is int and 1<=jobs<=16, "invalid build parameters")
    result=dict(schema=1, abi=abi, repo_commit=repo_commit, source_lock_sha256=source_lock,
                dependency_lock_sha256=deps_lock, source_date_epoch=epoch,
                jobs=jobs, pristine_source_tree_sha256=artifacts["SOURCE-TREE-PRISTINE.json"]["sha256"],
                prepared_source_tree_sha256=source_tree,
                source_delta_sha256=source_delta, toolchain_sha256=toolchain,
                artifacts=artifacts, reproducibility="NOT_TESTED",
                hardware_qualification="NOT_TESTED")
    write_new(out/"BUILD-PROVENANCE.json", result)


def verify(out):
    inputs.require(out.is_dir() and not out.is_symlink(), "invalid provenance directory")
    record_path=out/"BUILD-PROVENANCE.json"
    inputs.require(stat.S_ISREG(record_path.lstat().st_mode), "nonregular provenance record")
    record=read_inventory(record_path)
    fields={"schema","abi","repo_commit","source_lock_sha256","dependency_lock_sha256",
            "source_date_epoch","jobs","pristine_source_tree_sha256","prepared_source_tree_sha256",
            "source_delta_sha256","toolchain_sha256","artifacts","reproducibility","hardware_qualification"}
    inputs.require(set(record)==fields and type(record["schema"]) is int and record["schema"]==1 and
                   record["reproducibility"]=="NOT_TESTED" and record["hardware_qualification"]=="NOT_TESTED",
                   "invalid provenance record")
    inputs.require(type(record["source_date_epoch"]) is int and record["source_date_epoch"]>0 and
                   type(record["jobs"]) is int and 1<=record["jobs"]<=16 and
                   isinstance(record["repo_commit"],str) and len(record["repo_commit"])==40 and
                   all(c in "0123456789abcdef" for c in record["repo_commit"]), "invalid build parameters")
    _, _, expected=packages.bundle_spec(record["abi"])
    artifacts=record["artifacts"]
    inputs.require(isinstance(artifacts,dict) and
                   set(artifacts)=={p.name for p in out.iterdir()}-{"BUILD-PROVENANCE.json"} and
                   {k for k in artifacts if k.endswith(".deb")}==set(expected), "provenance artifact set mismatch")
    for name,entry in artifacts.items():
        p=out/name
        st=p.lstat()
        inputs.require(stat.S_ISREG(st.st_mode) and isinstance(entry,dict) and set(entry)=={"size","sha256"} and
                       type(entry["size"]) is int and st.st_size==entry["size"] and
                       inputs.digest(p)==entry["sha256"], "artifact digest mismatch: "+name)
    for field,name in (("source_lock_sha256","SOURCE-LOCK.json"),("dependency_lock_sha256","DEPENDENCY-LOCK.json"),
                       ("pristine_source_tree_sha256","SOURCE-TREE-PRISTINE.json"),
                       ("prepared_source_tree_sha256","SOURCE-TREE-PREPARED.json"),
                       ("source_delta_sha256","SOURCE-DELTA.json"),("toolchain_sha256","TOOLCHAIN.json")):
        inputs.require(record[field]==artifacts[name]["sha256"], "provenance input mismatch: "+field)
    sums=packages.parse_manifest((out/"SHA256SUMS").read_bytes(),expected,artifacts["SHA256SUMS"]["sha256"])
    inputs.require(all(artifacts[k]["sha256"]==v for k,v in sums.items()), "package manifest mismatch")
    inputs.require(read_inventory(out/"SOURCE-DELTA.json")==delta(read_inventory(out/"SOURCE-TREE-PRISTINE.json"),
                   read_inventory(out/"SOURCE-TREE-PREPARED.json")), "source delta is inconsistent")
    verify_archive_lock(out,artifacts,record["dependency_lock_sha256"])
    packages.validate_packages(out,record["abi"])
    return record


def compare(a,b,require_archive_lock=False):
    for key in ("abi","repo_commit","source_lock_sha256","dependency_lock_sha256","pristine_source_tree_sha256",
                "source_date_epoch","jobs","prepared_source_tree_sha256",
                "source_delta_sha256","toolchain_sha256"):
        inputs.require(a[key]==b[key], "build inputs differ: "+key)
    archive_a=a["artifacts"].get("DEPENDENCY-ARCHIVES.json")
    archive_b=b["artifacts"].get("DEPENDENCY-ARCHIVES.json")
    inputs.require(archive_a==archive_b,"binary dependency archive locks differ")
    inputs.require(not require_archive_lock or archive_a is not None,"binary dependency archive evidence required")
    left={k:v for k,v in a["artifacts"].items() if k.endswith(".deb")}
    right={k:v for k,v in b["artifacts"].items() if k.endswith(".deb")}
    inputs.require(len(left)==5 and len(right)==5 and left==right,
                   "package bytes differ or expected packages missing")
    return dict(status="MATCH", packages=left, hardware_qualification="NOT_TESTED",
                provenance_authenticity="UNVERIFIED",
                dependency_archive_lock="MATCH" if archive_a is not None else "NOT_RECORDED")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    q=sub.add_parser("inventory");q.add_argument("--tree",type=Path,required=True);q.add_argument("--output",type=Path,required=True)
    q=sub.add_parser("delta");q.add_argument("--before",type=Path,required=True);q.add_argument("--after",type=Path,required=True);q.add_argument("--output",type=Path,required=True)
    q=sub.add_parser("tools");q.add_argument("--output",type=Path,required=True)
    q=sub.add_parser("seal");q.add_argument("--out",type=Path,required=True)
    for key in ("source-lock","deps-lock","source-tree","source-delta","toolchain","repo-commit"):
        q.add_argument("--"+key,required=True)
    q.add_argument("--epoch",type=int,required=True);q.add_argument("--jobs",type=int,required=True);q.add_argument("--abi",required=True)
    q=sub.add_parser("verify");q.add_argument("--out",type=Path,required=True)
    q=sub.add_parser("compare");q.add_argument("first",type=Path);q.add_argument("second",type=Path)
    q.add_argument("--require-archive-lock",action="store_true")
    a=p.parse_args()
    try:
        if a.action=="inventory": write_new(a.output,inventory(a.tree))
        elif a.action=="delta": write_new(a.output,delta(read_inventory(a.before),read_inventory(a.after)))
        elif a.action=="tools": write_new(a.output,tools())
        elif a.action=="seal": seal(a.out,a.source_lock,a.deps_lock,a.source_tree,a.source_delta,a.toolchain,a.repo_commit,a.epoch,a.jobs,a.abi)
        elif a.action=="verify": verify(a.out);print("BUILD_PROVENANCE=VERIFIED; AUTHENTICITY=UNVERIFIED")
        else:
            inputs.require(a.first.resolve()!=a.second.resolve(), "require two distinct output directories")
            print(json.dumps(compare(verify(a.first),verify(a.second),a.require_archive_lock),indent=2))
        return 0
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as exc:
        print("BUILD_PROVENANCE_FAILURE:",exc,file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
