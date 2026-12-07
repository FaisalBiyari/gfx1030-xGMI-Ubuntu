# Correction 6 — ACS qualification and migration

Status: development source; synthetic regression tests passed. Physical
ACS transitions, DMA isolation and peer transfers are not yet qualified.
Historical release binaries and archived scripts retain historical behavior.

## Policy

Stock ACS isolation is the default. The installer does not configure ACS.
The planner is read-only: it cannot edit PCI registers, bind/unbind drivers,
change IOMMU mode, install a GRUB drop-in or reboot. It does not authorize
the separate native P2PDMA exception (see BARE-P2PDMA-QUALIFICATION.md).

Use only on a dedicated, trusted native x86_64 system with no detected
VM/container, VFIO/passthrough ownership or active SR-IOV VFs. Do not use
on a virtualization host serving guests or on shared/untrusted hardware.
ACS relaxation can allow DMA to bypass isolation boundaries. A translated
IOMMU default group type is evidence, not proof that peer traffic traverses
the IOMMU or remains isolated.

The planner requires exact reference V620 or Apple MPX candidate identities,
AMDGPU ownership, no driver override, closed IOMMU group membership and
reported DMA/DMA-FQ group type on each affected endpoint. Only matching
AMDGPU GPUs and their supported native AMD HDMI audio companions may occupy
selected subtrees. Root ports, external/hotplug paths, mixed-device branches,
unreadable configuration and groups escaping scope are excluded from
relaxation. The checks are deliberately conservative: missing evidence is
not permission to relax ACS.

The ACS planner also shares the Correction 7 IOMMU policy parser and
audits known persistent IOMMU/VFIO settings and loaded unsafe VFIO
parameters. Preserve translated DMA; do not enable global identity DMA,
disable translation or weaken interrupt remapping to qualify a trial.
See [IOMMU qualification](IOMMU-QUALIFICATION.md). The historical V620
per-device identity-domain recipe is not eligible under the current
translated endpoint policy.

## Retire legacy persistent configuration

Follow [legacy migration](LEGACY-MIGRATION.md) before preparing any
ACS report, plan or post-boot verification. Retire known legacy systemd
units, helper files and pending state through the controlled procedure.
The native planner refuses these conflicts and unavailable systemd
evidence; its separate --check-clean mode audits boot sources only.
Neither audit performs automatic cleanup or modifies PCI state.

```bash
sudo python3 scripts/legacy_policy.py --check-clean
```


Before any package install or trial, review the old configuration from
a maintenance console. The existing installer refuses the managed legacy
drop-in at /etc/default/grub.d/gfx1030-xgmi-p2p.cfg and scans known persistent
boot sources. It never removes files or rewrites existing overrides.

```bash
cat /proc/cmdline
sudo grep -nE 'disable_acs_redir|config_acs|pcie_acs_override' \
  /etc/default/grub /etc/default/grub.d/*.cfg /etc/kernel/cmdline /boot/grub/grub.cfg
```

Some files may not exist. Inspect the complete configuration, not just the
matching lines. Back up the current GRUB files and retain a recovery boot
entry. Have the operator retire the old managed drop-in (move it outside
the GRUB configuration directory), and remove any separately configured
ACS override from its actual source. Do not edit generated grub.cfg directly.
Regenerate GRUB with the normal Ubuntu procedure (sudo update-grub), review
the generated entries, and boot the known-good kernel with stock ACS.
This is a deliberate manual migration, not a blind text replacement.
Do not change unrelated IOMMU or PCI arguments. Review other boot loaders,
custom GRUB scripts, firmware policy and old service/configuration state
independently. Old files in /var/lib/gfx1030-xgmi are historical evidence,
not authority to apply a new plan.

```bash
sudo bash scripts/configure-gpu-p2p.sh --check-clean
```

This checks known GRUB sources and the current command line, not every
possible boot source or firmware configuration. It requires readable
/boot/grub/grub.cfg. Non-GRUB systems are not qualified by this workflow.

## Prepare a trial plan

Stop workloads and keep hardware, driver bindings, boot settings and PCI
topology fixed throughout the trial. First collect a fresh report:

```bash
sudo bash scripts/configure-gpu-p2p.sh --report
```

Inspect all PCI identities, driver owners, groups, group types, physical
paths and candidate/excluded entries. Independently confirm exclusive
ownership and physical routing; do not automatically select candidates.
An ACS-CANDIDATE is not a qualification result. A candidate with no
targets needs no local ACS change.

