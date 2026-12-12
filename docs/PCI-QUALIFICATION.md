# Correction 2 — PCI resource allocation qualification

Status: unreleased development source. Existing v1.3.0 binaries are unchanged.
The local conservative padding fix is not a complete PCI placement redesign.

## Source and regression tests

From the repository root:

```bash
(cd patches && sha256sum -c SHA256SUMS)
python3 tests/test-pci-series.py
python3 tests/test-iflb.py
bash -n scripts/build-kernel.sh
```

The PCI tests compile the actual added sizing expression and alignment
guard from the patch, exercise a simple descending-alignment placement
model, and use real git apply against source fixtures. They cover normal
BARs, two composite 32 GiB child windows, nested and mixed windows, zero
or non-power-of-two alignments, simulated capacity exhaustion, check-only,
already-present patches, later-patch failure isolation and a tampered
series manifest. They do not run the complete kernel allocator.

All eleven upstream patch bodies and the local patch must be reviewed
against the pinned series. The development review compared each touched
file's hunks against upstream Linux v7.0 in series order; the actual
Ubuntu source revision must also pass the check below.

## Pinned Ubuntu source and build

Acquire and verify the exact Ubuntu `linux=7.0.0-44.44` source archives
as described in [build reproducibility](BUILD-REPRODUCIBILITY.md),
then extract in a fresh workspace.
From the repository root, substitute the absolute path to that extracted
source:

```bash
python3 scripts/apply-pci-series.py --check \
  --source /absolute/path/to/pristine-linux-source \
  --patch-dir "$PWD/patches" --report "$PWD/PCI-CHECK.json"
# After preparing the approved inputs per BUILD-REPRODUCIBILITY.md:
BUILD_PREPARE_ONLY=1 bash scripts/build-kernel.sh /path/to/new-preparation
```

Do not reuse a previously modified source tree: later patches can supersede
earlier hunk context. A check-only run does not alter the source. Staging
prevents a later incompatible patch from partially applying the series to
the source. A filesystem failure during final copy-back is not atomic;
discard that workspace and repeat from fresh source. Keep the build log,
`PCI-CHECK.json`, `PCI-SERIES.json`, source version and package manifest.

## Real allocation and hardware tests

Test only in a maintenance window with a recovery console and known-good
boot entry. Keep the existing kernel. Compare known-good/stock and
development trial boots with identical firmware and kernel command-line
settings. Do not enable ACS changes or IOMMU workarounds merely to test
window sizing. Installation/rollback safety is a separate correction.

| Topology | Required evidence |
|---|---|
| Ordinary single GPU and non-GPU PCI devices | No new allocation errors; baseline BAR sizes and device operation preserved |
| W6800X Duo and dual MPX modules | All dies enumerate; required full-sized prefetchable BARs assigned |
| Multiple V620 GPUs behind switches | All GPUs enumerate; correct BAR sizes and driver binding |
| Nested switches with mixed BAR sizes | Parent windows contain each child; siblings do not overlap |
| Narrow/fragmented MMIO or insufficient host window | Expected allocation failure, not overlap, wraparound or out-of-window assignment |
| 32-bit and non-prefetchable devices | Correct resource class and address-width constraints |
| Unsupported prefetchable/I/O bridge windows | No allocation to nonexistent windows |
| Full VFIO passthrough | Guest BARs and bridge windows fit the actual host-provisioned apertures |
| Optional ROM, hotplug and SR-IOV resources | No new resource loss or collision; test only on qualified disposable/maintenance hardware |

For each boot collect `uname -r`, `cat /proc/cmdline`, `lspci -Dnnk`,
`sudo lspci -Dvv`, `sudo journalctl -k -b --no-pager`, and per-device
`/sys/bus/pci/devices/*/resource` (read-only). Verify BAR alignment,
actual assignment, parent containment, sibling non-overlap, required
64-bit MMIO space, and operation of unrelated NICs/storage/controllers.
Bridge resource registers and sysfs may show disabled/unassigned ranges;
do not count those as valid allocations. Preserve BDF/topology mapping
and distinguish existing warnings from new failures. Repeat cold and warm
boots. Test actual GPU memory transfers separately from BAR enumeration.

The placement-model test intentionally shows the trade-off: two 32 GiB +
2 MiB windows need at least 96 GiB + 2 MiB under the modeled placement but
the conservative sizing expression reserves 128 GiB. Real Linux may
choose different placements; this patch can increase MMIO pressure.
Tight MMIO, optional/hotplug sizing, overflow boundaries, and recovery
on actual hardware remain required release gates. Never claim a PASS
for a missing hardware configuration; record NOT TESTED.
