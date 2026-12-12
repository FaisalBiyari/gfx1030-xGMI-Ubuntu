#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Capture bounded offline vLLM output on an independently reviewed model."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import platform
import stat
import subprocess
import sys

import run_p2p as common
import workload_evidence as evidence

MAX_MANIFEST = 2 * 1024 * 1024


def model_manifest(path, root, approved):
    common.require(path.is_file() and 0 < path.stat().st_size <= MAX_MANIFEST,
                   "invalid model manifest size")
    with path.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST + 1)
    common.require(len(raw) <= MAX_MANIFEST, "model manifest too large")
    manifest = common.decode(raw)
    common.require(isinstance(manifest, dict) and set(manifest) == {"schema", "files"} and
                   type(manifest["schema"]) is int and manifest["schema"] == 1,
                   "invalid model manifest schema")
    files = manifest["files"]
    common.require(isinstance(files, dict) and 1 <= len(files) <= 4096 and
                   "config.json" in files and any(p.endswith(".safetensors") for p in files),
                   "require config and safetensors manifest")
    for name, sha in files.items():
        p = PurePosixPath(name)
        common.require(not p.is_absolute() and str(p) == name and
                       all(part not in ("..", ".", "") for part in p.parts) and
                       len(name) <= 512 and not any(ord(ch) < 32 for ch in name) and
                       isinstance(sha, str) and evidence.HEX.fullmatch(sha),
                       "invalid manifest path or digest")
    common.require(evidence.digest_json(manifest) == approved, "model manifest differs from approved digest")
    actual = set()
    def walk_error(exc):
        raise exc
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=walk_error):
        for name in dirs:
            p = Path(directory) / name
            common.require(not p.is_symlink() and stat.S_ISDIR(p.lstat().st_mode),
                           "model contains nonregular directory")
        for name in names:
            p = Path(directory) / name
            common.require(stat.S_ISREG(p.lstat().st_mode), "model contains nonregular file")
            key = p.relative_to(root).as_posix()
            common.require(key in files, "unexpected model file: " + key)
            common.require(common.digest(p) == files[key], "model file digest mismatch: " + key)
            actual.add(key)
    common.require(actual == set(files), "model manifest has missing files")
    return manifest


def offline_environment():
    # Reject externally forced visibility, architecture and runtime overrides.
    # Only known standard ROCm settings are inherited from the reviewed shell.
    env = common.environment()
    for key in env:
        if key.startswith(("VLLM_", "NCCL_", "RCCL_", "HF_", "HUGGINGFACE_", "TRANSFORMERS_")) and env[key]:
            raise ValueError("unset " + key + " before workload qualification")
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_DATASETS_OFFLINE="1",
               HF_HUB_DISABLE_TELEMETRY="1", VLLM_NO_USAGE_STATS="1",
               VLLM_WORKER_MULTIPROC_METHOD="spawn", VLLM_LOGGING_LEVEL="WARNING",
               NCCL_DEBUG="WARN", NCCL_IB_DISABLE="1", NCCL_SOCKET_IFNAME="=lo",
               NCCL_NET_PLUGIN="none", NCCL_TUNER_PLUGIN="none", NCCL_CONF_FILE="/dev/null")
    return env


def extract_outputs(outputs, prompts, count):
    common.require(len(outputs) == len(prompts), "incomplete inference output")
    records = []
    for result, prompt in zip(outputs, prompts):
        common.require(list(result.prompt_token_ids) == prompt and result.finished and
                       len(result.outputs) == 1, "unexpected prompt or unfinished output")
        seq = result.outputs[0]
        tokens = list(seq.token_ids)
        common.require(len(tokens) == count and seq.logprobs is not None and
                       len(seq.logprobs) == count and seq.finish_reason == "length",
                       "incomplete generated tokens or logprobs")
        probs = []
        for token, choices in zip(tokens, seq.logprobs):
            common.require(token in choices, "selected token logprob absent")
            probs.append(float(choices[token].logprob))
        records.append(dict(prompt_sha256=evidence.digest_json(prompt), tokens=tokens, logprobs=probs))
    return records


def child(plan, role, model):
    # Delayed imports avoid initializing HIP in the supervisor.
    import torch
    import vllm
    from vllm import LLM, SamplingParams
    from vllm.inputs import TokensPrompt

    versions = dict(vllm=str(vllm.__version__), torch=str(torch.__version__), hip=str(torch.version.hip))
    common.require(versions == plan["versions"] and torch.version.hip, "loaded software versions differ")
    p = plan[role]
    llm = LLM(model=str(model), tensor_parallel_size=p["tp"], dtype=plan["dtype"],
              enforce_eager=p["eager"], disable_custom_all_reduce=not p["custom_all_reduce"],
              trust_remote_code=False, load_format="safetensors", skip_tokenizer_init=True,
              generation_config="vllm", distributed_executor_backend="mp",
              max_model_len=max(map(len, plan["prompts"])) + plan["max_tokens"],
              max_num_seqs=len(plan["prompts"]), gpu_memory_utilization=0.65,
              enable_prefix_caching=False, seed=0)
    # Verify the exposed engine configuration rather than assuming kwargs were honored.
    cfg = llm.llm_engine.vllm_config
    common.require(cfg.parallel_config.tensor_parallel_size == p["tp"] and
                   cfg.model_config.enforce_eager == p["eager"] and
                   cfg.parallel_config.disable_custom_all_reduce == (not p["custom_all_reduce"]),
                   "engine configuration differs from approved profile")
    params = SamplingParams(n=1, temperature=0, top_p=1, top_k=-1,
                            ignore_eos=True, detokenize=False, logprobs=1,
                            max_tokens=plan["max_tokens"], seed=0)
    outputs = llm.generate([TokensPrompt(prompt_token_ids=p) for p in plan["prompts"]],
                           params, use_tqdm=False)
    return dict(versions=versions, records=extract_outputs(outputs, plan["prompts"], plan["max_tokens"]))


