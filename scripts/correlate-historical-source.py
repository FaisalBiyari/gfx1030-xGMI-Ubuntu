#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compare historical distributed headers/configurations with reconstructed source.

No extraction, package installation, or execution of historical code.
The report is evidence of overlap only, not a source-correspondence verdict.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tarfile

import build_inputs as inputs
import build_provenance as provenance

HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE/filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load("historical_assets", "audit-historical-assets.py")
reconstruct = load("historical_source", "reconstruct-historical-source.py")
MAX_SMALL = 4 * 1024**2


def digest_member(archive, member):
    h = hashlib.sha256()
    n = 0
    with archive.extractfile(member) as stream:
        while chunk := stream.read(audit.BLOCK):
            n += len(chunk)
            inputs.require(n <= member.size, "oversized member")
            h.update(chunk)
    inputs.require(n == member.size, "truncated member")
    return h.hexdigest()


def compare_archive(path, candidate, abi):
    base = "7.0.0-" + abi
    prefix = "usr/src/linux-headers-" + base + "/"
    generic = prefix.removesuffix("/") + "-generic/.config"
    boot = "boot/config-" + base + "-generic"
    package, _, _ = audit.package_identity(path.name, abi)
    result = dict(package=package, matched_source_files=0, different_source_files=0,
                  unmatched_header_files=0, changed_source_matches=[],
                  changed_source_differences=[], difference_examples=[],
                  configs={}, notices=[])
    seen = set()
    size = 0
    child = subprocess.Popen(["dpkg-deb","--fsys-tarfile",str(path)],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        with tarfile.open(fileobj=child.stdout, mode="r|") as archive:
            for member in archive:
                p = PurePosixPath(member.name)
                name = str(p)
                inputs.require(not p.is_absolute() and ".." not in p.parts and
                               len(name)<=4096 and name not in seen and
                               len(seen)<audit.MAX_MEMBERS, "unsafe payload inventory")
                seen.add(name)
                size += member.size
                inputs.require(0<=member.size<=audit.MAX_UNPACKED and
                               size<=audit.MAX_UNPACKED, "oversized payload")
                if not member.isreg():
                    continue
                relative = name.removeprefix(prefix) if name.startswith(prefix) else None
                entry = candidate.get(relative) if relative else None
                is_config = name in (generic, boot)
                is_notice = p.name.lower() in audit.SOURCE_MARKERS
                if relative is not None and entry is None:
                    result["unmatched_header_files"] += 1
                if entry is None and not is_config and not is_notice:
                    continue
                if is_config or is_notice:
                    inputs.require(member.size <= MAX_SMALL, "oversized notice/config")
                digest = digest_member(archive, member)
                if is_config:
                    result["configs"]["generic_headers" if name==generic else "boot"] = {
                        "size":member.size,"sha256":digest}
                if is_notice:
                    # Do not print unreviewed notice text or arbitrary archive paths.
                    result["notices"].append(dict(size=member.size,sha256=digest,
                                                   kind=p.name.lower()))
                    inputs.require(len(result["notices"])<=512,"too many notice files")
                if entry is not None:
                    same = (entry["type"]=="file" and member.size==entry["size"]
                            and digest==entry["sha256"])
                    result["matched_source_files" if same else "different_source_files"] += 1
                    if not same and len(result["difference_examples"])<30:
                        result["difference_examples"].append(relative)
                    if entry.get("changed"):
                        result["changed_source_matches" if same else
                               "changed_source_differences"].append(relative)
        while child.stdout.read(audit.BLOCK):
            pass
        inputs.require(child.wait()==0,"payload decoder failed")
    finally:
        child.stdout.close()
        if child.poll() is None:
            child.kill()
            child.wait()
    return result


def correlate(repo, bundle, work, tag):
    record = reconstruct.reconstruct(repo,bundle,work,tag)
    candidate = provenance.read_inventory(work/"CANDIDATE.json")
    delta = provenance.read_inventory(work/"CANDIDATE-DELTA.json")
    for name in delta:
        if name in candidate:
            candidate[name]["changed"] = True
    releases = audit.read_inventory(repo/"release-audit/historical-assets.json")
    release = next(r for r in releases if r["tag"]==tag)
    abi = record["abi"]
    packages = []
    downloaded = work/"packages"
    downloaded.mkdir(mode=0o700)
    for asset in release["assets"]:
        name = asset["name"]
        if not name.endswith(".deb"):
            continue
        pkg, _, _ = audit.package_identity(name,abi)
        if not pkg.startswith(("linux-headers-","linux-modules-")):
            continue
        path = audit.download(downloaded,tag,asset)
        packages.append(compare_archive(path,candidate,abi))
        path.unlink()
    inputs.require(len(packages)==3,"expected two header and one modules archive")
    configs = {k:v for p in packages for k,v in p["configs"].items()}
    inputs.require(set(configs)=={"generic_headers","boot"},
                   "missing configuration overlap")
    return dict(schema=1,tag=tag,tag_commit=record["tag_commit"],abi=abi,
                candidate_tree_sha256=record["candidate_tree_sha256"],
                candidate_delta_sha256=record["candidate_delta_sha256"],
                packages=packages,config_comparison="MATCH" if
                configs["generic_headers"]==configs["boot"] else "DIFFERENT",
                source_correspondence="UNVERIFIED",notice_review="HASH_INVENTORY_ONLY")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--bundle",type=Path,required=True)
    parser.add_argument("--workspace",type=Path,required=True)
    parser.add_argument("--tag",choices=sorted(reconstruct.RELEASES),required=True)
    args=parser.parse_args()
    try:
        report=correlate(args.repo.resolve(strict=True),args.bundle.resolve(strict=True),
                         args.workspace.resolve(),args.tag)
        print("HISTORICAL_CORRELATION_BEGIN")
        print(json.dumps(report,sort_keys=True,indent=2))
        print("HISTORICAL_CORRELATION_END")
        print("HISTORICAL_CORRELATION=INSPECTED; SOURCE_CORRESPONDENCE=UNVERIFIED")
        return 0
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError,tarfile.TarError) as exc:
        print("HISTORICAL_CORRELATION_FAILURE:",type(exc).__name__,file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
