#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect actual historical package layouts to qualify verifier assumptions."""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

import package_integrity as verifier

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("historical_assets", HERE/"audit-historical-assets.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def layout(path, abi):
    pkg, _, _ = audit.package_identity(path.name, abi)
    krel = "7.0.0-"+abi+"-generic"
    selected = []
    proc = subprocess.Popen(["dpkg-deb","--fsys-tarfile",str(path)],stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=proc.stdout,mode="r|") as archive:
            for member in archive:
                name = member.name.removeprefix("./")
                audit.require(not name.startswith("/") and ".." not in name.split("/"),"unsafe member")
                if pkg.startswith("linux-lib-rust-"):
                    keep = bool(re.fullmatch(r"(?:usr/)?(?:lib|src)/[a-zA-Z0-9_+./~-]+",name)) and (member.isreg() or member.issym() or member.islnk())
                else:
                    keep = name in {"boot/config-"+krel,"boot/System.map-"+krel,"boot/vmlinuz-"+krel,
                        "usr/src/linux-headers-"+krel+"/include/config/kernel.release",
                        "usr/src/linux-headers-"+krel+"/Module.symvers"} or bool(re.fullmatch(
                            r"(?:usr/)?lib/modules/"+re.escape(krel)+r"/kernel/drivers/gpu/drm/amd/amdgpu/amdgpu\.ko(?:\.(?:zst|xz|gz))?",name))
                if keep:
                    audit.require(len(selected)<1024,"excessive layout record")
                    selected.append(dict(path=name,size=member.size,regular=member.isreg(),symlink=member.issym(),hardlink=member.islnk()))
        while proc.stdout.read(1024*1024):
            pass
        audit.require(proc.wait(timeout=30)==0,"archive decode failed")
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return dict(package=pkg,files=selected)


def main():
    if len(sys.argv)!=3:
        raise SystemExit("usage: inspect-historical-layout.py INVENTORY NEW-WORKSPACE")
    releases=audit.read_inventory(Path(sys.argv[1]))
    root=Path(sys.argv[2])
    root.mkdir(mode=0o700)
    result=[]
    for r in releases:
        tag=r["tag"]
        abi=audit.TAGS[tag]
        directory=root/tag
        directory.mkdir(mode=0o700)
        for a in r["assets"]:
            if not a["name"].endswith(".deb"):
                continue
            if tag!="v1.3.0" and not a["name"].startswith("linux-lib-rust-"):
                continue
            path=audit.download(directory,tag,a)
            report=layout(path,abi)
            if report["package"].startswith("linux-lib-rust-"):
                # Exercise the actual new payload verifier on archived bytes.
                # This does not admit historical packages to the installer.
                verifier.payload(path,report["package"],"7.0.0-"+abi+"-generic")
                report["rust_payload_validation"]="PASS"
                print("ACTUAL_HISTORICAL_RUST_PAYLOAD=PASS",tag,flush=True)
            result.append(dict(tag=tag,**report))
            path.unlink()
    print("HISTORICAL_LAYOUT_BEGIN")
    print(json.dumps(result,sort_keys=True,indent=2))
    print("HISTORICAL_LAYOUT_END")
    print("HISTORICAL_LAYOUT=INSPECTED; BUILD_QUALIFICATION=NOT_TESTED")


if __name__=="__main__":
    main()
