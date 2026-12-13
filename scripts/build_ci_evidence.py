#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Minimal public CI evidence from locally rehashed, validated kernel bundles."""
import argparse
import json
from pathlib import Path
import re
import stat
import sys
import subprocess

import build_inputs as inputs
import build_provenance as provenance
import package_integrity as packages

FIELDS = ("abi", "repo_commit", "source_lock_sha256", "dependency_lock_sha256",
          "pristine_source_tree_sha256", "prepared_source_tree_sha256",
          "source_delta_sha256", "toolchain_sha256", "source_date_epoch", "jobs")
LOCKS = {"source_lock_sha256": "linux-7.0.0-44.44.json",
         "dependency_lock_sha256": "resolute-amd64-dependencies.json",
         "archive_lock_sha256": "resolute-amd64-archives.json"}
MAX_EVIDENCE = 16384


def validate(record, root, commit, variant):
    inputs.require(isinstance(record, dict) and set(record) == set(FIELDS) |
                   {"schema", "variant", "archive_lock_sha256", "packages"},
                   "invalid public evidence fields")
    inputs.require(type(record["schema"]) is int and record["schema"] == 1 and
                   variant in ("a", "b") and record["variant"] == variant and
                   re.fullmatch(r"[0-9a-f]{40}", commit) and record["repo_commit"] == commit,
                   "incorrect build identity")
    inputs.require(record["abi"] == "4345" and type(record["jobs"]) is int and
                   record["jobs"] == 4 and type(record["source_date_epoch"]) is int and
                   record["source_date_epoch"] == 1793928211, "incorrect canonical build parameters")
    for key in (k for k in record if k.endswith("_sha256")):
        inputs.require(isinstance(record[key], str) and inputs.SHA.fullmatch(record[key]),
                       "invalid digest: " + key)
    for key, name in LOCKS.items():
        inputs.require(record[key] == inputs.digest(root / "build-locks" / name),
                       "unapproved input lock: " + key)
    expected = packages.bundle_spec(record["abi"])[2]
    entries = record["packages"]
    inputs.require(isinstance(entries, dict) and set(entries) == set(expected),
                   "incorrect package evidence set")
    for name, entry in entries.items():
        inputs.require(isinstance(entry, dict) and set(entry) == {"sha256", "size"} and
                       type(entry["size"]) is int and 0 < entry["size"] <= packages.MAX_DEB and
                       isinstance(entry["sha256"], str) and inputs.SHA.fullmatch(entry["sha256"]),
                       "invalid package evidence: " + name)
    return record


def make_evidence(out, root, commit, variant):
    verified = provenance.verify(out)  # rehash actual files and check metadata/payloads here
    artifact = verified["artifacts"].get("DEPENDENCY-ARCHIVES.json")
    inputs.require(artifact is not None, "archive-bound build required")
    record = {key: verified[key] for key in FIELDS}
    record.update(schema=1, variant=variant, archive_lock_sha256=artifact["sha256"],
                  packages={k: v for k, v in verified["artifacts"].items() if k.endswith(".deb")})
    return validate(record, root, commit, variant)


def read_evidence(path):
    st = path.lstat()
    inputs.require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= MAX_EVIDENCE,
                   "invalid evidence file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_EVIDENCE + 1)
    inputs.require(len(raw) <= MAX_EVIDENCE, "evidence too large")
    return json.loads(raw, object_pairs_hook=inputs.unique)


def compare(first, second, root, commit):
    a = validate(first, root, commit, "a")
    b = validate(second, root, commit, "b")
    for key in FIELDS + ("archive_lock_sha256",):
        inputs.require(a[key] == b[key], "paired inputs differ: " + key)
    inputs.require(a["packages"] == b["packages"], "paired package hashes or sizes differ")
    return dict(status="MATCH", evidence="INDEPENDENT_RUNNER_LOCAL_REHASH",
                cross_runner_raw_archive_rehash="NOT_PERFORMED",
                provenance_authenticity="UNVERIFIED", hardware_qualification="NOT_TESTED",
                packages=a["packages"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--commit", required=True)
    sub = p.add_subparsers(dest="action", required=True)
    q = sub.add_parser("record")
    q.add_argument("--out", type=Path, required=True)
    q.add_argument("--variant", choices=("a", "b"), required=True)
    q.add_argument("--output", type=Path, required=True)
    q = sub.add_parser("compare")
    q.add_argument("first", type=Path)
    q.add_argument("second", type=Path)
    a = p.parse_args()
    try:
        if a.action == "record":
            provenance.write_new(a.output, make_evidence(a.out, a.root, a.commit, a.variant))
        else:
            inputs.require(a.first.resolve() != a.second.resolve(), "distinct evidence files required")
            print(json.dumps(compare(read_evidence(a.first), read_evidence(a.second), a.root, a.commit), indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print("CI_BUILD_EVIDENCE_FAILURE:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
