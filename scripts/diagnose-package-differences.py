#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only Debian archive difference diagnostics, not a qualification waiver."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tarfile

import build_inputs as inputs
import build_provenance as provenance
import package_integrity as packages

MAX_MEMBERS = 500000
MAX_UNPACKED = 32 * 1024**3
MAX_DIFFERENCES = 100
BLOCK = 1024**2


def stream_digest(stream, size):
    h = hashlib.sha256()
    count = 0
    while chunk := stream.read(BLOCK):
        count += len(chunk)
        inputs.require(count <= size, "tar member exceeded declared size")
        h.update(chunk)
    inputs.require(count == size, "truncated tar member")
    return h.hexdigest()


def tar_inventory(path, option):
    inputs.require(option in ("--ctrl-tarfile", "--fsys-tarfile"), "invalid archive section")
    info = path.lstat()
    inputs.require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= packages.MAX_DEB,
                   "invalid Debian archive")
    process = subprocess.Popen(["dpkg-deb", option, str(path)], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    members = {}
    order = []
    unpacked = 0
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for member in archive:
                name = member.name
                posix = PurePosixPath(name)
                inputs.require(not posix.is_absolute() and ".." not in posix.parts and
                               len(name) <= 4096 and len(members) < MAX_MEMBERS,
                               "unsafe path or excessive archive member count")
                # Normalize the conventional leading ./ only; reject duplicates.
                name = str(posix)
                inputs.require(name not in members, "duplicate tar member: " + name)
                inputs.require(0 <= member.size <= MAX_UNPACKED, "invalid tar member size")
                unpacked += member.size
                inputs.require(unpacked <= MAX_UNPACKED, "excessive unpacked size")
                kind = member.type.decode("ascii", errors="backslashreplace")
                entry = dict(type=kind, mode=member.mode, uid=member.uid, gid=member.gid,
                             uname=member.uname, gname=member.gname, mtime=member.mtime,
                             size=member.size, link=member.linkname,
                             devmajor=member.devmajor, devminor=member.devminor,
                             pax=dict(sorted(member.pax_headers.items())))
                if member.isreg():
                    stream = archive.extractfile(member)
                    inputs.require(stream is not None, "missing regular member data")
                    with stream:
                        entry["sha256"] = stream_digest(stream, member.size)
                members[name] = entry
                order.append(name)
        # Drain tar end padding; do not let the producer block on a full pipe.
        while process.stdout.read(BLOCK):
            pass
        inputs.require(process.wait() == 0, "dpkg-deb failed to decode archive")
    finally:
        process.stdout.close()
        if process.poll() is None:
            process.kill()
            process.wait()
    return members, order


def compare_members(left, right):
    a, order_a = left
    b, order_b = right
    missing = sorted(set(a)-set(b))
    added = sorted(set(b)-set(a))
    changed_content = []
    changed_metadata = []
    for name in sorted(set(a)&set(b)):
        x,y = a[name],b[name]
        if any(x.get(k)!=y.get(k) for k in ("sha256","size","type","link","devmajor","devminor")):
            changed_content.append(name)
        if any(x.get(k)!=y.get(k) for k in ("mode","uid","gid","uname","gname","mtime","pax")):
            changed_metadata.append(name)
    result=dict(order_matches=order_a==order_b, left_members=len(a), right_members=len(b))
    for key, values in (("removed",missing),("added",added),("content",changed_content),
                        ("metadata",changed_metadata)):
        result[key+"_count"]=len(values)
        result[key+"_examples"]=values[:MAX_DIFFERENCES]
    return result


def diagnose(first, second):
    inputs.require(first.resolve()!=second.resolve(), "require two distinct output directories")
    a,b=provenance.verify(first),provenance.verify(second)
    inputs.require(a["abi"]==b["abi"], "cannot compare different kernel ABIs")
    _,_,expected=packages.bundle_spec(a["abi"])
    keys=("repo_commit","source_lock_sha256","dependency_lock_sha256","source_date_epoch",
          "jobs","pristine_source_tree_sha256","prepared_source_tree_sha256",
          "source_delta_sha256","toolchain_sha256")
    input_differences=[k for k in keys if a[k]!=b[k]]
    if a["artifacts"].get("DEPENDENCY-ARCHIVES.json")!=b["artifacts"].get("DEPENDENCY-ARCHIVES.json"):
        input_differences.append("dependency_archive_lock")
    differences={}
    for name in sorted(expected):
        if a["artifacts"][name]==b["artifacts"][name]:
            continue
        entry=dict(left=a["artifacts"][name],right=b["artifacts"][name])
        for label,option in (("control","--ctrl-tarfile"),("data","--fsys-tarfile")):
            entry[label]=compare_members(tar_inventory(first/name,option),tar_inventory(second/name,option))
        # Identical semantic member inventories do not establish identical tar
        # headers, padding, compression, ar member headers, or archive bytes.
        entry["archive_encoding_difference_possible"]=all(
            entry[label]["order_matches"] and
            not any(entry[label][k+"_count"] for k in ("removed","added","content","metadata"))
            for label in ("control","data"))
        differences[name]=entry
    return dict(schema=1,status="DIFFERENT" if input_differences or differences else "MATCH",
                input_differences=input_differences,package_differences=differences,
                qualification="NOT_ESTABLISHED_BY_DIAGNOSTIC",
                hardware_qualification="NOT_TESTED")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first",type=Path)
    parser.add_argument("second",type=Path)
    parser.add_argument("--report",type=Path,required=True)
    args=parser.parse_args()
    try:
        report=diagnose(args.first,args.second)
        # Keep reports outside the sealed directories; never mutate either input.
        target=args.report.resolve()
        inputs.require(not any(target.is_relative_to(p.resolve()) for p in (args.first,args.second)),
                       "report must be outside both sealed output directories")
        fd=os.open(args.report,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"w") as out:
            json.dump(report,out,sort_keys=True,indent=2,allow_nan=False)
            out.write("\n")
        print("PACKAGE_DIAGNOSTIC="+report["status"])
        return 0 if report["status"]=="MATCH" else 2
    except (OSError,ValueError,TypeError,KeyError,tarfile.TarError,subprocess.SubprocessError) as exc:
        print("PACKAGE_DIAGNOSTIC_FAILURE:",exc,file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
