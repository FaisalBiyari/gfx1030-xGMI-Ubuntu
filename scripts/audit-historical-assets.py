#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only audit of the pinned historical public release assets.

This verifies bytes and inventories package metadata, not license compliance.
No package is installed, extracted to the filesystem, imported or executed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

REPO = "FaisalBiyari/gfx1030-xGMI-Ubuntu"
TAGS = {"v1.0.0": "4044", "v1.1.0": "4144", "v1.2.0": "4145", "v1.3.0": "4344"}
HOSTS = {"github.com", "release-assets.githubusercontent.com",
         "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
SHA = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.+_~-]{0,255}")
MAX_DEB = 512 * 1024**2
MAX_UNPACKED = 16 * 1024**3
MAX_MEMBERS = 500000
BLOCK = 1024**2
SOURCE_MARKERS = {"copying", "copyright", "license", "license.txt", "licence",
                  "notice", "notice.txt", "copying.txt"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def package_identity(name, abi):
    parts = name.removesuffix(".deb").split("_")
    require(len(parts) == 3 and name.endswith(".deb"), "unexpected Debian filename")
    pkg, version, arch = parts
    krel = "7.0.0-" + abi
    packages = {
        "linux-headers-" + krel: "all",
        "linux-headers-" + krel + "-generic": "amd64",
        "linux-image-unsigned-" + krel + "-generic": "amd64",
        "linux-modules-" + krel + "-generic": "amd64",
        "linux-lib-rust-" + krel + "-generic": "amd64",
    }
    if abi == "4044":
        packages["linux-buildinfo-" + krel + "-generic"] = "amd64"
    expected_version = ("7.0.0-4044.44+macpro2019localai+iflbpcidyn07"
                        if abi == "4044" else "7.0.0-44.44")
    require(pkg in packages and arch == packages[pkg] and version == expected_version,
            "unexpected historical package identity")
    return pkg, version, arch


def read_inventory(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
            "invalid inventory file")
    with path.open() as stream:
        record = json.load(stream, object_pairs_hook=unique)
    require(type(record["schema"]) is int and record["schema"] == 1 and
            record["repository"] == REPO, "wrong inventory identity")
    releases = record["releases"]
    require(isinstance(releases, list) and len(releases) == len(TAGS) and
            {r["tag"] for r in releases} == set(TAGS), "wrong historical tags")
    ids = set()
    names_total = 0
    for r in releases:
        require(re.fullmatch(r"[0-9a-f]{40}", r["tag_commit"]) and
                type(r["release_id"]) is int and r["release_id"] > 0 and
                r["source_status"] == "UNVERIFIED_CORRESPONDENCE", "invalid release record")
        names = set()
        packages = set()
        manifests = 0
        for a in r["assets"]:
            name = a["name"]
            require(isinstance(name, str) and NAME.fullmatch(name) and
                    name not in names and type(a["id"]) is int and a["id"] > 0 and
                    a["id"] not in ids and type(a["size"]) is int and
                    0 < a["size"] <= MAX_DEB and isinstance(a["github_reported_sha256"], str) and
                    SHA.fullmatch(a["github_reported_sha256"]), "invalid asset record")
            if name.endswith(".deb"):
                pkg, _, _ = package_identity(name, TAGS[r["tag"]])
                require(pkg not in packages, "duplicate package identity")
                packages.add(pkg)
            else:
                require(name in {"MANIFEST.txt", "RELEASE-NOTES.md", "all-patches-vs-pristine.diff",
                                 "SHA256SUMS", "SHA256SUMS.txt"} and a["size"] <= 1024**2,
                        "unexpected nonpackage asset")
                manifests += int(name.startswith("SHA256SUMS"))
            names.add(name)
            ids.add(a["id"])
        require(len(packages) == (6 if r["tag"] == "v1.0.0" else 5) and manifests == 1,
                "incomplete historical bundle")
        names_total += len(names)
    require(names_total == 29, "unexpected historical asset count")
    return releases


def safe_url(url):
    p = urlsplit(url)
    require(p.scheme == "https" and p.hostname in HOSTS and p.port in (None, 443)
            and p.username is None and p.password is None, "unexpected download origin")
    return url


class Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, safe_url(newurl))


def verify_bytes(path, asset):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_size == asset["size"], "asset size mismatch")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(BLOCK):
            h.update(chunk)
    require(h.hexdigest() == asset["github_reported_sha256"], "asset SHA-256 mismatch")


def download(directory, tag, asset):
    path = directory / asset["name"]
    url = safe_url("https://github.com/" + REPO + "/releases/download/" +
                   quote(tag, safe="") + "/" + quote(asset["name"], safe=""))
    count = 0
    with build_opener(Redirects()).open(url, timeout=90) as response, path.open("xb") as out:
        safe_url(response.geturl())
        while chunk := response.read(BLOCK):
            count += len(chunk)
            require(count <= asset["size"], "oversized download")
            out.write(chunk)
    verify_bytes(path, asset)
    return path