def observe(plan, role, worker, env):
    profile = plan[role]
    common.require(platform.release() == profile["release"] and
                   common.pci_inventory() == profile["gpus"], "kernel or PCI identity mismatch")
    sha = common.digest(worker)
    common.require(sha == profile["worker_sha256"], "unapproved HIP inventory worker")
    inv = common.run_worker(worker, ["--list"], env, 30)
    common.validate_inventory(inv, profile["gpus"])
    common.require(inv["runtime"] == profile["hip_runtime"] and inv["driver"] == profile["hip_driver"],
                   "HIP inventory version mismatch")
    return dict(boot_id=common.current_boot(), hip_inventory=inv, worker_sha256=sha,
                device_count=len(inv["devices"]))


def capture(plan, plan_path, role, worker, model, manifest, timeout):
    evidence.validate_plan(plan)
    env = offline_environment()
    model_manifest(manifest, model, plan["model_sha256"])
    observed = observe(plan, role, worker, env)
    plan_file_sha = common.digest(plan_path)
    common.require(evidence.digest_json(common.read_json(plan_path)) == evidence.digest_json(plan),
                   "plan changed before capture")
    runs = []
    for i in range(plan["repeats"]):
        common.require(common.digest(plan_path) == plan_file_sha and
                       observe(plan, role, worker, env) == observed, "identity drift before inference")
        print(f"INFERENCE_REPEAT={i+1}/{plan['repeats']}", flush=True)
        result = common.run_worker(Path(sys.executable), [str(Path(__file__).resolve()),
            "--plan", str(plan_path), "--role", role, "--model", str(model), "--child"], env, timeout)
        common.require(isinstance(result, dict) and set(result) == {"versions", "records"} and
                       result["versions"] == plan["versions"], "invalid inference worker result")
        runs.append(result["records"])
        common.require(observe(plan, role, worker, env) == observed, "identity drift after inference")
    model_manifest(manifest, model, plan["model_sha256"])
    common.require(common.digest(plan_path) == plan_file_sha and
                   observe(plan, role, worker, env) == observed, "final identity drift")
    result = dict(schema=1, role=role, plan_sha256=evidence.digest_json(plan),
                  profile=plan[role], versions=plan["versions"], model_sha256=plan["model_sha256"],
                  runs=runs, runtime_environment={k: v for k, v in env.items()
                     if k in common.ENV_KEYS or k.startswith(("NCCL_", "RCCL_", "VLLM_", "HF_", "TRANSFORMERS_"))},
                  capture_source_sha256=common.digest(Path(__file__).resolve()), **observed)
    evidence.validate_capture(plan, result, role)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--role", choices=("reference", "candidate"), required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--confirm-idle-gpus", action="store_true")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        common.require(os.geteuid() != 0, "run as an unprivileged user")
        plan_path = args.plan.resolve(strict=True)
        plan = common.read_json(plan_path)
        evidence.validate_plan(plan)
        model = args.model.resolve(strict=True)
        common.require(model.is_dir(), "model must be a local directory")
        if args.child:
            # Worker stdout is a JSON-only protocol. Library/native stdout is
            # redirected to stderr, with bounded diagnostics in the supervisor.
            common.require(os.environ.get("HF_HUB_OFFLINE") == "1" and
                           os.environ.get("TRANSFORMERS_OFFLINE") == "1", "offline flags missing")
            sys.stdout.flush()
            fd = os.dup(1)
            try:
                os.dup2(2, 1)
                result = child(plan, args.role, model)
                sys.stdout.flush()
                os.dup2(fd, 1)
            finally:
                os.close(fd)
            print(json.dumps(result, allow_nan=False, separators=(",", ":")), flush=True)
            return 0
        common.require(args.confirm_idle_gpus and args.worker and args.manifest and args.report,
                       "explicit idle GPU approval, manifest, worker and new capture required")
        common.require(common.integer(args.timeout_seconds, 30, 1800), "invalid timeout")
        common.require(not os.path.lexists(args.report), "capture already exists")
        common.require(not args.report.resolve().is_relative_to(model), "capture must be outside model directory")
        worker = args.worker.resolve(strict=True)
        common.require(stat.S_ISREG(worker.stat().st_mode) and os.access(worker, os.X_OK),
                       "HIP inventory worker not executable")
        result = capture(plan, plan_path, args.role, worker, model, args.manifest.resolve(strict=True),
                         args.timeout_seconds)
        common.write_report(args.report, result)
        print("OFFLINE_CAPTURE=COMPLETE; APPLICATION=UNVERIFIED")
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, ImportError,
            OverflowError, KeyboardInterrupt, subprocess.SubprocessError) as exc:
        print("OFFLINE_CAPTURE=FAIL:", str(exc) or type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
