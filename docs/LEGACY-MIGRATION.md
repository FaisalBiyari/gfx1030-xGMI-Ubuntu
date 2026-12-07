# Correction 10 — Retire legacy installers and systemd automation

Status: unreleased development source. The synthetic migration tests pass;
real migration on Ubuntu 26.04 with a running systemd manager and GRUB
remains to be qualified. Use a maintenance console, verified backup and
known-good recovery path. Do not reboot during an unresolved migration.

## Supported workflow

There is one maintained build/install/boot workflow:

| Task | Entry point |
|---|---|
| Inspect known old automation | `python3 scripts/legacy_policy.py --check-clean` |
| Build the pinned development kernel | `bash scripts/build-kernel.sh` |
| Verify the exact approved bundle | `python3 scripts/package_integrity.py verify ...` |
| Qualify the known-good saved boot entry | `python3 scripts/manage_boot.py probe`, then `confirm-baseline` after the observed boot |
| Install the approved bundle | `bash scripts/install-debs.sh --manifest-sha256 TRUSTED_SHA256 --abi 4345 /path/to/debs` |
| Schedule/confirm trial, promote, roll back | `python3 scripts/manage_boot.py` with the appropriate explicit action |
| Inspect ACS and prepare optional native trial evidence | `bash scripts/configure-gpu-p2p.sh --report`, then the documented plan/verify procedure |

Run privileged actions from a reviewed, trusted checkout. See
[package qualification](PACKAGE-QUALIFICATION.md),
[GRUB qualification](GRUB-QUALIFICATION.md),
[IOMMU qualification](IOMMU-QUALIFICATION.md) and
[ACS qualification](ACS-QUALIFICATION.md) for the complete prerequisites,
commands and physical qualification gates. This table is not an
installation recipe by itself.

The filename `patches/suite/MacPro2019LocalAI-AllInOne-v07.sh` now contains
only an inert retirement notice; every invocation exits 2 without
delegating to another script. The original implementation is retained in
Git history, not as an executable alternative. Historical releases and
their binaries are unchanged and are not eligible for this development
installer. Do not run an older installer or retrieve a historical helper
to migrate to the current workflow.

No project systemd service, timer, path or socket is installed or enabled
by the maintained workflow. Do not wrap confirmation or promotion in an
automatic boot service. The operator must verify boot identity and
qualification evidence explicitly. This does not disable Ubuntu's ordinary
kernel package hooks or unrelated system services.

## Discover legacy state before making changes

The old v07 workflow generated a first-boot verifier able to change
/etc/default/grub, regenerate GRUB, clear next_entry, automatically
promote the kernel or restore an old configuration. The old bare-metal
P2P release notes also referred to bare-p2p.service, but the historical
tracked tree does not supply a maintained unit or complete removal recipe.
Treat local copies and variants as unqualified; do not assume their
contents from their name.

Known artifacts include:

- macpro2019localai-postboot-verify.service and related instances,
  activation links and drop-ins;
- /usr/local/sbin/macpro2019localai-postboot-verify;
- /var/lib/macpro2019localai/pending.conf;
- bare-p2p.service, related activation units, and known bare-p2p helper
  filenames under /usr/local/sbin or /usr/local/bin;
- /etc/default/grub.d/gfx1030-xgmi-p2p.cfg;
- legacy logs, manifests, inventory files and GRUB backups under
  /var/lib/macpro2019localai (keep these as historical evidence).

The new audit uses the live system manager's unit path, loaded units,
cached definition properties and queued jobs, plus known system unit
directories, symlinks, drop-ins and literal helper references. A disabled
unit file or dangling known legacy link still blocks migration. A direct
mask is accepted only where other known conflicting artifacts are absent.
An unreachable manager, ambiguous or unreadable evidence causes refusal.
No code from a discovered unit or helper is executed by the audit.

```bash
sudo python3 scripts/legacy_policy.py --check-clean
sudo systemctl list-units --all --full --no-pager
sudo systemctl list-unit-files --no-pager
sudo systemctl list-jobs --no-pager
sudo systemctl show macpro2019localai-postboot-verify.service bare-p2p.service \
  -p LoadState -p ActiveState -p SubState -p UnitFileState -p FragmentPath \
  -p DropInPaths -p ExecStart -p ExecStop -p Triggers -p TriggeredBy
sudo systemctl cat macpro2019localai-postboot-verify.service bare-p2p.service
cat /proc/cmdline
sudo grub-editenv /boot/grub/grubenv list
```

