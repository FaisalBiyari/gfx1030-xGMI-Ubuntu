#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Bind every dependency version to authenticated archive metadata and bytes.

APT must authenticate the Packages indices before the record command.
This tool does not authenticate arbitrary text supplied as an index.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
from urllib.parse import quote
from urllib.request import urlopen

import build_inputs as inputs

SNAPSHOTS = ("20261125T000000Z", "20261106T000000Z")
POOL = re.compile(r"pool/(main|restricted|universe|multiverse)/[a-zA-Z0-9.+~_/-]+\.deb")
MAX_DEB = 2 * 1024**3
MAX_RECORD = 2 * 1024**2


def dependencies(path, sha):
    lock = inputs.read_lock(path, sha)
    inputs.require(isinstance(lock, dict) and set(lock) == {"schema", "architecture", "codename", "packages"}
                   and type(lock["schema"]) is int and lock["schema"] == 1
                   and lock["architecture"] == "amd64" and lock["codename"] == "resolute",
                   "invalid dependency lock identity")
    pkgs = lock["packages"]
    inputs.require(isinstance(pkgs, dict) and 1 <= len(pkgs) <= 4096 and all(
        inputs.PKG.fullmatch(k) and (":" not in k or k.endswith(":amd64"))
        and isinstance(v, str) and 0 < len(v) <= 256 and not any(ch.isspace() for ch in v)
        for k,v in pkgs.items()), "invalid dependency lock entries")
    return pkgs


def records(stream):
    fields = {}
    field = None
    size = 0
    for line in stream:
        size += len(line)
        inputs.require(size <= MAX_RECORD, "oversized Packages stanza")
        if not line.strip():
            if fields:
                yield fields
            fields, field, size = {}, None, 0
        elif line.startswith((" ", "\t")):
            inputs.require(field is not None, "orphan continuation")
            fields[field] += "\n" + line.strip()
        else:
            field, sep, value = line.partition(":")
            inputs.require(sep and field not in fields, "malformed or duplicate Packages field")
            fields[field] = value.strip()
    if fields:
        yield fields


def valid_entry(key, entry, version):
    inputs.require(isinstance(entry, dict) and set(entry) ==
                   {"package", "version", "architecture", "filename", "size", "sha256", "snapshot"},
                   "invalid archive entry")
    name, _, arch = key.partition(":")
    filename = entry["filename"]
    inputs.require(entry["package"] == name and entry["version"] == version and
                   entry["architecture"] in ("amd64", "all") and
                   (not arch or entry["architecture"] == arch) and entry["snapshot"] in SNAPSHOTS,
                   "archive identity mismatch: " + key)
    inputs.require(isinstance(filename, str) and POOL.fullmatch(filename) and
                   str(PurePosixPath(filename)) == filename and
                   all(x not in (".", "..") for x in PurePosixPath(filename).parts) and
                   PurePosixPath(filename).name.startswith(name + "_") and
                   PurePosixPath(filename).name.endswith("_" + entry["architecture"] + ".deb") and
                   type(entry["size"]) is int and 0 < entry["size"] <= MAX_DEB and
                   isinstance(entry["sha256"], str) and inputs.SHA.fullmatch(entry["sha256"]),
                   "unsafe or invalid archive metadata: " + key)


def resolve(pkgs, indices):
    wanted = {}
    for key, version in pkgs.items():
        wanted.setdefault((key.split(":")[0], version), []).append(key)
    found = {}
    for snapshot, stream in indices:
        inputs.require(snapshot in SNAPSHOTS, "unsupported snapshot")
        for f in records(stream):
            keys = wanted.get((f.get("Package"), f.get("Version")), [])
            if not keys or not f.get("Filename"):
                continue  # installed-status records are not archive metadata
            for key in keys:
                if ":" in key and f.get("Architecture") != key.split(":")[1]:
                    continue
                if f.get("Architecture") not in ("amd64", "all"):
                    continue
                inputs.require(f.get("Size", "").isdecimal(), "missing archive size: " + key)
                entry = dict(package=f["Package"], version=f["Version"], architecture=f["Architecture"],
                             filename=f["Filename"], size=int(f["Size"]), sha256=f.get("SHA256"),
                             snapshot=snapshot)
                valid_entry(key, entry, pkgs[key])
                if key in found:
                    old = found[key]
                    inputs.require({k:v for k,v in old.items() if k!="snapshot"} ==
                                   {k:v for k,v in entry.items() if k!="snapshot"},
                                   "conflicting authenticated archive identities: " + key)
                else:
                    found[key] = entry
    missing = sorted(set(pkgs)-set(found))
    inputs.require(not missing, f"missing exact authenticated archives ({len(missing)}): " + ", ".join(missing))
    return found