def read_members(path, option):
    require(option in ("--ctrl-tarfile", "--fsys-tarfile"), "unexpected section")
    child = subprocess.Popen(["dpkg-deb", option, str(path)], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
    result = dict(members=0, regular_notice_files=0, linked_notice_files=0,
                  config_files=0, buildinfo_files=0, maintainer_scripts=0)
    names = set()
    unpacked = 0
    try:
        with tarfile.open(fileobj=child.stdout, mode="r|") as archive:
            for member in archive:
                name = PurePosixPath(member.name)
                require(not name.is_absolute() and ".." not in name.parts and
                        len(member.name) <= 4096 and str(name) not in names and
                        result["members"] < MAX_MEMBERS, "unsafe or excessive tar inventory")
                names.add(str(name))
                result["members"] += 1
                require(0 <= member.size <= MAX_UNPACKED, "invalid member size")
                unpacked += member.size
                require(unpacked <= MAX_UNPACKED, "excessive payload size")
                base = name.name.lower()
                notice = base in SOURCE_MARKERS or base.startswith(("copyright.", "copying.", "license."))
                if notice and member.isreg():
                    result["regular_notice_files"] += 1
                elif notice and (member.issym() or member.islnk()):
                    result["linked_notice_files"] += 1
                if member.isreg():
                    result["config_files"] += int(base == ".config" or
                                                  (str(name).startswith("boot/config-")))
                    result["buildinfo_files"] += int("buildinfo" in name.parts or
                                                     base.endswith(".buildinfo"))
                    result["maintainer_scripts"] += int(option == "--ctrl-tarfile" and
                                                        base in {"preinst", "postinst", "prerm", "postrm", "config"})
        while child.stdout.read(BLOCK):
            pass
        require(child.wait() == 0, "Debian archive decode failed")
    finally:
        child.stdout.close()
        if child.poll() is None:
            child.kill()
            child.wait()
    require(result["members"] > 0, "empty tar inventory")
    return result


def inspect_package(path, abi):
    expected = package_identity(path.name, abi)
    for field, value in zip(("Package", "Version", "Architecture"), expected):
        actual = subprocess.check_output(["dpkg-deb", "-f", str(path), field],
                                         text=True, stderr=subprocess.DEVNULL, timeout=30).strip()
        require(actual == value, "Debian control identity mismatch: " + field)
    return dict(package=expected[0], version=expected[1], architecture=expected[2],
                control=read_members(path, "--ctrl-tarfile"),
                payload=read_members(path, "--fsys-tarfile"),
                license_compliance="UNVERIFIED")


def check_manifest(path, assets):
    expected = {a["name"]: a["github_reported_sha256"] for a in assets}
    debs = {n for n in expected if n.endswith(".deb")}
    found = {}
    mismatch_details = []
    unknown = malformed = mismatches = duplicates = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](?:\./)?([a-zA-Z0-9][a-zA-Z0-9.+_~-]{0,255})", line)
        if not match:
            malformed += 1
            continue
        sha, name = match.groups()
        if name in found:
            duplicates += 1
        found[name] = sha
        if name not in expected:
            unknown += 1
        elif sha != expected[name]:
            mismatches += 1
            mismatch_details.append(dict(name=name, published_sha256=sha,
                                         verified_sha256=expected[name]))
    covered = len({name for name in debs if found.get(name) == expected[name]})
    return dict(covered_debs=covered, expected_debs=len(debs),
                unknown_entries=unknown, malformed_entries=malformed,
                mismatched_entries=mismatches, duplicate_entries=duplicates,
                mismatch_details=mismatch_details,
                status="MATCH" if covered == len(debs) and
                not (unknown or malformed or mismatches or duplicates) else "REVIEW_REQUIRED")


def audit(releases, root):
    report = []
    for r in releases:
        tag = r["tag"]
        directory = root / tag
        directory.mkdir(mode=0o700)
        assets = r["assets"]
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda asset: download(directory, tag, asset), assets))
        packages = [inspect_package(directory / a["name"], TAGS[tag])
                    for a in assets if a["name"].endswith(".deb")]
        manifest = next(a["name"] for a in assets if a["name"].startswith("SHA256SUMS"))
        report.append(dict(tag=tag, tag_commit=r["tag_commit"], verified_assets=len(assets),
                           verified_bytes=sum(a["size"] for a in assets),
                           manifest=check_manifest(directory / manifest, assets),
                           packages=packages, source_correspondence="UNVERIFIED"))
        print("HISTORICAL_ASSETS_VERIFIED", tag, len(assets), flush=True)
    return dict(schema=1, releases=report, corresponding_source="UNVERIFIED",
                notice_review="INVENTORY_ONLY", hardware_qualification="NOT_TESTED")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    try:
        releases = read_inventory(args.inventory)
        args.workspace.mkdir(mode=0o700)
        report = audit(releases, args.workspace)
        # Only bounded known names, numeric counts and fixed statuses are logged.
        print("HISTORICAL_AUDIT_BEGIN")
        print(json.dumps(report, sort_keys=True, indent=2))
        print("HISTORICAL_AUDIT_END")
        print("HISTORICAL_ASSET_BYTES_AND_PACKAGE_IDENTITIES=VERIFIED; SOURCE_CORRESPONDENCE=UNVERIFIED")
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, tarfile.TarError) as exc:
        # Do not print download URLs, unexpected package metadata or raw payloads.
        print("HISTORICAL_ASSET_AUDIT_FAILURE:", type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
