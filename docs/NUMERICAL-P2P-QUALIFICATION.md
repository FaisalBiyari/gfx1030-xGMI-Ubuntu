# Correction 12 — raw numerical GPU peer-transfer qualification

The HIP worker and Python runner test data movement, not kernel metadata.
Use the kernel/hardware verifier separately. Neither tool certifies
physical DMA routing, isolation, electrical safety or promotion eligibility.

## Prerequisites and limitations

Use an approved corrected development kernel (ABI 4345–4999), a disposable
qualification host or guest with a recovery console, and an independently
reviewed GPU inventory and peer authorization. Review the applicable
[hardware](HARDWARE-QUALIFICATION.md), [IOMMU](IOMMU-QUALIFICATION.md),
[ACS](ACS-QUALIFICATION.md), [native](BARE-P2PDMA-QUALIFICATION.md) or
[guest](VM-P2PDMA-QUALIFICATION.md) qualification procedure first.

Stop workloads and independently confirm exclusive, idle GPU access.
The confirmation flag is an operator assertion, not an automatic check
that no other process uses the GPUs. Do not run as root. The tools do not
reconfigure devices, change isolation, schedule boot, reset GPUs, or
promote kernels. If a GPU hangs or a timeout occurs, stop and use the
reviewed recovery procedure; a driver-stuck process may not be killable.

The runner requires 2–16 visible AMD display GPUs, all owned by amdgpu,
with the exact approved PCI identities and HIP gfx1030 architecture.
Visibility masks and architecture overrides are refused for qualification.
The test is not intended to bypass those restrictions or qualify VFs,
other architectures, or a single-GPU system.

## Build the worker

On an approved ROCm development environment with gfx1030 support, run from
the repository root as an unprivileged user:

~~~bash
mkdir -p build-p2p
hipcc --version
HIP_PLATFORM=amd hipcc -std=c++17 -O2 --offload-arch=gfx1030 \
  -x hip validation/p2p_hip.cpp -o build-p2p/p2p-hip
sha256sum validation/p2p_hip.cpp validation/p2p_pattern.hpp build-p2p/p2p-hip
~~~

The compile-only CI job uses Ubuntu 26.04 distribution HIP in an isolated
container with no GPU devices. A successful compilation establishes source
and toolchain compatibility only. It does not qualify every ROCm version,
the installed runtime on another host, or GPU execution.

## Prepare and review the plan

Copy [the illustrative two-GPU plan](../examples/p2p-two-gpu.json) to a
local file. Replace all sample addresses, identities and release with the
independently approved values. Use PCI sysfs and the hardware verifier to
corroborate identity; the following command only lists HIP devices:

~~~bash
./build-p2p/p2p-hip --list
~~~

The version-1 plan contains:

- release: exact corrected development kernel release.
- gpus: object mapping full lowercase PCI BDF to four-part PCI identity
  (vendor:device:subsystem_vendor:subsystem_device).
- directed_pairs: exactly N*(N-1) objects with src, dst, expect and reason.
  Each ordered pair occurs once. Set expect to test or skip; skipped pairs
  require a nonempty reason and prevent a complete matrix PASS.
- sizes_bytes: 2–8 distinct multiples of four, from 4 bytes to 64 MiB,
  including at least one size at most 4 KiB and one at least 1 MiB.
- iterations: 2–127 (must be smaller than sustained_iterations).
- sustained_iterations: 16–128, strictly greater than iterations.
- bidirectional: boolean, enable for complete qualification.
- case_timeout_seconds: 10–1800 per worker process.

The top-level schema is integer 1. The scheduler bounds the total to 4096
cases and refuses unclassified pairs. Larger inventories may need fewer
sizes or separately reviewed qualification plans; incomplete matrices
must not be presented as complete.

~~~bash
python3 validation/run_p2p.py --plan /path/to/local-p2p-plan.json --dry-run
~~~

Dry-run exit 2 is intentional: no GPU transfer is executed. Review the
entire scheduled matrix before running. Do not approve pairs merely
because a runtime advertises peer accessibility.

## Execute and interpret the numerical tests

~~~bash
python3 validation/run_p2p.py \
  --plan /path/to/local-p2p-plan.json \
  --worker ./build-p2p/p2p-hip \
  --report /path/to/new-p2p-report.json \
  --confirm-idle-gpus
