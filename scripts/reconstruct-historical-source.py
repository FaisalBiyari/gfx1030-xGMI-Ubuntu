#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Reconstruct a historical source *candidate*, never assert binary correspondence.

Uses pinned Git objects and the verified Ubuntu base. Historical builder,
installer, kernel make targets and package scripts are not executed.
Generated build configuration and packaging outputs remain unqualified.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

import build_inputs as inputs
import build_provenance as provenance

SOURCE_SHA = "209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2"
RELEASES = {
    "v1.0.0": ("dc31e136ac23ab25d94e28eccf7b1d597343b970", "4044", "07", 0),
    "v1.1.0": ("7a90e0e2f5369b71be576312d1bc15ddd0626e41", "4144", "08", 1),
    "v1.2.0": ("7d0a1d7df863e03ed83b9d38e99e55cb1ee0462a", "4145", "08vm01", 2),
    "v1.3.0": ("6dc33255f468fecd5139c96d9d3784fc35aa6149", "4344", "09", 3),
}
UPSTREAM = ("92427ab4", "edfaa81d", "f699bcc8", "66475b5d", "0734cb24",
            "4dd6e1aa", "3fa40d30", "38ec53e1", "8bbe8cec", "9036bd0e")
LOCAL = ("suite/v620-powercap-min-120W.patch", "suite/p2pdma-vm-guest.patch",
         "suite/p2pdma-bare-force.patch")
IFLB = "suite/iflb-xgmi-hive.patch"
LEGACY = "suite/MacPro2019LocalAI-AllInOne-v07.sh"
MAX_PATCH = 512 * 1024


def git_bytes(repo, commit, path):
    raw = subprocess.check_output(["git", "-C", str(repo), "show", commit + ":" + path],
                                  timeout=30)
    inputs.require(len(raw) <= MAX_PATCH, "historical input too large")
    return raw


def stage_patches(repo, tag, directory):
    commit, abi, suffix, level = RELEASES[tag]
    actual = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "refs/tags/" + tag + "^{commit}"],
        text=True, timeout=30).strip()
    inputs.require(actual == commit, "historical tag differs from pinned commit")
    manifest = git_bytes(repo, commit, "patches/SHA256SUMS").decode()
    expected = {IFLB, *("upstream/" + name + ".patch" for name in UPSTREAM), *LOCAL[:level]}
    # The v1.2.0 manifest also covers the historical installer, not a patch.
    covered = expected | ({LEGACY} if level == 2 else set())
    entries = {}
    for line in manifest.splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        inputs.require(m is not None, "malformed historical checksum manifest")
        sha, name = m.groups()
        inputs.require(name in covered and name not in entries, "unexpected historical checksum entry")
        entries[name] = sha
    inputs.require(set(entries) == covered, "historical patch manifest incomplete")
    directory.mkdir(mode=0o700)
    for name, sha in sorted(entries.items()):
        raw = git_bytes(repo, commit, "patches/" + name)
        inputs.require(hashlib.sha256(raw).hexdigest() == sha, "historical patch checksum mismatch")
        if name in expected:
            path = directory/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
    return entries


