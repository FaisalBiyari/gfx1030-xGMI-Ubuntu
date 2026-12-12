#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compare bounded offline inference evidence against an independently trusted reference."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import run_p2p as common

HEX = re.compile(r"[0-9a-f]{64}")
DTYPES = ("float16", "bfloat16", "float32")


def digest_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def validate_plan(plan):
    common.require(isinstance(plan, dict) and set(plan) == {
        "schema", "model_sha256", "versions", "dtype", "prompts", "max_tokens", "repeats",
        "max_logprob_error", "reference", "candidate"}, "invalid workload plan fields")
    common.require(type(plan["schema"]) is int and plan["schema"] == 1, "invalid schema")
    common.require(isinstance(plan["model_sha256"], str) and HEX.fullmatch(plan["model_sha256"]),
                   "invalid model manifest digest")
    versions = plan["versions"]
    common.require(isinstance(versions, dict) and set(versions) == {"vllm", "torch", "hip"} and
                   all(isinstance(v, str) and 0 < len(v) <= 128 for v in versions.values()), "invalid versions")
    common.require(plan["dtype"] in DTYPES, "invalid dtype")
    prompts = plan["prompts"]
    common.require(isinstance(prompts, list) and 2 <= len(prompts) <= 8 and
                   all(isinstance(p, list) and 1 <= len(p) <= 2048 and
                       all(common.integer(t, 0, 2**31-1) for t in p) for p in prompts),
                   "invalid tokenized prompts")
    common.require(len({tuple(p) for p in prompts}) == len(prompts), "duplicate prompts")
    common.require(common.integer(plan["max_tokens"], 8, 64) and
                   common.integer(plan["repeats"], 2, 4), "invalid generation bounds")
    tol = plan["max_logprob_error"]
    common.require(type(tol) in (int, float) and math.isfinite(tol) and 0 <= tol <= 0.1,
                   "logprob tolerance must be predeclared and bounded")
    for role in ("reference", "candidate"):
        p = plan[role]
        common.require(isinstance(p, dict) and set(p) == {"release", "tp", "eager", "custom_all_reduce", "gpus", "worker_sha256", "hip_runtime", "hip_driver"} and
                       isinstance(p["release"], str) and 0 < len(p["release"]) <= 128 and
                       common.integer(p["tp"], 1, 16) and type(p["eager"]) is bool and
                       type(p["custom_all_reduce"]) is bool, "invalid execution profile")
        common.require(isinstance(p["worker_sha256"], str) and HEX.fullmatch(p["worker_sha256"]) and
                       common.integer(p["hip_runtime"], 1, 2**31-1) and
                       common.integer(p["hip_driver"], 1, 2**31-1), "invalid approved HIP worker or version")
        gpus = p["gpus"]
        common.require(isinstance(gpus, dict) and len(gpus) == p["tp"] and all(
            common.BDF.fullmatch(bdf) and isinstance(identity, str) and common.IDENTITY.fullmatch(identity)
            for bdf, identity in gpus.items()), "invalid profile GPU inventory")
    ref, cand = plan["reference"], plan["candidate"]
    common.require(ref["tp"] == 1 and ref["eager"] and not ref["custom_all_reduce"],
                   "reference must be single-GPU eager without custom all-reduce")
    release = common.RELEASE.fullmatch(cand["release"])
    common.require(release and int(release[1]) >= 4345 and cand["tp"] >= 2,
                   "candidate must be a multi-GPU development kernel profile")