~~~

The worker uses distinct non-managed GPU allocations, checks ownership,
initializes the source and complemented destination with deterministic
nonconstant data, and verifies every word and both guard regions before
and after each transfer. Each iteration uses a different seed. Worker
processes are isolated per case. The runner checks boot identity, worker
digest and PCI inventory throughout and HIP inventory at the beginning
and end. This is sampled evidence, not an exclusion lock against hotplug
or other GPU users.

| Mode | Requested operation |
|---|---|
| sm-write | GPU kernel executing on source writes into destination VRAM |
| sm-read | GPU kernel executing on destination reads source VRAM |
| copy | HIP peer copy, peer SDMA requested on |
| copy-nosdma | HIP peer copy, peer SDMA requested off |
| staged | Explicit device-to-pinned-host-to-device copy, reference only |

All approved ordered pairs receive the size sweep; peer modes also receive
longer repeated tests at the largest size. Bidirectional tests use separate
allocations and streams, with both directions submitted before waiting.
Concurrent submission does not prove overlap or simultaneous DMA.
Sustained iterations are repeated verified transfers, not an uninterrupted
long-duration stress workload. The reported GiB/s includes synchronized
submission and completion time, excludes buffer setup and verification,
and is aggregate across directions for bidirectional cases. Do not compare
it directly with an event-only peak-bandwidth benchmark.

| Exit | Meaning |
|---|---|
| 0 | All scheduled numerical cases passed and full directed/bidirectional coverage requested |
| 1 | Refused preflight, failed case, timeout, malformed result, identity drift or report failure |
| 2 | Dry run, skipped pairs or omitted bidirectional coverage |

NUMERICAL_P2P is PASS, FAIL, INCOMPLETE or NOT_TESTED. Every real attempted
failure stops execution, including corruption, denied peer access and
runtime errors. No automatic staged fallback is accepted for SM tests.
A successful runtime peer copy may internally fall back to staging or
another copy engine; it remains routing UNVERIFIED. The explicit staged
case is a separate control and never substitutes for a failed peer case.

The report contains completed cases and the active failed case when
available, timings, checked-word counts, exact plan, boot ID, worker and
runner digests, runtime versions and relevant runtime environment.
The report is created exclusively with mode 0600 and is not overwritten.
Retain it privately; redact host-specific identities and logs before
public sharing. A report is operator evidence, not signed attestation.

## Physical routing and actual SDMA qualification

For each hardware topology and approved peer configuration, collect
independent engine and route evidence with the installed ROCm profiler
and supported hardware/platform counters. Record exact tooling versions,
commands, trace/counter availability, GPU identities, copy direction,
sizes, transfer engine and relevant PCIe/Infinity Fabric topology.
Compare the peer-SDMA requested-on and requested-off cases and explicit
host-staged control. Record whether counters and traces corroborate actual
peer traffic and whether host memory staging can be excluded. Engine
activity alone does not establish a physical route.

Where tracing or counters are unavailable, contradictory or cannot
exclude staging, record route/engine as UNVERIFIED. No bandwidth threshold
or environment variable alone proves SDMA or direct PCIe/XGMI.
Never weaken IOMMU or ACS policy simply to reach a throughput target.

Compare the known-good stock policy and each separately qualified
experimental profile; include warm and cold boots and VM lifecycle
where relevant. Review kernel logs, GPU faults, resets and storage health
before and after each run. Actual revised kernel build, physical execution,
routing, isolation and sustained workloads remain release gates.
Follow [ROCm, RCCL and workload qualification](ROCM-RCCL-WORKLOAD-QUALIFICATION.md)
for the independent collective, compute and application gates.

## Host-only regressions

~~~bash
python3 -m py_compile validation/run_p2p.py tests/test-p2p-numerical.py
python3 tests/test-p2p-numerical.py
g++ -std=c++17 -Wall -Wextra -Werror tests/p2p-pattern.cpp -o /tmp/p2p-pattern
/tmp/p2p-pattern
~~~

These tests check matrix construction, worker protocol, malformed results,
timeouts, report protection and deterministic payload/guard arithmetic.
They do not execute HIP or establish device memory integrity.
