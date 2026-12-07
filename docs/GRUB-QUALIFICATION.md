# Correction 9 — GRUB trial, promotion and rollback qualification

Status: unreleased development source. The managed boot workflow is not
yet qualified on a real Ubuntu 26.04 GRUB installation. Use a disposable
qualification system with a working local or out-of-band recovery console,
verified backups and a known-good boot entry. Do not use it on a production
host until the relevant qualification gates pass.

## Scope

The manager never reboots, removes kernels, edits /etc/default/grub,
regenerates GRUB, changes IOMMU/ACS settings or edits kernel arguments.
The installer may invoke ordinary Debian kernel hooks that regenerate
boot files. Package installation is not a transaction. The workflow
uses a shared private lock for project operations, not a system-wide
lock against package managers or other administrators.

Only a plain disk or partition containing an ext4 /boot/grub environment
and the verified kernel/initramfs files is supported initially. Separate
/boot is possible if all those files share that filesystem. RAID, LVM,
encrypted or other abstracted boot paths, alternate environment blocks,
unreviewed generator variants, custom.cfg and automatic initramfs retry
paths are refused. These restrictions apply to automated boot management,
not to the kernel's filesystem capabilities.

A successful userspace write to grubenv does not prove that GRUB can
clear next_entry at boot. The workflow first observes a one-time selection
of the known-good kernel being consumed across a reboot. This is evidence,
not a guarantee of subsequent bootloader behavior or a watchdog. A failed
boot may require manual console intervention or a power cycle.

## Prepare a known-good baseline

First review [legacy migration](LEGACY-MIGRATION.md) and require a clean
read-only legacy automation audit:

```bash
sudo python3 scripts/legacy_policy.py --check-clean
```

The managed boot actions refuse known old services, helpers, pending
state and unavailable systemd evidence. The current workflow does not
install a systemd promotion service. Do not attempt to import old
pending state into the new journal.


Use the package and IOMMU qualification guides first. Stop workloads and
other package managers, including unattended maintenance. Independently
review GRUB configuration, all boot paths, root device and firmware boot
order. Preserve the running kernel's image, initramfs, modules and package
state, including protection from unattended kernel removal. Keep a second
recovery entry or boot medium. Do not override security protections.

The generated GRUB configuration must already use saved defaults
(GRUB_DEFAULT=saved, no automatic savedefault), with the currently running
known-good kernel selected by its unique advanced non-recovery ID
(submenu ID > menuentry ID, without spaces). There must be no pending
one-time selection, previous saved entry or unresolved retry/boot failure.
Prepare this manually, using the distribution's supported configuration
procedure, from the recovery console; verify the generated configuration
and current selection before proceeding. Do not set the experimental
kernel as the default. The manager intentionally refuses to configure
these prerequisites automatically.

Inspect read-only evidence:

```bash
uname -r
cat /proc/cmdline
sudo grub-editenv /boot/grub/grubenv list
sudo grub-script-check /boot/grub/grub.cfg
sudo python3 scripts/manage_boot.py status
```

From a reviewed checkout, schedule a one-time selection of the currently
running fallback (never the untested target):

```bash
sudo python3 scripts/manage_boot.py probe
```

Check the saved and next entries against the journal. Reboot manually
only after reviewing the result. After the known-good kernel boots:

```bash
sudo python3 scripts/manage_boot.py confirm-baseline
```

Confirmation requires a different boot ID, exact running release and
command line, unchanged entry/config and boot-file fingerprints, and an
empty next_entry with the original saved selection. Do not clear
next_entry manually to make this check pass. Failure means automated
trial scheduling is not qualified.

## Install and schedule

Verify an independently trusted package manifest as described in
[PACKAGE-QUALIFICATION.md](PACKAGE-QUALIFICATION.md). With the qualified
fallback running, use the install-only command:

```bash
sudo bash scripts/install-debs.sh --abi 4345 \
  --manifest-sha256 TRUSTED_SHA256 /path/to/debs
```

The installer records intent before dpkg, then records installed only
after the package and boot checks pass. The fallback must still match
its recorded entry, boot files and saved selection. The target must have
matching baseline arguments and boot filesystem, exact installed
packages, holds, AMDGPU and a qualified IOMMU configuration. A changed
generated configuration is accepted at installation completion only
after these checks. Do not reboot if installation fails, even if
some target files exist.

Inspect status; then explicitly request the trial:

