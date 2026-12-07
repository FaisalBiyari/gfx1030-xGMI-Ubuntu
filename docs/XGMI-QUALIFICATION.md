# Correction 1 — XGMI qualification

Status: development only. The existing release binaries are unchanged.
The unit test compiles selected actual added C blocks with mock register and
hive interfaces. It is not a full kernel compilation or physical-device test.

## Static checks

From repository root on a normal development machine:

```bash
(cd patches && sha256sum -c SHA256SUMS)
python3 tests/test-iflb.py
bash -n scripts/build-kernel.sh
```

The harness checks MPX PCI eligibility, exclusions, inactive fabric, 2–4
node geometry, invalid register reads, zero/undersized segment apertures,
duplicate IDs, mismatched sizes/counts and independent registered hive identities.

## Full compile (required)

Use the exact pinned Ubuntu source 7.0.0-44.44 in a fresh workspace and
the documented Ubuntu 26.04 amd64 toolchain. The development ABI defaults
to 4345, separate from the released 4344 kernel. Save the full build log,
patch checks and package manifest. Do not overwrite or publish the old
release binaries.

```bash
./scripts/build-kernel.sh "$PWD/build-7.0.0-4345-generic"
```

The source-level tests and kernel compilation must both succeed.

## Physical qualification (required)

Do not change hardware or reset a live GPU while users or workloads depend
on it. Use a maintenance window, recovery console, and known-good stock
boot entry. The current installer/GRUB/ACS workflows are subject to separate
safety corrections; review them before use. Do not treat a successful boot
as automatic permission to promote a development kernel.

For each available configuration capture a before/after baseline on the
known-good kernel and the new trial kernel. Record PCI IDs including subsystem
IDs, firmware version, kernel release, ROCm version, VM or bare-metal status,
and the actual installed fabric wiring. For each GPU record PCI BDF, driver,
VRAM size, largest assigned BAR, firmware hive ID, node identity, reported
physical node count, and ROCm topology.

| Configuration | Required outcome |
|---|---|
| Standalone W6800X without fabric | Ordinary GPU init; no XGMI hive advertised |
| W6800X Duo (two dies) | Two unique physical nodes in one firmware hive; correct peer transfers |
| Two linked W6800X Duo modules | Four unique nodes in one hive; all 12 directed pairs tested |
| Two independent Duo hives | Two distinct firmware hive IDs, no cross-hive XGMI assumption |
| W6900X with/without bridge | Eligibility and correct behavior for actual wiring; unqualified until measured |
| V620-only, non-MPX W6800/RX 6800/6900 | No custom XGMI advertisement; ordinary PCIe path and GPU init |
| Mixed Apple MPX and V620 | Only valid MPX hive members advertise XGMI |
| Full VFIO passthrough of complete MPX hive | Same identity and fabric checks; cold boot, VM stop/start, reboot |
| SR-IOV VF or non-Navi21 GPU | No custom Navi21 XGMI activation |

Collect kernel logs for GPU initialization, XGMI, PSP, BAR allocation,
GPU resets, faults and IOMMU errors. Inspect actual hive sysfs membership
rather than treating a global dmesg count as proof. Repeat on cold power-on
and warm reboot. For guest tests verify the physical hive is assigned wholly
to one guest. Use a separate HIP data-integrity test (deterministic patterns,
all directed pairs, read/write/compare, SM/SDMA where applicable) and RCCL
collective tests. Record throughput separately from correctness.

Any missing configuration must be marked NOT TESTED; an absent tool or
incomplete topology is not a PASS. No claim of general hardware qualification
is permitted until evidence exists for the particular configuration.