def validate(lock, pkgs, dep_sha):
    inputs.require(isinstance(lock, dict) and set(lock)=={"schema","dependency_lock_sha256","archives"} and
                   type(lock["schema"]) is int and lock["schema"]==1 and
                   lock["dependency_lock_sha256"]==dep_sha and isinstance(lock["archives"],dict) and
                   set(lock["archives"])==set(pkgs), "archive lock does not cover exact dependency inventory")
    names = set()
    for key, entry in lock["archives"].items():
        valid_entry(key,entry,pkgs[key])
        name=PurePosixPath(entry["filename"]).name
        inputs.require(name not in names,"duplicate archive basename")
        names.add(name)
    return lock["archives"]


def verify_one(path, entry):
    info=path.lstat()
    inputs.require(stat.S_ISREG(info.st_mode) and info.st_size==entry["size"] and
                   inputs.digest(path)==entry["sha256"], "archive byte mismatch: "+path.name)
    # Separate calls avoid ambiguous multi-field dpkg-deb output formatting.
    for field,key in (("Package","package"),("Version","version"),("Architecture","architecture")):
        value=subprocess.check_output(["dpkg-deb","-f",str(path),field],text=True,timeout=30).strip()
        inputs.require(value==entry[key],"archive control mismatch: "+path.name+" "+field)


def verify_directory(entries, directory):
    inputs.require(directory.is_dir() and not directory.is_symlink(),"invalid archive directory")
    inputs.require({p.name for p in directory.iterdir()}==
                   {PurePosixPath(e["filename"]).name for e in entries.values()},
                   "missing or extra dependency archives")
    for e in entries.values():
        verify_one(directory/PurePosixPath(e["filename"]).name,e)


def download_one(directory, entry):
    path=directory/PurePosixPath(entry["filename"]).name
    url="https://snapshot.ubuntu.com/ubuntu/"+entry["snapshot"]+"/"+quote(entry["filename"],safe="/")
    h=hashlib.sha256()
    count=0
    with urlopen(url,timeout=90) as response, path.open("xb") as out:
        # Refuse a redirect outside the authenticated Ubuntu snapshot origin.
        inputs.require(response.geturl().startswith("https://snapshot.ubuntu.com/"),
                       "unexpected archive response origin")
        while chunk:=response.read(1024*1024):
            count+=len(chunk)
            inputs.require(count<=entry["size"],"oversized dependency archive")
            h.update(chunk)
            out.write(chunk)
    inputs.require(count==entry["size"] and h.hexdigest()==entry["sha256"],
                   "downloaded archive mismatch: "+path.name)
    verify_one(path,entry)
    return count


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dependency-lock",required=True,type=Path)
    p.add_argument("--dependency-sha256",required=True)
    sub=p.add_subparsers(dest="action",required=True)
    q=sub.add_parser("record")
    q.add_argument("--index",action="append",required=True,help="SNAPSHOT=authenticated-record-file")
    for action in ("fetch","verify"):
        q=sub.add_parser(action)
        q.add_argument("--archive-lock",required=True,type=Path)
        q.add_argument("--archive-sha256",required=True)
        q.add_argument("--directory",required=True,type=Path)
    a=p.parse_args()
    try:
        pkgs=dependencies(a.dependency_lock,a.dependency_sha256)
        if a.action=="record":
            from contextlib import ExitStack
            with ExitStack() as stack:
                sources=[]
                for pair in a.index:
                    snapshot,sep,path=pair.partition("=")
                    inputs.require(sep and snapshot in SNAPSHOTS,"invalid index argument")
                    sources.append((snapshot,stack.enter_context(Path(path).open())))
                archives=resolve(pkgs,sources)
            lock=dict(schema=1,dependency_lock_sha256=a.dependency_sha256,archives=archives)
            validate(lock,pkgs,a.dependency_sha256)
            sys.stdout.buffer.write(inputs.canonical(lock))
        else:
            entries=validate(inputs.read_lock(a.archive_lock,a.archive_sha256),pkgs,a.dependency_sha256)
            if a.action=="fetch":
                a.directory.mkdir(mode=0o700)
                with ThreadPoolExecutor(max_workers=6) as pool:
                    count=sum(pool.map(lambda e:download_one(a.directory,e),entries.values()))
                print(f"DEPENDENCY_ARCHIVES_DOWNLOADED={len(entries)} BYTES={count}")
            verify_directory(entries,a.directory)
            print(f"DEPENDENCY_ARCHIVES=VERIFIED COUNT={len(entries)}")
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        print("DEPENDENCY_ARCHIVE_FAILURE:",exc,file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