```bash
sudo python3 scripts/manage_boot.py status
sudo python3 scripts/manage_boot.py trial
sudo grub-editenv /boot/grub/grubenv list
```

Verify saved_entry is still the fallback and next_entry is exactly the
target. Reboot manually. On the intended target, run:

```bash
sudo python3 scripts/manage_boot.py confirm-trial
```

This confirms the observed boot, not physical qualification. Managed
trials and promotion require stock policy without experimental ACS,
P2PDMA or power-cap arguments. Separately documented temporary
experimental tests must not be treated as managed stock-policy trials.
No automatic promotion is available.

## Qualification report and promotion

Before promotion, independently complete and review the boot, storage,
GPU, IOMMU, workload and fallback qualification gates. Include actual
logs, numerical HIP/RCCL checks where applicable, known-good boot/recovery
evidence and results for the tested configuration in your retained
qualification records. Do not claim PASS for tests not performed.

The manager accepts an operator-reviewed JSON receipt with exactly these
keys:

- schema: integer 1
- host: the exact host digest from status
- trial_boot: the exact trial_boot from status
- target: the entire target object from status, unchanged
- manifest_sha256: the exact package manifest digest from status
- gates: an object with exactly boot, storage, gpu, iommu, workload and
  fallback; each must be the string PASS
- operator_approval: JSON boolean true

The receipt is self-attested operator evidence, not cryptographic
hardware attestation or independent execution of the six gates. Keep
the complete evidence separately and review it before creating the receipt.
Do not publish the host identifier or private boot details. Protect the
receipt and obtain its approved SHA-256 from a trusted source.

Only from the observed trial boot, after approval:

```bash
sudo python3 scripts/manage_boot.py promote \
  --qualification-report /path/to/reviewed-receipt.json \
  --qualification-sha256 APPROVED_REPORT_SHA256
```

The manager checks receipt identity and digest, target metadata/holds,
current boot identity, boot files, generated configuration and saved
selection before updating grubenv. Both kernels remain installed.
Promotion does not reboot or establish an independent hardware PASS.
Verify the new default and perform controlled boot/recovery tests.

## Rollback and recovery

The legacy audit also applies to managed rollback, confirmation and
archival. The status action remains available for inspection. If a
legacy conflict cannot safely be retired, use manual console recovery
rather than bypassing the audit.

On a failed or interrupted operation, inspect the journal and GRUB
environment before rebooting. From a working supported kernel, request:

```bash
sudo python3 scripts/manage_boot.py rollback
```

This restores the exact recorded fallback as the saved selection and
clears the one-time selection; it refuses an unrelated saved/next entry
or altered fallback. It does not require the failed target to pass
verification and does not remove packages. Unresolved retry variables
or unsupported configuration require manual recovery. If the target is
running, reboot manually and confirm:

```bash
sudo python3 scripts/manage_boot.py confirm-rollback
```

If Linux is not reachable, use the recovery console and select the
recorded known-good advanced entry manually. Repair boot/package state
using the distribution's documented procedure; do not blindly restore
raw grubenv bytes, change unrelated variables, or remove the fallback.
After recovery, recheck the journal and actual boot selection. No
automatic recovery from a hung kernel, unbootable GRUB or power loss is
claimed. The journal and grubenv update are not a single disk transaction.

After confirmed rollback and resolution of incomplete dpkg state, archive
the journal to permit a new qualification run with a fresh ABI:

```bash
sudo python3 scripts/manage_boot.py archive
```

The original journal is retained as a uniquely named history file under
/var/lib/gfx1030-xgmi/boot. The installer will not overwrite an existing
ABI; archival does not remove any installed files.

## Regression and hardware gates

```bash
python3 tests/test-grub-policy.py
bash -n scripts/install-debs.sh
```

Synthetic tests exercise parsing, journal and workflow transitions with
mocked boot evidence. They do not run real GRUB commands or reboot.
The journal ownership test requires root or is skipped. Run on an
isolated disposable test host, never with untrusted checkout code.

Required real tests: inspect actual generated Ubuntu config and firmware
boot paths, consume a one-shot selection on the known-good kernel,
install an exact verified bundle, check the saved fallback after hooks,
boot a trial, test rejection of incomplete evidence, promote only
after qualification, roll back, and confirm both kernels still exist.
Test failed/interrupted writes, an unconsumed next_entry and failed trial
recovery with a console. Record all unavailable cases NOT TESTED.
