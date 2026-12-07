#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run explicit, bounded HIP peer-memory cases; never infer physical routing."""
import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import platform
import re
import selectors
import signal
import stat
import subprocess
import sys
import time

BDF = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")
IDENTITY = re.compile(r"1002:[0-9a-f]{4}:[0-9a-f]{4}:[0-9a-f]{4}")
RELEASE = re.compile(r"7\.0\.0-(4[0-9]{3})-generic")
PEER_MODES = ("sm-write", "sm-read", "copy", "copy-nosdma")
MODES = PEER_MODES + ("staged",)
MAX_OUTPUT = 65536
MAX_CASES = 4096
ENV_KEYS = ("HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES",
            "GPU_DEVICE_ORDINAL", "HSA_OVERRIDE_GFX_VERSION", "HSA_ENABLE_SDMA",
            "HSA_ENABLE_PEER_SDMA", "HSA_FORCE_FINE_GRAIN_PCIE", "HSA_XNACK",
            "HIP_LAUNCH_BLOCKING", "AMD_SERIALIZE_KERNEL", "AMD_SERIALIZE_COPY")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def decode(data):
    return json.loads(data, object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid number: " + value)))


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def read_json(path):
    require(path.is_file() and 0 < path.stat().st_size <= MAX_OUTPUT, "invalid plan file")
    data = path.read_bytes()
    require(len(data) <= MAX_OUTPUT, "plan too large")
    return decode(data)


def validate_plan(plan):
    require(isinstance(plan, dict) and set(plan) ==
            {"schema", "release", "gpus", "directed_pairs", "sizes_bytes", "iterations",
             "sustained_iterations", "bidirectional", "case_timeout_seconds"},
            "invalid plan fields")
    require(type(plan["schema"]) is int and plan["schema"] == 1, "invalid schema")
    match = RELEASE.fullmatch(plan["release"]) if isinstance(plan["release"], str) else None
    require(match and int(match[1]) >= 4345, "expected development kernel release")
    gpus = plan["gpus"]
    require(isinstance(gpus, dict) and 2 <= len(gpus) <= 16, "require 2–16 approved GPUs")
    require(all(BDF.fullmatch(k) and isinstance(v, str) and IDENTITY.fullmatch(v)
                for k, v in gpus.items()), "invalid PCI identity")
    pairs = plan["directed_pairs"]
    require(isinstance(pairs, list) and len(pairs) == len(gpus) * (len(gpus) - 1),
            "every directed pair must be explicitly classified")
    seen = {}
    for pair in pairs:
        require(isinstance(pair, dict) and set(pair) == {"src", "dst", "expect", "reason"},
                "invalid directed pair fields")
        a, b = pair["src"], pair["dst"]
        require(isinstance(a, str) and isinstance(b, str) and a in gpus and b in gpus and a != b,
                "invalid pair endpoints")
        require((a, b) not in seen, "duplicate directed pair")
        require(pair["expect"] in ("test", "skip"), "invalid pair expectation")
        reason = pair["reason"]
        require(isinstance(reason, str) and len(reason.strip()) <= 256 and
                (pair["expect"] == "test" or reason.strip()), "skips require a reason")
        seen[a, b] = pair["expect"]
    require("test" in seen.values(), "at least one directed peer test required")
    sizes = plan["sizes_bytes"]
    require(isinstance(sizes, list) and 2 <= len(sizes) <= 8 and
            all(integer(x, 4, 64 * 1024**2) and x % 4 == 0 for x in sizes),
            "require 2–8 distinct word-aligned sizes, 4 bytes to 64 MiB")
    require(len(set(sizes)) == len(sizes) and min(sizes) <= 4096 and max(sizes) >= 1024**2,
            "require distinct small and large transfers")
    require(integer(plan["iterations"], 2, 128), "invalid iteration count")
    require(integer(plan["sustained_iterations"], 16, 128) and
            plan["sustained_iterations"] > plan["iterations"], "invalid sustained iterations")
    require(type(plan["bidirectional"]) is bool, "invalid bidirectional flag")
    require(integer(plan["case_timeout_seconds"], 10, 1800), "invalid case timeout")
    return seen


def make_cases(plan):
    pairs = validate_plan(plan)
    cases = []
    def add(a, b, mode, size, iterations, direction):
        cases.append(dict(src=a, dst=b, mode=mode, words=size // 4,
                          iterations=iterations, direction=direction))
    for (a, b), expected in sorted(pairs.items()):
        if expected == "skip":
            continue
        for size in sorted(plan["sizes_bytes"]):
            for mode in MODES:
                add(a, b, mode, size, plan["iterations"], "uni")
        for mode in PEER_MODES:
            add(a, b, mode, max(plan["sizes_bytes"]), plan["sustained_iterations"], "uni")
    if plan["bidirectional"]:
        for a, b in itertools.combinations(sorted(plan["gpus"]), 2):
            if pairs[a, b] == pairs[b, a] == "test":
                for mode in PEER_MODES:
                    add(a, b, mode, max(plan["sizes_bytes"]), plan["sustained_iterations"], "bi")
    require(len(cases) <= MAX_CASES, "case count exceeds bound; use a smaller approved inventory or size set")
    return cases


def pci_inventory(root=Path("/sys/bus/pci/devices")):
    result = {}
    for p in sorted(root.iterdir()):
        if int((p / "vendor").read_text(), 16) != 0x1002 or int((p / "class").read_text(), 16) >> 16 != 3:
            continue
        require(BDF.fullmatch(p.name), "invalid PCI BDF")
        require(not (p / "physfn").exists(), "VF is outside qualification scope")
        require((p / "driver").resolve(strict=True).name == "amdgpu", "AMD display GPU not owned by amdgpu")
        identity = ":".join(f"{int((p / name).read_text(), 16):04x}" for name in
                            ("vendor", "device", "subsystem_vendor", "subsystem_device"))
        result[p.name] = identity
    return result


def validate_inventory(inventory, expected):
    require(isinstance(inventory, dict) and set(inventory) == {"schema", "runtime", "driver", "devices"}
            and type(inventory["schema"]) is int and inventory["schema"] == 1, "invalid HIP inventory")
    require(integer(inventory["runtime"], 1, 2**31-1) and integer(inventory["driver"], 1, 2**31-1),
            "missing runtime/driver version")
    devices = inventory["devices"]
    require(isinstance(devices, list) and len(devices) == len(expected), "HIP GPU count mismatch")
    seen, ordinals = set(), set()
    for d in devices:
        require(isinstance(d, dict) and set(d) == {"ordinal", "bdf", "arch"}, "invalid HIP device")
        require(isinstance(d["bdf"], str) and d["bdf"] in expected and d["bdf"] not in seen
                and d["arch"] == "gfx1030", "unexpected HIP identity or architecture")
        require(integer(d["ordinal"], 0, len(devices)-1) and d["ordinal"] not in ordinals,
                "duplicate or invalid HIP ordinal")
        seen.add(d["bdf"])
        ordinals.add(d["ordinal"])
    require(seen == set(expected), "HIP and approved PCI inventories differ")


def validate_result(result, case):
    require(isinstance(result, dict) and set(result) ==
            set(case) | {"schema", "checked_words", "seconds", "status"}, "invalid worker result fields")
    require(type(result["schema"]) is int and result["schema"] == 1 and result["status"] == "PASS",
            "worker did not certify data")
    require(all(type(result[k]) is type(v) and result[k] == v for k, v in case.items()),
            "result does not match requested case")
    checks = (case["words"] + 128) * case["iterations"] * (8 if case["direction"] == "bi" else 4)
    require(type(result["checked_words"]) is int and result["checked_words"] == checks, "incomplete word checks")
    seconds = result["seconds"]
    require(type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0, "invalid elapsed time")
    bandwidth = (case["words"] * 4 * case["iterations"] * (2 if case["direction"] == "bi" else 1)) / seconds / 1024**3
    require(math.isfinite(bandwidth) and bandwidth > 0, "invalid bandwidth")
    return bandwidth


def environment():
    # Visibility masks and architecture impersonation would undermine identity.
    for key in os.environ:
        if key in ENV_KEYS[:5] or key.startswith("HSA_OVERRIDE_GFX_VERSION_"):
            require(not os.environ[key], "unset " + key + " before qualification")
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    # Request DMA path, not proof the runtime used it. No global changes.
    env["HSA_ENABLE_SDMA"] = "1"
    env["HSA_ENABLE_PEER_SDMA"] = "1"
    return env


def case_environment(env, mode):
    child = dict(env)
    if mode == "copy-nosdma":
        child["HSA_ENABLE_PEER_SDMA"] = "0"
    return child


def run_worker(worker, args, env, timeout):
    # Drain both streams with bounded storage and one monotonic deadline.
    # Process-group cleanup is best-effort; a driver-stuck task may survive.
    deadline = time.monotonic() + timeout
    process = subprocess.Popen([str(worker), *args], env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(process.stdout, selectors.EVENT_READ, "stdout")
            sel.register(process.stderr, selectors.EVENT_READ, "stderr")
            while sel.get_map():
                remaining = deadline - time.monotonic()
                require(remaining > 0, "worker timeout; stop and inspect GPU health")
                events = sel.select(remaining)
                require(events, "worker timeout; stop and inspect GPU health")
                for key, _ in events:
                    chunk = os.read(key.fd, 8192)
                    if not chunk:
                        sel.unregister(key.fileobj)
                        continue
                    buf = buffers[key.data]
                    buf.extend(chunk)
                    require(len(buf) <= MAX_OUTPUT, "worker output exceeded protocol bound")
        remaining = deadline - time.monotonic()
        require(remaining > 0, "worker timeout; stop and inspect GPU health")
        code = process.wait(timeout=remaining)
        require(code == 0, f"worker exit {code}: {buffers['stderr'].decode(errors='replace')[:2048]}")
        return decode(buffers["stdout"])
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            raise ValueError("worker could not be reaped; stop and inspect GPU health") from None
        raise
    finally:
        process.stdout.close()
        process.stderr.close()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def current_boot():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def write_report(path, report):
    # Create only a new report; never overwrite evidence.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())


def execute(plan, worker, report):
    cases = make_cases(plan)
    env = environment()
    require(platform.release() == plan["release"], "running kernel differs from plan")
    require(pci_inventory() == plan["gpus"], "actual PCI identity/ownership differs from plan")
    boot = current_boot()
    worker_hash = digest(worker)
    inventory = run_worker(worker, ["--list"], env, 30)
    validate_inventory(inventory, plan["gpus"])
    report.update(boot_id=boot, kernel_release=plan["release"], worker_sha256=worker_hash, hip=inventory,
                  runtime_environment={k: env.get(k) for k in ENV_KEYS},
                  routing="UNVERIFIED", results=[],
                  skips=[p for p in plan["directed_pairs"] if p["expect"] == "skip"],
                  scheduled_cases=len(cases))
    for case in cases:
        require(current_boot() == boot and pci_inventory() == plan["gpus"] and
                digest(worker) == worker_hash, "boot, PCI inventory or worker changed")
        print(f"CASE {len(report['results'])+1}/{len(cases)} {case}", flush=True)
        args = [str(case[k]) for k in ("src", "dst", "mode", "words", "iterations", "direction")]
        report["active_case"] = case
        report["numerical"] = "FAIL"  # a failed first attempted case must not become NOT_TESTED
        child = case_environment(env, case["mode"])
        result = run_worker(worker, args, child, plan["case_timeout_seconds"])
        bandwidth = validate_result(result, case)
        report["results"].append({**result, "gib_per_second": bandwidth,
                                  "route": "HOST_STAGED_CONTROL" if case["mode"] == "staged" else "UNVERIFIED",
                                  "requested_peer_sdma": child["HSA_ENABLE_PEER_SDMA"]})
        report.pop("active_case")
    require(pci_inventory() == plan["gpus"] and current_boot() == boot and digest(worker) == worker_hash,
            "final identity evidence changed")
    final = run_worker(worker, ["--list"], env, 30)
    validate_inventory(final, plan["gpus"])
    require(final == inventory, "HIP inventory changed")
    report["status"] = "INCOMPLETE" if report["skips"] or not plan["bidirectional"] else "PASS"
    report["numerical"] = report["status"]
    report["executed_cases"] = len(report["results"])
    return 2 if report["status"] == "INCOMPLETE" else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--confirm-idle-gpus", action="store_true")
    args = parser.parse_args(argv)
    report = {"schema": 1, "status": "FAIL", "numerical": "NOT_TESTED", "routing": "UNVERIFIED",
              "started_unix": time.time()}
    try:
        plan = read_json(args.plan)
        cases = make_cases(plan)
        if args.dry_run:
            print(json.dumps({"status": "NOT_TESTED", "cases": cases}, indent=2))
            return 2
        require(os.geteuid() != 0, "run numerical tests as an unprivileged user")
        require(args.confirm_idle_gpus and args.worker is not None and args.report is not None,
                "explicit idle-GPU confirmation, worker and new report path required")
        require(not os.path.lexists(args.report), "report already exists")
        worker = args.worker.resolve(strict=True)
        require(stat.S_ISREG(worker.stat().st_mode) and os.access(worker, os.X_OK), "worker is not executable")
        report["plan"] = plan
        report["plan_sha256"] = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        report["runner_sha256"] = digest(Path(__file__).resolve())
        code = execute(plan, worker, report)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, KeyboardInterrupt, subprocess.SubprocessError) as exc:
        report["error"] = str(exc) or type(exc).__name__
        code = 1
    if args.report and not args.dry_run:
        report["finished_unix"] = time.time()
        report["executed_cases"] = len(report.get("results", []))
        try:
            write_report(args.report, report)
        except OSError as exc:
            print("REPORT_FAILED:", exc, file=sys.stderr)
            return 1
    print("NUMERICAL_P2P=" + report["numerical"])
    print("ROUTING=" + report["routing"])
    print("VALIDATION=" + report["status"])
    if "error" in report:
        print(report["error"], file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
