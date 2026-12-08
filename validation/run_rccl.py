#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Explicit single-host RCCL collective matrix, independent of routing claims."""
import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import time

import run_p2p as common

OPS = ("all-reduce", "all-gather", "reduce-scatter", "broadcast")
DTYPES = ("int32", "float32", "float16", "bfloat16")
MAX_CASES = 1024


def validate_plan(plan):
    common.require(isinstance(plan, dict) and set(plan) == {
        "schema", "release", "gpus", "rank_groups", "counts", "iterations",
        "epochs", "timeout_seconds", "expected_versions"}, "invalid plan fields")
    common.require(type(plan["schema"]) is int and plan["schema"] == 1, "invalid schema")
    release = plan["release"]
    m = common.RELEASE.fullmatch(release) if isinstance(release, str) else None
    common.require(m and int(m[1]) >= 4345, "expected development kernel release")
    gpus = plan["gpus"]
    common.require(isinstance(gpus, dict) and 2 <= len(gpus) <= 16 and all(
        common.BDF.fullmatch(bdf) and isinstance(identity, str) and common.IDENTITY.fullmatch(identity)
        for bdf, identity in gpus.items()), "invalid approved PCI inventory")
    groups = plan["rank_groups"]
    common.require(isinstance(groups, list) and 1 <= len(groups) <= 16, "invalid rank groups")
    seen = set()
    for group in groups:
        common.require(isinstance(group, list) and 2 <= len(group) <= len(gpus) and
                       all(isinstance(bdf, str) and bdf in gpus for bdf in group), "invalid rank group")
        common.require(len(set(group)) == len(group) and tuple(group) not in seen, "duplicate rank or group")
        seen.add(tuple(group))
    common.require(any(set(g) == set(gpus) for g in groups), "full approved GPU group required")
    counts = plan["counts"]
    common.require(isinstance(counts, list) and 2 <= len(counts) <= 8 and
                   all(common.integer(x, 32, 1024**2) and x % 32 == 0 for x in counts) and
                   len(set(counts)) == len(counts) and min(counts) <= 1024 and
                   max(counts) >= 65536, "require small and large distinct element counts")
    common.require(common.integer(plan["iterations"], len(gpus), 128), "iterations must cover all roots")
    common.require(common.integer(plan["epochs"], 2, 8), "require repeated communicator lifecycles")
    common.require(common.integer(plan["timeout_seconds"], 10, 1800), "invalid case timeout")
    versions = plan["expected_versions"]
    common.require(isinstance(versions, dict) and set(versions) == {"runtime", "driver", "rccl"} and
                   all(common.integer(x, 1, 2**31-1) for x in versions.values()), "invalid expected versions")


def make_cases(plan):
    validate_plan(plan)
    cases = [dict(ranks=group, op=op, dtype=dtype, count=count,
                  iterations=plan["iterations"], epochs=plan["epochs"])
             for group, op, dtype, count in itertools.product(plan["rank_groups"], OPS, DTYPES,
                                                              sorted(plan["counts"]))]
    cases += [dict(ranks=group, op="sharded-gemm", dtype="float32", count=count,
                   iterations=plan["iterations"], epochs=plan["epochs"])
              for group, count in itertools.product(plan["rank_groups"], sorted(plan["counts"]))]
    common.require(len(cases) <= MAX_CASES, "too many cases")
    return cases


def validate_inventory(inventory, plan):
    common.require(isinstance(inventory, dict) and set(inventory) ==
                   {"schema", "runtime", "driver", "rccl", "devices"}, "invalid RCCL inventory")
    common.validate_inventory({k: v for k, v in inventory.items() if k != "rccl"}, plan["gpus"])
    for k, expected in plan["expected_versions"].items():
        common.require(type(inventory[k]) is int and inventory[k] == expected, "runtime version mismatch: " + k)


def checked_words(case):
    r, n = len(case["ranks"]), case["count"]
    send = n * r if case["op"] == "reduce-scatter" else n
    recv = n * r if case["op"] == "all-gather" else n
    return 2 * r * (send + recv + 256) * case["iterations"] * case["epochs"]


def validate_result(result, case):
    common.require(isinstance(result, dict) and set(result) ==
                   set(case) | {"schema", "checked_words", "seconds", "status"}, "invalid result fields")
    common.require(type(result["schema"]) is int and result["schema"] == 1 and result["status"] == "PASS",
                   "collective worker did not pass")
    common.require(all(type(result[k]) is type(v) and result[k] == v for k, v in case.items()),
                   "result does not match exact case")
    common.require(type(result["checked_words"]) is int and result["checked_words"] == checked_words(case),
                   "incomplete rank or payload verification")
    sec = result["seconds"]
    common.require(type(sec) in (int, float) and math.isfinite(sec) and sec > 0, "invalid elapsed time")
    # This is per-rank logical payload throughput, not bus bandwidth.
    word_bytes = 2 if case["dtype"] in ("float16", "bfloat16") else 4
    throughput = case["count"] * word_bytes * case["iterations"] * case["epochs"] / sec / 1024**3
    common.require(math.isfinite(throughput) and throughput > 0, "invalid throughput")
    return throughput


