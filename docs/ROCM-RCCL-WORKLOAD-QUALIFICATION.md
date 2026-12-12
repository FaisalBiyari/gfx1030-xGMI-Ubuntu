# Correction 13 — ROCm, RCCL and workload qualification

The three independent gates are raw peer-memory data integrity (Correction
12), collective and small compute-plus-communication correctness, and
application output comparison. None proves physical routing, electrical
safety, isolation, or permanent boot promotion. The revised kernel has
not been physically qualified.

## Before testing

Use a reviewed, corrected development kernel and known-good fallback on
a disposable, dedicated host/guest with a recovery console. Complete
[hardware evidence](HARDWARE-QUALIFICATION.md), applicable IOMMU/ACS/VM
reviews and [raw numerical peer tests](NUMERICAL-P2P-QUALIFICATION.md).
Stop workloads, independently verify exclusive GPU ownership, and use
a reviewed ROCm installation. Run unprivileged; no GPU resets, changes
to ACS/IOMMU settings, package installs, or boot changes are performed.
A hung driver can outlive a userspace timeout; stop testing and recover
using the reviewed platform procedure.

## RCCL worker

From the repository root, on a reviewed HIP/RCCL development installation:

~~~bash
mkdir -p build-rccl
hipcc --version
HIP_PLATFORM=amd hipcc -std=c++17 -O2 --offload-arch=gfx1030 \
  -x hip validation/rccl_worker.cpp -lrccl -o build-rccl/rccl-worker
sha256sum validation/rccl_worker.cpp validation/collective_oracle.hpp build-rccl/rccl-worker
./build-rccl/rccl-worker --list
~~~

Compile CI uses the digest-pinned Ubuntu 26.04 container, distro HIP
7.1, RCCL 7.1.0 development library and Clang 21.1.8; it compiles and
links gfx1030 code, with no GPUs attached. It does not qualify other
ROCm distributions or versions. Record the observed loaded runtime,
driver and RCCL integer versions and exact worker digest on the host.
Independently review system RCCL configuration, library paths and installed
plugins; version strings are not package or binary authenticity evidence.

Copy [the example RCCL plan](../examples/rccl-two-gpu.json) outside
the repository. Replace all example BDFs, identities, release and
version integers with independently approved values. The schema is:

- schema: integer 1; release: exact corrected development kernel release.
- gpus: every visible AMD display GPU, 2–16, keyed by full lowercase
  PCI BDF; value is vendor:device:subsystem_vendor:subsystem_device.
- rank_groups: 1–16 explicitly ordered unique groups of 2 or more
  distinct GPU BDFs. Include at least one group covering every GPU.
  Review smaller groups and alternate rank orders for each intended
  topology. Group order determines collective rank order.
- counts: 2–8 distinct multiples of 32, 32–1048576 elements per rank,
  with a size at most 1024 and a size at least 65536.
- iterations: number of GPUs through 128, enough to rotate every broadcast
  root. epochs: 2–8, recreating communicators and allocations each time.
- timeout_seconds: 10–1800 per process. expected_versions: positive
  integer runtime, driver and rccl values from the approved stack.

~~~bash
python3 validation/run_rccl.py --plan /path/to/rccl-plan.json --dry-run
python3 validation/run_rccl.py --plan /path/to/rccl-plan.json \
  --worker ./build-rccl/rccl-worker --report /path/to/new-rccl-report.json \
  --confirm-idle-gpus
~~~

Dry-run exit 2 means NOT_TESTED. Real execution returns 0 only after
the complete prescribed matrix and final sampled identity checks; 1
on refusal, corruption, timeout, mismatched evidence or report failure.
There is no skip-to-PASS mechanism. Cases are bounded to 1024.
Each case checks:

- all-reduce, all-gather, reduce-scatter and broadcast in INT32, FP32,
  FP16 and BF16. Rank/offset/iteration/epoch fingerprints and exact
  small integer reductions avoid rounding ambiguity.
- Independent device allocations, communicator rank/count/device,
  all source and destination words and guard regions before and after
  every operation; poisoned destinations and rotating broadcast roots.
- A separate FP32 sharded matrix multiplication followed by all-reduce.
  Each GPU computes its local shard; the CPU oracle checks the
  intermediate and final output.
- Synchronous completion, async error state, repeated communicator
  creation/destruction and sampled boot/PCI/HIP/worker identity.

The runner rejects external NCCL/RCCL environment overrides and requests
local loopback bootstrap, no IB and no external network/tuner plugins.
These variables are requests, not a network sandbox; isolate the host
or VM from external networks and review system config before running.
Visibility masks and architecture impersonation are refused for these
baseline tests. Reports are exclusive mode-0600 JSON files and contain
host-specific evidence; keep them private. Logical throughput excludes
setup and checking and is not bus bandwidth or a performance guarantee.
RCCL_COLLECTIVES and WORKLOAD describe only these tests; APPLICATION
remains NOT_TESTED and ROUTING remains UNVERIFIED. The single-process
worker does not establish multi-process or multi-node correctness.

## Offline vLLM reference and candidate capture

Use a small, reviewed text-only, safetensors model that fits on a single
reference GPU. The model must be an ordinary local directory, not a
symlink-based Hugging Face cache snapshot. Copy/materialize all approved
files first. Do not download or install anything during qualification.
Use an independently trusted software environment, the same vLLM,
PyTorch and HIP versions on both profiles, and a network-isolated
qualification environment. Offline flags, no remote model code and
safetensors loading are defense-in-depth, not a sandbox. Review model
configuration, dependencies and installed plugins. The capture uses
the documented vLLM offline API; real installed API compatibility is
not established by mocked tests.

