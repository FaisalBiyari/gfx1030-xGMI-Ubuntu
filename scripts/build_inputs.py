#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Strict offline build inputs. Acquisition and approval are separate."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys

SOURCE = "linux"
VERSION = "7.0.0-44.44"
SNAPSHOT = re.compile(r"[0-9]{8}T[0-9]{6}Z")
SHA = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"linux_[a-zA-Z0-9.+~_-]+\.(?:dsc|tar\.(?:gz|xz|bz2|zst)|diff\.gz)")
PKG = re.compile(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?")
MAX_LOCK = 4 * 1024 * 1024


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(items):
    out = {}
    for k, v in items:
        require(k not in out, "duplicate JSON key: " + k)
        out[k] = v
    return out


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def canonical(data):
    return (json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def read_lock(path, expected):
    require(isinstance(expected, str) and SHA.fullmatch(expected), "invalid approved lock digest")
    require(stat.S_ISREG(path.lstat().st_mode), "lock must be a regular nonsymlink file")
    with path.open("rb") as f:
        raw = f.read(MAX_LOCK + 1)
    require(len(raw) <= MAX_LOCK and hashlib.sha256(raw).hexdigest() == expected,
            "lock digest mismatch or excessive size")
    return json.loads(raw, object_pairs_hook=unique)


def source_record(text, snapshot):
    """Convert an exact record from an authenticated APT Sources index."""
    require(SNAPSHOT.fullmatch(snapshot), "invalid archive snapshot")
    candidates = []
    for stanza in re.split(r"\n\s*\n", text.strip()):
        fields = {}
        field = None
        for line in stanza.splitlines():
            if line.startswith((" ", "\t")):
                require(field is not None, "invalid continuation")
                fields[field] += "\n" + line.strip()
            else:
                field, sep, value = line.partition(":")
                require(sep and field not in fields, "invalid or duplicate Sources field")
                fields[field] = value.strip()
        if fields.get("Package") != SOURCE or fields.get("Version") != VERSION:
            continue
        require(fields.get("Directory") == "pool/main/l/linux", "unexpected source directory")
        files = {}
        for line in fields.get("Checksums-Sha256", "").strip().splitlines():
            sha, size, name = line.split()
            require(name not in files and size.isdecimal(), "invalid source checksum entry")
            files[name] = dict(sha256=sha, size=int(size))
        candidate = dict(schema=1, source=SOURCE, version=VERSION, snapshot=snapshot,
                         directory=fields["Directory"], files=files)
        validate_source(candidate)
        candidates.append(candidate)
    require(candidates and all(c == candidates[0] for c in candidates), "missing or conflicting exact source record")
    return candidates[0]


def validate_source(lock):
    require(isinstance(lock, dict) and set(lock) == {"schema", "source", "version", "snapshot", "directory", "files"},
            "invalid source lock fields")
    require(type(lock["schema"]) is int and lock["schema"] == 1 and lock["source"] == SOURCE and
            lock["version"] == VERSION and isinstance(lock["snapshot"], str) and SNAPSHOT.fullmatch(lock["snapshot"]) and
            lock["directory"] == "pool/main/l/linux", "unexpected source lock identity")
    files = lock["files"]
    require(isinstance(files, dict) and 2 <= len(files) <= 8 and
            [x for x in files if x.endswith(".dsc")] == [f"linux_{VERSION}.dsc"],
            "invalid source file set")
    for name, entry in files.items():
        require(NAME.fullmatch(name) and isinstance(entry, dict) and set(entry) == {"sha256", "size"} and
                isinstance(entry["sha256"], str) and SHA.fullmatch(entry["sha256"]) and
                type(entry["size"]) is int and 0 < entry["size"] <= 2 * 1024**3,
                "invalid source archive metadata")


def verify_bundle(lock, bundle):
    validate_source(lock)
    require(bundle.is_dir() and not bundle.is_symlink(), "source bundle must be a real directory")
    require({p.name for p in bundle.iterdir()} == set(lock["files"]), "unexpected or missing source archive")
    for name, entry in sorted(lock["files"].items()):
        p = bundle / name
        info = p.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_size == entry["size"] and
                digest(p) == entry["sha256"], "source archive mismatch: " + name)


def installed_packages():
    fmt = "-f=$" + "{binary:Package}\\t$" + "{Version}\\t$" + "{db:Status-Status}\\n"
    raw = subprocess.check_output(["dpkg-query", "-W", fmt], text=True)
    result = {}
    for line in raw.splitlines():
        name, version, status = line.split("\t")
        if status == "installed":
            require(PKG.fullmatch(name) and name not in result and version, "invalid installed package identity")
            result[name] = version
        elif status not in ("config-files", "not-installed"):
            raise ValueError("unfinished dpkg transaction: " + name)
    require(result, "empty dpkg inventory")
    return result


def dependency_lock():
    return dict(schema=1, architecture="amd64", codename="resolute", packages=installed_packages())


def verify_dependencies(lock):
    require(isinstance(lock, dict) and set(lock) == {"schema", "architecture", "codename", "packages"} and
            type(lock["schema"]) is int and lock["schema"] == 1 and lock["architecture"] == "amd64" and
            lock["codename"] == "resolute" and isinstance(lock["packages"], dict) and lock["packages"],
            "invalid dependency lock")
    packages = lock["packages"]
    require(all(PKG.fullmatch(k) and isinstance(v, str) and 0 < len(v) <= 256 and
                not any(ch.isspace() for ch in v) for k,v in packages.items()), "invalid dependency entry")
    observed = installed_packages()
    missing = sorted(set(packages)-set(observed))
    extra = sorted(set(observed)-set(packages))
    drift = sorted(k for k in set(packages)&set(observed) if packages[k] != observed[k])
    require(not (missing or extra or drift),
            f"dependency inventory mismatch: missing={missing[:20]} extra={extra[:20]} changed={drift[:20]}")


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("source-record")
    p.add_argument("--snapshot",required=True)
    p.add_argument("--record",required=True,type=Path)
    p=sub.add_parser("verify-source")
    p.add_argument("--lock",required=True,type=Path)
    p.add_argument("--sha256",required=True)
    p.add_argument("--bundle",required=True,type=Path)
    sub.add_parser("dependency-record")
    p=sub.add_parser("verify-dependencies")
    p.add_argument("--lock",required=True,type=Path)
    p.add_argument("--sha256",required=True)
    args=parser.parse_args(argv)
    try:
        if args.action=="source-record":
            sys.stdout.buffer.write(canonical(source_record(args.record.read_text(),args.snapshot)))
        elif args.action=="verify-source":
            verify_bundle(read_lock(args.lock,args.sha256),args.bundle)
            print("SOURCE_ARCHIVES=VERIFIED")
        elif args.action=="dependency-record":
            sys.stdout.buffer.write(canonical(dependency_lock()))
        else:
            verify_dependencies(read_lock(args.lock,args.sha256))
            print("DEPENDENCY_INVENTORY=VERIFIED")
        return 0
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as exc:
        print("BUILD_INPUT_FAILURE:",exc,file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
