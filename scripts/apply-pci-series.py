#!/usr/bin/env python3
"""Check/apply the ordered PCI patch series in an isolated staging tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def git(tree, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", LC_ALL="C")
    return subprocess.run(["git", "-C", str(tree), *args], env=env,
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

def run(tree, *args):
    result = git(tree, *args)
    if result.returncode:
        raise ValueError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout

def safe_path(root, relative):
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(p in (".", "..", ".git") for p in parts):
        raise ValueError(f"unsafe path: {relative}")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"symlink not allowed: {path}")
    if not path.is_file():
        raise ValueError(f"missing regular file: {path}")
    return path

def load_series(patches):
    sums = {}
    for line in (patches / "SHA256SUMS").read_text().splitlines():
        checksum, path = line.split()
        if path in sums or not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise ValueError("invalid or duplicate checksum entry")
        sums[path] = checksum
    manifest = safe_path(patches, "pci-series.txt")
    if digest(manifest) != sums.get("pci-series.txt"):
        raise ValueError("PCI series manifest checksum missing or incorrect")
    series = []
    seen = set()
    identities = set()
    for line in manifest.read_text().splitlines():
        identity, name = line.split()
        if name in seen or identity in identities:
            raise ValueError(f"duplicate series entry: {name}")
        seen.add(name)
        identities.add(identity)
        p = safe_path(patches, name)
        if digest(p) != sums.get(name):
            raise ValueError(f"checksum missing or incorrect: {name}")
        body = p.read_text()
        if identity == "LOCAL":
            if name != "suite/pci-child-window-align.patch":
                raise ValueError("unexpected local PCI patch")
        elif not re.fullmatch(r"[0-9a-f]{40}", identity) or not body.startswith(f"From {identity} "):
            raise ValueError(f"upstream identity mismatch: {name}")
        paths = re.findall(r"^diff --git a/(\S+) b/(\S+)$", body, re.M)
        if not paths or any(a != b for a, b in paths):
            raise ValueError(f"unsupported patch file layout: {name}")
        series.append((identity, name, p, sorted({a for a, _ in paths})))
    if not series or series[-1][:2] != ("LOCAL", "suite/pci-child-window-align.patch"):
        raise ValueError("missing final local PCI patch")
    return series

def apply_series(source, patches, check=False):
    series = load_series(patches)
    paths = sorted({f for _, _, _, fs in series for f in fs})
    originals = {f: safe_path(source, f) for f in paths}
    before = {f: digest(p) for f, p in originals.items()}
    with tempfile.TemporaryDirectory(prefix="gfx1030-pci-") as tmp:
        stage = Path(tmp)
        run(stage, "init", "-q")
        for f, p in originals.items():
            dest = stage / f
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
        records = []
        for identity, name, patch, touched in series:
            old = {f: digest(stage / f) for f in touched}
            forward = git(stage, "apply", "--check", str(patch))
            reverse = git(stage, "apply", "--reverse", "--check", str(patch))
            if (forward.returncode == 0) == (reverse.returncode == 0):
                raise ValueError(f"{name}: ambiguous or incompatible source; use fresh pinned source\n"
                                 f"forward: {forward.stderr}\nreverse: {reverse.stderr}")
            if forward.returncode == 0:
                run(stage, "apply", str(patch))
                run(stage, "apply", "--reverse", "--check", str(patch))
                if any(digest(stage / f) == old[f] for f in touched):
                    raise ValueError(f"{name}: a declared file did not change")
                status = "APPLIED"
            else:
                status = "ALREADY_PRESENT"
            records.append({"identity": identity, "patch": name, "status": status,
                            "sha256": digest(patch)})
            print(f"{status} {name}", flush=True)
        after = {f: digest(stage / f) for f in paths}
        if any(digest(p) != before[f] for f, p in originals.items()):
            raise ValueError("source changed during PCI staging")
        if not check:
            for f, p in originals.items():
                if after[f] != before[f]:
                    shutil.copy2(stage / f, p)
            if any(digest(p) != after[f] for f, p in originals.items()):
                raise ValueError("copy-back verification failed; discard build workspace")
        return {"mode": "check" if check else "apply", "patches": records,
                "manifest_sha256": digest(patches / "pci-series.txt"),
                "before": before, "after": after}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--patch-dir", type=Path, required=True)
    parser.add_argument("--check", action="store_true", help="stage and validate without writing source")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        result = apply_series(args.source.resolve(), args.patch_dir.resolve(), args.check)
        if args.report:
            args.report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"PCI_SERIES=FAIL: {exc}\n")
    print("PCI_SERIES=PASS")

if __name__ == "__main__":
    main()