A missing unit can produce a nonzero exit status from cat/show; inspect
that result rather than treating absence as proof of a clean host.
Review all units found by the audit, including aliases and activation
dependencies. Inspect actual files as data, not by sourcing them.
Independently check running helper processes, cron, rc.local, udev rules,
package hooks, custom generators and other local automation. The scanner
is deliberately conservative and cannot resolve arbitrary scripts,
renamed helper copies, dynamically computed commands or all races.
A clean result means no known conflict detected, not complete attestation.

## Controlled retirement

1. Stop new workloads and maintenance activity. Verify console access
   and ensure the running kernel and an independent recovery boot path
   remain available. Review the old verifier's logs and any pending
   configuration, current GRUB files and actual boot environment.
   Preserve copies securely outside systemd's unit search paths, GRUB
   source directories and executable helper locations. Do not source
   pending.conf or blindly restore any old backup.
2. If a legacy unit, helper process or job is active, do not blindly
   stop it or reboot. The old verifier might be updating GRUB or
   initramfs. Determine whether it has completed, what its stop hooks
   do, and how to recover safely. Resolve partial operations before
   removing their activation mechanism. If safe quiescence cannot be
   established, recover manually with the maintenance console.
3. Only after confirming inactivity and reviewing the actual unit
   ownership and stop/activation hooks, disable the verified legacy
   activation units and retire their unit files, aliases, enablement
   links, drop-ins and helper files to protected archival storage.
   For example, on a host where the exact legacy verifier is confirmed
   to be inactive and safe to disable:
   `sudo systemctl disable macpro2019localai-postboot-verify.service`.
   Do not apply that command blindly to unrelated units. Do not use
   disable --now, forceful deletion, broad wildcards or recursive
   removal of systemd directories. Do not edit or remove a
   distribution-owned unit without establishing the correct package
   management procedure. A mask by itself is insufficient if the
   underlying legacy definition or helper remains.
4. Preserve and then retire pending.conf after understanding its state.
   Retain old completed/failed logs and backups as evidence; they do
   not qualify the new journal. Reload the system manager after approved
   unit changes (`sudo systemctl daemon-reload`); recheck its loaded
   units, jobs and activation paths. Generators can recreate units:
   review and retire their actual source if necessary. Do not clear
   systemd failure state indiscriminately.
5. Review and retire the old persistent ACS drop-in and unqualified
   IOMMU, P2PDMA and V620 parameters using the respective guides.
   Review the actual saved/default and next boot selections; resolve
   any old pending trial from the recovery console. Do not blindly
   unset next_entry or restore a legacy GRUB backup. Regenerate GRUB
   only through the distribution procedure after the operator has
   reviewed the actual boot configuration. Do not change unrelated
   flags or delete working kernels. Establish a known-good clean boot.
6. Rerun the audits below. Start a fresh known-good probe only after
   successful migration. Do not fabricate a new boot journal from old
   pending or completed state.

```bash
sudo python3 scripts/legacy_policy.py --check-clean
sudo python3 scripts/iommu_policy.py --check-install
sudo bash scripts/configure-gpu-p2p.sh --check-clean
sudo python3 scripts/manage_boot.py status
```

The package installer and boot manager independently refuse known legacy
conflicts. The native ACS report/plan/verify path also requires a clean
legacy audit. The ACS --check-clean mode separately checks boot sources.
The boot manager's status action remains available for inspection.
A conflict also blocks managed rollback; if the legacy mechanism or
system manager cannot be safely retired, use manual recovery with the
recorded fallback and the GRUB qualification guide. Never bypass the
audit by suppressing errors.

## Regression and migration qualification

```bash
python3 tests/test-legacy-policy.py
python3 tests/test-grub-policy.py
python3 tests/test-acs-policy.py
python3 tests/test-iommu-policy.py
python3 tests/test-package-integrity.py
bash -n scripts/install-debs.sh
bash -n patches/suite/MacPro2019LocalAI-AllInOne-v07.sh
```

Synthetic tests cover known artifacts, inactive definitions, activation
links, direct masks, loaded units/jobs, aliases, cached helper commands,
unreadable or ambiguous evidence and refusal before boot operations.
The old installer is executed only as the inert stub. No real systemd
or GRUB modifications are made by these tests.

Use a disposable Ubuntu 26.04 installation to qualify the actual
systemd output format, unit search paths, loaded/queued states, clean
baseline, legacy retirement and subsequent fallback probe. Verify that
unrelated services and boot entries are preserved. Test interrupted
retirement and manual recovery without relying on production hardware.
Capture before/after evidence, actual unit states, boot files and
numerical GPU qualification separately. Mark unperformed cases NOT
TESTED. No automatic service deletion, promotion or reboot is provided.