def validate_capture(plan, capture, role):
    profile = plan[role]
    common.require(isinstance(capture, dict) and set(capture) ==
                   {"schema", "role", "plan_sha256", "profile", "versions", "model_sha256",
                    "boot_id", "device_count", "hip_inventory", "worker_sha256", "runs",
                    "runtime_environment", "capture_source_sha256"}, "invalid workload capture")
    common.require(type(capture["schema"]) is int and capture["schema"] == 1 and
                   capture["role"] == role and capture["plan_sha256"] == digest_json(plan) and
                   digest_json(capture["profile"]) == digest_json(profile) and capture["versions"] == plan["versions"] and
                   capture["model_sha256"] == plan["model_sha256"], "capture does not match approved plan")
    common.require(isinstance(capture["boot_id"], str) and re.fullmatch(
        r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", capture["boot_id"]), "invalid boot ID")
    common.require(type(capture["device_count"]) is int and capture["device_count"] == profile["tp"],
                   "device count does not match approved TP")
    common.validate_inventory(capture["hip_inventory"], profile["gpus"])
    common.require(capture["worker_sha256"] == profile["worker_sha256"] and
                   capture["hip_inventory"]["runtime"] == profile["hip_runtime"] and
                   capture["hip_inventory"]["driver"] == profile["hip_driver"],
                   "HIP worker or runtime identity differs from plan")
    common.require(isinstance(capture["capture_source_sha256"], str) and
                   HEX.fullmatch(capture["capture_source_sha256"]), "invalid capture source digest")
    env = capture["runtime_environment"]
    common.require(isinstance(env, dict) and len(env) <= 128 and all(
        isinstance(k, str) and len(k) <= 128 and isinstance(v, str) and len(v) <= 4096
        for k, v in env.items()), "invalid runtime environment evidence")
    common.require(env.get("HF_HUB_OFFLINE") == "1" and env.get("TRANSFORMERS_OFFLINE") == "1" and
                   env.get("VLLM_WORKER_MULTIPROC_METHOD") == "spawn", "missing baseline environment")
    runs = capture["runs"]
    common.require(isinstance(runs, list) and len(runs) == plan["repeats"], "incomplete repeat coverage")
    for run in runs:
        common.require(isinstance(run, list) and len(run) == len(plan["prompts"]), "incomplete prompt coverage")
        for actual, prompt in zip(run, plan["prompts"]):
            common.require(isinstance(actual, dict) and set(actual) == {"prompt_sha256", "tokens", "logprobs"}
                           and actual["prompt_sha256"] == digest_json(prompt), "unexpected prompt")
            tokens, probs = actual["tokens"], actual["logprobs"]
            common.require(isinstance(tokens, list) and isinstance(probs, list) and
                           len(tokens) == len(probs) == plan["max_tokens"] and
                           all(common.integer(t, 0, 2**31-1) for t in tokens), "incomplete token evidence")
            common.require(all(type(x) in (int, float) and math.isfinite(x) and -1e6 <= x <= 0 for x in probs),
                           "invalid selected-token log probability")


def compare(plan, reference, candidate):
    validate_plan(plan)
    validate_capture(plan, reference, "reference")
    validate_capture(plan, candidate, "candidate")
    peak, checked = 0.0, 0
    # Compare every repeat from both profiles against the first trusted reference.
    # Divergent greedy tokens fail; tolerance applies only to identical-token scores.
    for role, capture in (("reference", reference), ("candidate", candidate)):
        for i, run in enumerate(capture["runs"]):
            for j, (expected, actual) in enumerate(zip(reference["runs"][0], run)):
                common.require(actual["tokens"] == expected["tokens"],
                               f"{role} repeat {i} prompt {j}: greedy token divergence")
                for a, b in zip(actual["logprobs"], expected["logprobs"]):
                    delta = abs(a-b)
                    common.require(delta <= plan["max_logprob_error"],
                                   f"{role} repeat {i} prompt {j}: logprob divergence")
                    peak = max(peak, delta)
                    checked += 1
    common.require(reference["boot_id"] != candidate["boot_id"], "reference and candidate must use independent boots")
    common.require(reference["capture_source_sha256"] == candidate["capture_source_sha256"] and
                   reference["runtime_environment"] == candidate["runtime_environment"],
                   "reference and candidate capture source or runtime options differ")
    return dict(status="MATCH", application="UNVERIFIED", routing="UNVERIFIED",
                compared_tokens=checked, max_abs_logprob_delta=peak,
                plan_sha256=digest_json(plan), reference_sha256=digest_json(reference),
                candidate_sha256=digest_json(candidate))


def read_capture(path):
    common.require(path.is_file() and 0 < path.stat().st_size <= 512*1024, "invalid capture size")
    with path.open("rb") as stream:
        raw = stream.read(512*1024+1)
    common.require(len(raw) <= 512*1024, "capture too large")
    return common.decode(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = compare(common.read_json(args.plan), read_capture(args.reference), read_capture(args.candidate))
        common.write_report(args.report, result)
        print("OFFLINE_OUTPUT_COMPARISON=MATCH; APPLICATION=UNVERIFIED")
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        print("OFFLINE_OUTPUT_COMPARISON=FAIL:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