def apply_patch(source, path, allow_present=False):
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CEILING_DIRECTORIES=str(source.parent), LC_ALL="C")
    cmd = ["git", "-C", str(source), "apply"]
    if allow_present:
        reverse = subprocess.run(cmd+["--reverse", "--check", str(path)], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if reverse.returncode == 0:
            return "ALREADY_PRESENT"
    subprocess.run(cmd+["--check", str(path)], env=env, check=True, timeout=60)
    subprocess.run(cmd+[str(path)], env=env, check=True, timeout=60)
    return "APPLIED"


def edit_file(root, rel, transform):
    path = (root/rel).resolve(strict=True)
    inputs.require(path.is_relative_to(root) and stat.S_ISREG(path.stat().st_mode),
                   "invalid candidate source file")
    before = path.read_text()
    after = transform(before)
    inputs.require(before != after, "expected historical transformation absent")
    path.write_text(after)


def alignment(text):
    old, new = "size += max(r_size, align);", "size += ALIGN(r_size, align);"
    inputs.require(text.count(old) == 1 and new not in text, "historical alignment anchor drift")
    return text.replace(old, new, 1)


def changelog(text, version):
    lines = text.splitlines()
    inputs.require(lines and lines[0].startswith("linux (7.0.0-44.44) "),
                   "historical changelog anchor drift")
    lines[0] = lines[0].replace("(7.0.0-44.44)", "(" + version + ")", 1)
    return "\n".join(lines) + "\n"


def identity(text):
    lines = text.splitlines(True)
    anchors = [i for i, line in enumerate(lines) if 'KBUILD_BUILD_VERSION="$(uploadnum)"' in line]
    inputs.require(len(anchors) == 1 and 'KBUILD_BUILD_USER="builder"' not in text and
                   'KBUILD_BUILD_HOST="localhost"' not in text, "historical identity anchor drift")
    i = anchors[0]
    pad = lines[i][:len(lines[i])-len(lines[i].lstrip())]
    lines[i+1:i+1] = [pad+'KBUILD_BUILD_USER="builder" \\\n',
                      pad+'KBUILD_BUILD_HOST="localhost" \\\n']
    return "".join(lines)


def reconstruct(repo, bundle, work, tag):
    commit, abi, suffix, level = RELEASES[tag]
    lock_path = repo/"build-locks/linux-7.0.0-44.44.json"
    inputs.verify_bundle(inputs.read_lock(lock_path, SOURCE_SHA), bundle)
    work.mkdir(mode=0o700)
    patchdir = work/"tag-patches"
    entries = stage_patches(repo, tag, patchdir)
    source = work/"linux"
    subprocess.run(["dpkg-source", "-x", str(bundle/"linux_7.0.0-44.44.dsc"), str(source)],
                   check=True, timeout=300)
    source = source.resolve(strict=True)
    version = subprocess.check_output(
        ["dpkg-parsechangelog", "-l", str(source/"debian.master/changelog"), "-S", "Version"],
        text=True, timeout=30).strip()
    inputs.require(version == inputs.VERSION, "wrong extracted base version")
    before = provenance.inventory(source)
    applied = {}
    applied[IFLB] = apply_patch(source, patchdir/IFLB)
    for name in UPSTREAM:
        name = "upstream/"+name+".patch"
        applied[name] = apply_patch(source, patchdir/name, allow_present=True)
    edit_file(source, "drivers/pci/setup-bus.c", alignment)
    for name in LOCAL[:level]:
        applied[name] = apply_patch(source, patchdir/name, allow_present=True)
    custom = "7.0.0-"+abi+".44+macpro2019localai+iflbpcidyn"+suffix
    # Intentionally reproduce the historical *master-only* edit, not the
    # corrected modern builder's dual-changelog behavior.
    edit_file(source, "debian.master/changelog", lambda text: changelog(text, custom))
    if level:
        edit_file(source, "debian/rules.d/0-common-vars.mk", identity)
    after = provenance.inventory(source)
    changes = provenance.delta(before, after)
    for filename, record in (("PRISTINE.json", before), ("CANDIDATE.json", after),
                             ("CANDIDATE-DELTA.json", changes)):
        provenance.write_new(work/filename, record)
    report = dict(schema=1, tag=tag, tag_commit=commit, abi=abi,
                  base_source_lock_sha256=SOURCE_SHA, historical_checksums=entries,
                  patch_results=applied, intended_master_version=custom,
                  candidate_tree_sha256=inputs.digest(work/"CANDIDATE.json"),
                  pristine_tree_sha256=inputs.digest(work/"PRISTINE.json"),
                  candidate_delta_sha256=inputs.digest(work/"CANDIDATE-DELTA.json"),
                  changed_paths=len(changes),
                  generated_control="NOT_RECONSTRUCTED",
                  actual_build_config="NOT_RECOVERED",
                  historical_post_build_repack="NOT_RECONSTRUCTED",
                  source_correspondence="UNVERIFIED", hardware_qualification="NOT_TESTED")
    provenance.write_new(work/"CANDIDATE-RECORD.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--tag", choices=sorted(RELEASES), required=True)
    args = parser.parse_args()
    try:
        report = reconstruct(args.repo.resolve(strict=True), args.bundle.resolve(strict=True),
                             args.workspace.resolve(), args.tag)
        print("HISTORICAL_SOURCE_CANDIDATE_BEGIN")
        print(json.dumps(report, sort_keys=True, indent=2))
        print("HISTORICAL_SOURCE_CANDIDATE_END")
        print("HISTORICAL_PATCH_CANDIDATE=RECONSTRUCTED; SOURCE_CORRESPONDENCE=UNVERIFIED")
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print("HISTORICAL_RECONSTRUCTION_FAILURE:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
