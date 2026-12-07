# Correction 4 — Native P2PDMA qualification

Status: unreleased development ABI 4345. Historical v1.3.0 binaries
retain the old global force option. This document is not certification
of the development implementation.

## Policy

The local native-host exception is off by default. Linux-approved
paths and XGMI are independent. The exception is consulted only if
ordinary host-bridge checks reject the path.

The option `p2pdma_force_host_bridge=1` is necessary but insufficient.
Exactly one value of 0 or 1 is accepted; absent or 0 means no grant.
Missing values, other values, repeated flags, malformed declarations,
duplicate identities/edges, unresolved endpoints or unused indices
reject the local policy. Detected native x86 is required.

Candidates are reference V620 (1002:73a1:1002:0e34) and Apple MPX
1002:73ab or 1002:73a2 with subsystem vendor 106b. Both endpoints must
be eligible, distinct, connected, registered PCIe display devices
under one physical host bridge, with no VF identity, active VFs or
untrusted device designation. Exact boot-enumerated device objects
are retained. Both devices must successfully bind to AMDGPU before
a local pair grant. A different driver, driver unbind or device
removal revokes that device's local grants for the boot. Rebind does
not restore revoked grants. The policy does not attest physical
routes or DMA isolation, nor does it revoke existing DMA mappings.

## Host qualification before opt-in

Use a dedicated trusted bare-metal system, recovery console, known-good
kernel and maintenance window. Confirm exact physical BDFs and full PCI
identities, host bridge, PCIe switch paths, BAR assignments, ACS state,
IOMMU group membership and DMA mapping configuration. Confirm exclusive
native AMDGPU ownership and absence of unrelated devices or guest
ownership in the affected isolation scope. Do not change ACS, IOMMU
mode or isolation protections just to pass this test. This patch does
not configure them. If the physical path or isolation cannot be
verified, leave the local exception disabled.

Follow [IOMMU qualification](IOMMU-QUALIFICATION.md) before installation.
Preserve translated default DMA, especially on Mac Pro T2 storage; the
historical per-device identity-domain recipe is not a qualified baseline.
The native exception does not override these installation and ACS gates.

Read-only baseline evidence: uname -r, /proc/cmdline, lspci -Dnnk,
lspci -Dtv, lspci -Dvv, relevant IOMMU groups and host kernel logs.
Record PCI identities, kernel/firmware/ROCm versions and actual BAR
ranges. Compare unchanged hardware/firmware configuration on stock
or known-good versus the trial kernel. Avoid publishing private logs.

## Boot syntax

Only after qualification, use a temporary development-kernel command
line in a controlled trial boot. The following is a hypothetical
two-GPU example, NOT a ready-to-use configuration:

```text
p2pdma_force_host_bridge=1 p2pdma_bare_gpu=0@0000:01:00.0@1002:73a1:1002:0e34 p2pdma_bare_gpu=1@0000:02:00.0@1002:73a1:1002:0e34 p2pdma_bare_pair=0,1
```

Declare each GPU once: `p2pdma_bare_gpu=i@dddd:bb:dd.f@vvvv:dddd:ssss:iiii`.
Index i is one hexadecimal digit (0-f). The BDF and four PCI IDs use
the same fixed-width format as the [VM policy](VM-P2PDMA-QUALIFICATION.md).
Every declared index must appear in at least one explicit unordered
`p2pdma_bare_pair=i,j` edge. Reverse direction is included; do not add
the reverse edge. No transitive permissions or wildcards are implied.
There are at most 16 GPUs, with the real boot command-line limit often
lower. Eight GPUs require 28 edges for a complete graph, if and only if
all 28 have independently been qualified. The compact format fits
that policy in roughly 1.1 KiB before other boot arguments. Check
the total command-line length against the actual boot environment
(x86 Linux v7.0 uses 2048 bytes including the terminator). Do not rely
on truncation, and do not auto-authorize all detected GPU pairs.

Check every requested edge against "native pair bound:" log messages.
These indicate identity binding, not AMDGPU activation or successful
P2P. Inspect driver ownership and test actual data transfers.
Existing installers and verification scripts are not authorization
mechanisms. Installation never changes ACS; retire earlier overrides
before installation. Any dedicated native ACS trial is a separate
[qualification procedure](ACS-QUALIFICATION.md). Do not automatically
promote the trial kernel.

## Required tests

```bash
(cd patches && sha256sum -c SHA256SUMS)
python3 tests/test-p2pdma-vm.py
bash -n scripts/build-kernel.sh
```

The composed VM/native harness compiles the actual patch helpers and
gate/cache fragments against mock PCI and driver-lifecycle objects.
It is not a full kernel build or physical DMA test. Build the exact
pinned Ubuntu 7.0.0-44.44 source in a fresh workspace before testing.

| Case | Expected result for local exception |
|---|---|
| Absent option, =0, bare flag, =yes, duplicate | No grant |
| =1 without complete GPU/edge declarations | No grant |
| Valid native pair plus third eligible GPU | Only specified edge granted |
| Invalid/missing identity, self-edge, duplicate edge/index | Entire policy rejected |
| Different physical host bridges | Entire policy rejected |
| VF, active VFs, untrusted or unsupported device | No local grant |
| VFIO or other driver bound at initialization | Policy rejected |
| Unbound GPU, later successful AMDGPU binding | Grant only after both endpoints active |
| Unbind/removal/replacement/rebind | Revoked grants remain revoked |
| Detected VM with native option | No native grant |
| Upstream-approved route | Unchanged |
| Eight reference V620s | Correct approved pair matrix, no unintended edges |

Test native ownership events and built-in/modular AMDGPU probe order
on disposable or maintenance hardware. Do not unbind/remove live GPUs.
The notifier stops future local grants but cannot drain or revoke
in-flight DMA, and no dynamic SR-IOV, hotplug or rebind safety claim
is made. Existing mappings, upstream cache behavior and physical
isolation must be independently qualified.

Test deterministic HIP peer transfers for every approved edge in both
directions. Compare exact contents, synchronization and errors; use
profiling to distinguish direct copies from host staging. Record SM
and SDMA results separately. Verify no GPU/IOMMU faults, corruption,
reset failures or unrelated device regressions. RCCL numerical
validation is a separate gate. Compare throughput to the historic
V620 reference only under equivalent hardware and software conditions.
A bandwidth number or accessibility flag alone is not proof of routing.

Repeat cold and warm boots. No runtime changes to ACS/IOMMU domains
or topology are qualified. If anything fails, stop workloads and
boot the known-good kernel without the temporary policy. Record
unavailable configurations as NOT TESTED. Full pinned source compile,
physical performance, isolation and lifecycle qualification are pending.