def environment():
    env = common.environment()
    # Reject external RCCL overrides; bootstrap is local loopback only.
    # System config files still need separate operator review.
    for key in env:
        if key.startswith(("NCCL_", "RCCL_")) and env[key]:
            raise ValueError("unset " + key + " before baseline collective qualification")
    env.update(NCCL_DEBUG="WARN", NCCL_IB_DISABLE="1", NCCL_SOCKET_IFNAME="=lo",
               NCCL_NET_PLUGIN="none", NCCL_TUNER_PLUGIN="none", NCCL_CONF_FILE="/dev/null")
    return env


def execute(plan, worker, report):
    cases = make_cases(plan)
    env = environment()
    common.require(platform.release() == plan["release"], "running kernel differs from plan")
    common.require(common.pci_inventory() == plan["gpus"], "PCI identity/ownership differs from plan")
    boot, worker_hash = common.current_boot(), common.digest(worker)
    inv = common.run_worker(worker, ["--list"], env, 30)
    validate_inventory(inv, plan)
    report.update(boot_id=boot, kernel_release=plan["release"], worker_sha256=worker_hash, hip_rccl=inv,
                  runtime_environment={k: v for k, v in env.items()
                                       if k.startswith(("NCCL_", "RCCL_")) or k in common.ENV_KEYS},
                  scheduled_cases=len(cases), results=[])
    def stable():
        common.require(common.current_boot() == boot and common.pci_inventory() == plan["gpus"] and
                       common.digest(worker) == worker_hash, "boot, PCI identity or worker drift")
    for case in cases:
        stable()
        report["active_case"] = case
        if case["op"] == "sharded-gemm":
            report["workload"] = "FAIL"
        else:
            report["collectives"] = "FAIL"
        print(f"CASE {len(report['results'])+1}/{len(cases)} {case}", flush=True)
        args = [str(case[k]) for k in ("op", "dtype", "count", "iterations", "epochs")] + case["ranks"]
        result = common.run_worker(worker, args, env, plan["timeout_seconds"])
        rate = validate_result(result, case)
        report["results"].append({**result, "logical_gib_per_second_per_rank": rate})
        report.pop("active_case")
    stable()
    final = common.run_worker(worker, ["--list"], env, 30)
    validate_inventory(final, plan)
    common.require(final == inv, "HIP/RCCL inventory changed")
    report["collectives"] = report["workload"] = report["status"] = "PASS"
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--confirm-idle-gpus", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    report = dict(schema=1, status="FAIL", collectives="NOT_TESTED", routing="UNVERIFIED",
                  workload="NOT_TESTED", application="NOT_TESTED", started_unix=time.time())
    try:
        plan = common.read_json(args.plan)
        cases = make_cases(plan)
        if args.dry_run:
            print(json.dumps(dict(status="NOT_TESTED", cases=cases), indent=2))
            return 2
        common.require(os.geteuid() != 0, "run as unprivileged user")
        common.require(args.confirm_idle_gpus and args.worker and args.report,
                       "explicit idle-GPU confirmation, worker and new report required")
        common.require(not os.path.lexists(args.report), "report already exists")
        worker = args.worker.resolve(strict=True)
        common.require(stat.S_ISREG(worker.stat().st_mode) and os.access(worker, os.X_OK),
                       "worker is not executable")
        report["plan"] = plan
        report["plan_sha256"] = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        report["runner_sha256"] = common.digest(Path(__file__).resolve())
        report["supervisor_sha256"] = common.digest(Path(common.__file__).resolve())
        code = execute(plan, worker, report)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, KeyboardInterrupt, subprocess.SubprocessError) as exc:
        report["error"] = str(exc) or type(exc).__name__
        code = 1
    if args.report and not args.dry_run:
        report["finished_unix"] = time.time()
        report["executed_cases"] = len(report.get("results", []))
        try:
            common.write_report(args.report, report)
        except OSError as exc:
            print("REPORT_FAILED:", exc, file=sys.stderr)
            return 1
    print("RCCL_COLLECTIVES=" + report["collectives"])
    print("ROUTING=" + report["routing"])
    print("WORKLOAD=" + report["workload"])
    print("APPLICATION=" + report["application"])
    print("VALIDATION=" + report["status"])
    if "error" in report:
        print(report["error"], file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
