# Correction 11 — kernel and hardware evidence qualification

The development verifier is read-only. It checks observed kernel, PCI,
AMDGPU, KFD and fabric metadata against independently chosen expectations.
It does not test numerical GPU transfers, actual DMA routing, isolation,
power stability, workload correctness or binary authenticity.

The examples and regression fixtures are illustrative, not physical
qualification reports. Historical release binaries do not contain the
revised kernel policies.

## Prerequisites

Use a reviewed checkout, an approved development bundle (ABI 4345–4999),
a managed stock-policy trial and a recovery console. Follow
[package qualification](PACKAGE-QUALIFICATION.md),
[GRUB qualification](GRUB-QUALIFICATION.md),
[IOMMU qualification](IOMMU-QUALIFICATION.md) and
[legacy migration](LEGACY-MIGRATION.md). Run the verifier as root to obtain
PCI configuration and kernel log evidence. It does not change the boot
selection, PCI resources, driver ownership, ACS controls or package state.

## Explicit expectations

Discover the current inventory without granting a PASS:

```bash
sudo ./scripts/verify-kernel.sh
```

Exit 2 is expected for discovery on a healthy supported development
configuration without an expectation file; actual failed checks take
precedence and return 1. Review the GPU and KFD JSON records against the
intended physical inventory, rather than automatically approving everything
the machine happens to expose.

Copy the relevant example to a separate local file and edit it:

- [Standalone V620](../examples/hardware-standalone-v620.json):
  one reference V620, no registered XGMI hive, illustrative 256 MiB BAR
  and CPU-visible VRAM minima, 31 GiB total VRAM minimum.
- [Independent hives](../examples/hardware-independent-hives.json):
  four Apple MPX GPU dies arranged in two separate two-member hives,
  plus a standalone V620. Illustrative large BAR and visible VRAM
  minima are independent of the actual VRAM capacity.

The JSON schema is exactly:

- `schema`: integer 1.
- `release`: exact running development release, e.g.
  `7.0.0-4345-generic`.
- `gpus`: object keyed by full lowercase PCI BDF
  (`dddd:bb:ss.f`). Include every visible AMD display GPU, not only
  the devices intended for a workload. Each entry has exactly
  `pci_id` (vendor:device:subsystem_vendor:subsystem_device, four lowercase
  hexadecimal digits each), `min_bar_bytes`, `min_vram_bytes`,
  `min_visible_vram_bytes` (positive integer byte counts), and
  `gfx_target_version` (positive integer KFD target version, e.g.
  100300 for gfx1030).
- `hives`: list of disjoint lists of expected PCI BDFs. Each hive must
  contain two through four devices. Use an empty list for a PCIe-only
  system. Do not merge distinct hives or infer a hive from gfx1030 alone.

Choose minima from the device specification, firmware reservation,
BAR requirement and intended workload; do not copy a 32 GiB requirement
to all devices. A smaller BAR can be legitimate for metadata qualification
but does not prove suitability for direct peer transfers. Inspect the
actual framebuffer aperture and workload requirements separately.
Review identity and expectations again after any topology change.
Do not publish local hardware evidence without reviewing it for private
identifiers.

## Run the checks

```bash
sudo ./scripts/verify-kernel.sh --expect /path/to/local-expectations.json
sudo ./scripts/verify-p2p.sh --expect /path/to/local-expectations.json
```

An explicitly scoped native ACS trial requires its separately reviewed
plan; supply `--acs-plan /path/to/plan.json` and follow
[ACS qualification](ACS-QUALIFICATION.md). Experimental P2PDMA or
V620 power options remain incomplete for general baseline qualification.
Their dedicated qualification procedures apply separately.

| Exit | Kernel verifier | P2P metadata verifier |
|---|---|---|
| 0 | Metadata PASS for the supplied expectations | Never returned at this stage |
| 1 | FAIL: failed evidence or policy checks | FAIL: failed evidence or policy checks |
| 2 | INCOMPLETE: missing evidence or discovery only | NOT_TESTED: no numerical transfer test, even if metadata passes |

`VERIFICATION` describes metadata only. `NUMERICAL_P2P=NOT_TESTED`
is always emitted on the normal full diagnostic path; the P2P wrapper
reports `P2P=NOT_TESTED` unless metadata fails, in which case it reports
`P2P=FAIL`. The legacy `--strict` option is a no-op: failure is already
nonzero. The old MIN_BAR_GIB, HIVE_MIN_NODES and REQUIRE_BAR environment
overrides are retired and cause incomplete evidence rather than a pass.

## Evidence and boundaries

Checks cover the exact development release and installed package metadata,
Ubuntu running version signature, kernel config and AMDGPU module metadata;
PCI identity, AMDGPU ownership, VF status, memory decode, assigned aligned
64-bit prefetchable BARs and nonoverlap; total and CPU-visible VRAM; KFD
domain/location, render node, device identity and architecture; live
reciprocal XGMI membership, physical IDs, geometry logs, independent hive
partitions and repeat-sampled PCI/KFD stability. The verifier also runs
legacy, IOMMU and ACS diagnostics and examines retained kernel fault logs.
A version signature, source version or package status is not a binary
attestation. Missing live kernel config is disclosed when installed
configuration is used. Retained logs cannot prove the absence of all
faults. Topology labels describe evidence, not the actual path taken by DMA.

Do not use the metadata PASS as a promotion receipt or a substitute for
actual HIP, RCCL, storage, isolation, workload and fallback checks. Follow
the GRUB qualification guide for the separate operator-reviewed receipt.
Do not manually bypass a failed or incomplete gate.

## Regression and real qualification

Run the synthetic verifier tests on a disposable test system:

```bash
bash -n scripts/verify-kernel.sh
bash -n scripts/verify-p2p.sh
python3 -m py_compile scripts/hardware_verify.py tests/test-hardware-verify.py
python3 tests/test-hardware-verify.py
```

The workflow also runs the related legacy, ACS, IOMMU, package and GRUB
regressions. Fixtures exercise the checked-in expectation examples and
negative cases without GPU or boot mutation. Synthetic tests are not a
full kernel compile, installed-system integration test or hardware test.

Required real qualification on a corrected build: standalone GPU with no
hive, a complete MPX hive, independent MPX hives, mixed XGMI/PCIe-only
devices, and relevant native and KVM passthrough configurations. Compare
cold and warm boots, verify missing or changed inventory fails closed,
and retain actual configuration and logs. Record unavailable hardware
as NOT TESTED. Actual revised kernel and platform qualification is pending;
the separate [numerical peer-transfer validator](NUMERICAL-P2P-QUALIFICATION.md)
(Correction 12) provides an additional data-integrity gate, and
the separate [ROCm, RCCL and workload qualification](ROCM-RCCL-WORKLOAD-QUALIFICATION.md)
(Correction 13) covers collective data and application output evidence. Neither metadata nor
numerical PASS substitutes for physical qualification.