Build the [raw P2P inventory worker](NUMERICAL-P2P-QUALIFICATION.md)
on each profile and review its digest and --list output. The reference
must expose exactly one independently approved gfx1030 GPU and run a
known-good kernel, eager execution, TP=1 and custom all-reduce disabled.
The candidate must expose exactly the approved multi-GPU inventory and
run the corrected development ABI. No visibility masking is used;
arrange physical/VM GPU assignments beforehand. Reference and candidate
must have distinct boot IDs. Keep reference evidence independently
trusted and protected; never use candidate output to create its own
reference.

Create a model manifest outside the model directory, mapping every
regular file relative to the directory to its SHA-256. Review all files
and their origin. Example generation for a previously approved directory
(no symlink cache, no untrusted files, run unprivileged):

~~~bash
python3 - /path/to/reviewed/model /path/to/new-manifest.json <<'PY'
import hashlib, json, os, pathlib, stat, sys
root = pathlib.Path(sys.argv[1]).resolve(strict=True)
out = pathlib.Path(sys.argv[2]).resolve()
assert root.is_dir() and not out.is_relative_to(root)
files = {}
def fail(exc):
    raise exc
for directory, dirs, names in os.walk(root, followlinks=False, onerror=fail):
    for name in dirs:
        assert stat.S_ISDIR((pathlib.Path(directory)/name).lstat().st_mode)
    for name in names:
        p = pathlib.Path(directory)/name
        assert stat.S_ISREG(p.lstat().st_mode)
        with p.open("rb") as f:
            files[p.relative_to(root).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
manifest = {"schema": 1, "files": files}
raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
fd = os.open(out, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
with os.fdopen(fd,"w") as f:
    json.dump(manifest,f,indent=2)
    f.write("\n")
print("model_sha256="+hashlib.sha256(raw).hexdigest())
PY
~~~

Review the manifest and approve its canonical digest independently.
The capture rehashes the model files before and after its repeated
inference; this is sampled integrity evidence, not protection against
concurrent modifications. Keep the model and plan immutable during
testing. A manifest must include config.json and at least one
.safetensors file. Reject unexpected, missing, nonregular or modified
files. Do not put manifests or output reports in the model directory.

Copy [the workload plan](../examples/workload-reference-candidate.json)
and replace every placeholder: it is an illustrative, non-runnable
example. Set the manifest digest; exact vllm, torch and torch.version.hip
strings; independently chosen dtype and tokenized prompts; max_tokens
8–64 and repeats 2–4; a predeclared max_logprob_error in [0,0.1].
Use 2–8 distinct valid token-ID prompts, up to 2048 tokens each, within
the plan file's size bound. Use synthetic non-sensitive prompts.
For reference and candidate specify release, tp, eager,
custom_all_reduce, exact gpus map, approved HIP inventory worker
SHA-256 and hip_runtime/hip_driver integer versions. Start with eager
and custom all-reduce disabled on both profiles; independently review
additional graph and custom-collective profiles before testing. Do not
relax correctness thresholds after seeing candidate results.

On each profile, using its approved Python environment:

~~~bash
python3 validation/capture_workload.py \
  --plan /path/to/workload-plan.json --role reference \
  --model /path/to/reviewed/model --manifest /path/to/model-manifest.json \
  --worker /path/to/approved/p2p-hip --report /path/to/new-reference.json \
  --confirm-idle-gpus --timeout-seconds 900
~~~

On the candidate, use the identical plan and capture code, change
--role to candidate and the output path to a new candidate capture.
Each repeat launches a fresh bounded process; the harness checks
observed HIP and PCI identities and approved versions, verifies
exposed engine TP/eager/custom-all-reduce configuration, generates
greedily with a fixed seed and ignores EOS to require exactly the
requested token count. It captures ordered token IDs and selected-token
logprobs, not just fluent text. It requests no remote code, no model
downloads, no custom RCCL overrides and no service endpoints. Library
logs are bounded; excessive output or a timeout fails closed.
The fixed conservative memory fraction is 0.65; select a suitably
small model. No production configuration is automatically applied.

Copy both private captures to an approved comparison host. Verify
their provenance and review any operator evidence:

~~~bash
python3 validation/workload_evidence.py \
  --plan /path/to/workload-plan.json \
  --reference /path/to/reference.json --candidate /path/to/candidate.json \
  --report /path/to/new-comparison.json
~~~

Every repeat from both profiles must match the first trusted reference
token-for-token, with finite selected-token logprobs within the
predeclared tolerance. Model, plan, capture source, runtime options,
versions and hardware evidence must agree with the approval; boot
IDs must differ. Output MATCH is a bounded comparison, not proof of
universal application correctness, physical routing, performance or
attestation. It leaves APPLICATION and ROUTING UNVERIFIED.
No acceptable reference or incompatible runtime means NOT_TESTED, not
a waiver. A mismatch must be investigated rather than suppressed.

## Remaining physical qualification

Run on relevant bare-metal and VFIO topologies, across cold/warm boots
and VM teardown/restart; verify actual GPU isolation, errors, storage
and recovery. Exercise full rank groups and relevant subsets, actual
multi-process framework behavior and production-representative
models/contexts, batch sizes, concurrency and sustained load. Compare
prefill/decode and end-to-end latency/throughput only after correctness,
record reference and candidate software/build identities and check
kernel logs and device stability. Use separate plans for each backend,
graph mode or custom-collective experiment, including disabled
controls. No application or hardware qualification is implied by
host-only CI or compile-only evidence.