Example syntax only; replace every placeholder with the actual reviewed
values. A plan requires every affected GPU explicitly, including GPUs on
other branches of the selected subtree. Use repeated --root for disjoint
subtrees and --gpu for each affected GPU.

```bash
sudo bash scripts/configure-gpu-p2p.sh --plan \
  --root ROOT_BDF --gpu GPU1_BDF --gpu GPU2_BDF \
  --snapshot REPORT_SHA256 --accept-acs-risk > acs-trial.json
```

The fingerprint includes the reviewed inventory, IOMMU groups, relevant
ACS capability/control fields and command line. Planning rereads the
snapshot to detect changes. The saved JSON contains selected physical
function paths, original ACS controls in scope and the trial option.
Store it securely and retain an unmodified copy. It is not a signed
authorization or a hardware attestation.

The argument is a single pci=disable_acs_redir= token with semicolon-
separated physical function-path selectors, matching Linux v7.0. Never
replace it with a global override or a comma-separated list. Only after
operator approval, use the exact trial_option from the JSON in a temporary
GRUB edit of the development-kernel entry, with a recovery console and
a known-good fallback. In GRUB, ensure the semicolons are preserved as
part of the Linux argument rather than interpreted as command separators.
Review /proc/cmdline after boot. Do not persist the option, and do not
assume a path selector can prevent a different device from occupying the
path during early kernel enumeration. If topology changes, abandon the
trial and return to the stock boot entry.

## Verify after boot

Before starting any GPU workload:

```bash
sudo bash scripts/configure-gpu-p2p.sh --verify-plan acs-trial.json
```

The verifier checks ownership and device identity/topology, affected GPU
list, translated groups and group closure, the exact received option,
and expected ACS capability/control transitions on selected ports,
descendants and ancestors. Group merges inside the approved scope may
occur. Untargeted controls within that scope must match the baseline.
A successful ACS_PLAN=VERIFIED is a diagnostic result only. It does not
prove physical DMA isolation, peer routing or numerical correctness.
It cannot undo a boot-time change already made.

The general kernel and P2P verifiers accept ACS_PLAN=path as evidence
when an override is present; they are not independent qualification.
Their broader hardware checks and exit-code behavior remain subject to
later corrections. Use the dedicated verifier and examine actual results.

## Required qualification

```bash
python3 tests/test-acs-policy.py
bash -n scripts/configure-gpu-p2p.sh scripts/install-debs.sh
bash -n scripts/verify-kernel.sh scripts/verify-p2p.sh
```

The synthetic suite tests the actual planner with mocked topology,
configuration, virtualization and boot sources. No physical PCI state is
changed. Required hardware evidence includes:

| Scenario | Required result |
|---|---|
| Stock boot and fallback | No new ACS override; existing devices operate |
| Dedicated approved GPU-only switch | Expected selected control transition, root port unchanged |
| Mixed storage/network/GPU branch | Refused; no change |
| VFIO/SR-IOV, guest, external/hotplug or uncertain ownership | Refused |
| Identity/untranslated or missing endpoint IOMMU group | Refused |
| Altered identity, ownership, group scope or plan | Refused; return to stock boot |
| Independent switch groups | Explicit approvals, no change outside approved scope |
| Warm/cold boot | Reconfirm topology, actual controls and group membership |

Capture full read-only lspci -Dnnvv, lspci -Dtv, IOMMU group membership,
kernel logs, BAR ranges and driver ownership before/after. Compare ACS
controls on all bridges, not just the selected scope. Confirm absence of
unrelated device regressions. Qualify numerical HIP peer transfers in
both directions for each approved pair, with content checks, error
handling and profiling; verify RCCL correctness separately. Do not
attempt DMA to unassigned devices or another guest as a negative test.

Never unbind, remove, rescan, hotplug, reset, change SR-IOV or reassign
devices while using a trial. The planner is not a runtime isolation
enforcement mechanism. If any check fails, stop workloads and return
to the known-good kernel without the temporary ACS argument. Reconfirm
actual controls and IOMMU groups; report any recovery failure. No
automatic promotion or persistent apply is provided.

Mark every unavailable hardware scenario NOT TESTED. The historical
V620 performance figures are not evidence for this development policy.
