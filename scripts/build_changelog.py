#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Synchronize Ubuntu's master and dpkg-facing changelog before packaging."""
import argparse
from pathlib import Path
import stat
import subprocess
import sys

import build_inputs as inputs
import package_integrity as packages

CHANGELOGS = ("debian.master/changelog", "debian/changelog")


def identity(path):
    def field(name):
        return subprocess.check_output(
            ["dpkg-parsechangelog", "-l", str(path), "-S", name],
            text=True, timeout=30).strip()
    return field("Source"), field("Version"), field("Timestamp")


def locations(root):
    root = root.resolve(strict=True)
    resolved = []
    for rel in CHANGELOGS:
        path = (root / rel).resolve(strict=True)
        inputs.require(path.is_relative_to(root) and stat.S_ISREG(path.stat().st_mode),
                       "unexpected changelog location: " + rel)
        resolved.append(path)
    return list(dict.fromkeys(resolved))


def verify(root, abi):
    version = packages.bundle_spec(abi)[1]
    records = [identity(path) for path in locations(root)]
    inputs.require(all(source == inputs.SOURCE and actual == version
                       for source, actual, epoch in records),
                   "master/dpkg changelog version mismatch")
    inputs.require(len({epoch for _, _, epoch in records}) == 1 and
                   records[0][2].isdecimal() and int(records[0][2]) > 0,
                   "master/dpkg changelog timestamp mismatch")
    return records[0][2]


def apply(root, abi):
    version = packages.bundle_spec(abi)[1]
    paths = locations(root)
    records = [identity(path) for path in paths]
    inputs.require(all(source == inputs.SOURCE and actual == inputs.VERSION
                       for source, actual, epoch in records),
                   "changelogs must originate from the exact fresh source version")
    inputs.require(len({epoch for _, _, epoch in records}) == 1 and
                   records[0][2].isdecimal() and int(records[0][2]) > 0,
                   "source changelog timestamp mismatch")
    old = f"{inputs.SOURCE} ({inputs.VERSION}) ".encode()
    new = f"{inputs.SOURCE} ({version}) ".encode()
    staged = []
    for path in paths:
        raw = path.read_bytes()
        inputs.require(raw.startswith(old), "unexpected changelog header: " + path.name)
        staged.append((path, new + raw[len(old):]))
    # Preserve all original bytes except the version field of the first entry.
    # Shared paths (symlinks to the master) are updated only once.
    for path, raw in staged:
        path.write_bytes(raw)
    inputs.require(verify(root, abi) == records[0][2], "source changelog epoch changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("apply", "verify"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--abi", required=True)
    args = parser.parse_args()
    try:
        if args.action == "apply":
            apply(args.source, args.abi)
        epoch = verify(args.source, args.abi)
        print("PACKAGING_CHANGELOGS=VERIFIED SOURCE_DATE_EPOCH=" + epoch)
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("PACKAGING_CHANGELOG_FAILURE:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
