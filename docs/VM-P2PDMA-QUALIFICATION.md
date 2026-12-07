# Correction 3 — VM P2PDMA qualification

**Status:** unreleased development kernel, ABI 4345. The v1.3.0 and
earlier release binaries retain their historical behavior. This guide
does not certify any physical configuration.

## Policy and eligibility

The additional guest host-bridge exception is disabled by default. It
only applies when ordinary Linux host-bridge checks reject the route.
Upstream-approved PCIe paths and XGMI paths are independent.

| Candidate | Vendor:device | Subsystem requirement |
|---|---|---|
| Reference Radeon Pro V620 | 1002:73a1 | 1002:0e34 |
| Radeon Pro W6800X / Duo | 1002:73ab | Apple 106b; exact subsystem device |
| Radeon Pro W6900X | 1002:73a2 | Apple 106b; exact subsystem device |

Both devices must be distinct, registered, connected, trusted PCIe
display endpoints without active SR-IOV VFs or VF identity. They must
share a guest host bridge. Only detected x86 KVM guests qualify.
These are guest-visible checks, not proof of physical passthrough,
host ownership, routing, DMA permissions or isolation.

## Host-side prerequisites

Before enabling any exception, the host operator must document and
approve each physical peer pair. Use a dedicated trusted test guest,
maintenance window, recovery console and known-good boot entry.

- Map physical BDFs and complete PCI identities to the guest assignment.
  For MPX fabric, keep all physical hive members in one guest.
- Confirm exclusive ownership, all relevant functions, actual IOMMU
  groups and every member of each affected group. Confirm the host
  VFIO/iommufd mappings support the required peer BAR access.
- Check physical switch/root-complex topology, ACS state and isolation
  from unrelated devices and other guests. A common virtual bridge
  does not demonstrate a physical peer route.
- Keep the host isolation policy. Do not weaken ACS, IOMMU or reset
  protections merely to pass a test. If evidence is incomplete, leave
  the local exception disabled.
- Capture the exact host and guest kernels, hypervisor version, firmware,
  assignment configuration, guest BAR ranges and ROCm version. Record
  a known-good baseline without the local exception.

Read-only evidence on host and guest, where applicable:

```bash
uname -r
cat /proc/cmdline
lspci -Dnnk
lspci -Dtv
sudo lspci -Dvv
sudo journalctl -k -b --no-pager
```

Follow [IOMMU qualification](IOMMU-QUALIFICATION.md) on the intended
Ubuntu guest and independently review the host configuration.
A virtual IOMMU is not mandatory for full-device VFIO assignment.
Translated default DMA (`iommu=nopt`) does not prohibit VFIO; never
enable unsafe interrupt or no-IOMMU settings to obtain a peer route.
The guest audit does not attest host device isolation.

On Proxmox also capture the VM configuration and the host IOMMU-group
membership. Keep logs local or redact private infrastructure details
before sharing.

## Explicit guest boot option

After the host checklist passes, each independently qualified unordered
pair may be specified once using the exact **guest** identities:

`p2pdma_vm_pair=dddd:bb:dd.f@vvvv:dddd:ssss:iiii,dddd:bb:dd.f@vvvv:dddd:ssss:iiii`

Before @ is the PCI domain:bus:slot.function; after @ are vendor,
device, subsystem vendor and subsystem device. Use exactly four/two/
two/one hexadecimal digits for the BDF and four per PCI ID. The comma
separates endpoints. No wildcards or ranges are accepted.

Example only (hypothetical guest BDFs, not a qualified pair):

```text
p2pdma_vm_pair=0000:01:00.0@1002:73a1:1002:0e34,0000:02:00.0@1002:73a1:1002:0e34
```

Read the actual guest identities:

```bash
for d in /sys/bus/pci/devices/*; do
  [ "$(cat "$d/vendor")" = 0x1002 ] || continue
  case "$(cat "$d/class")" in
    0x03*) printf '%s %s:%s:%s:%s\n' "${d##*/}" \
      "$(cat "$d/vendor")" "$(cat "$d/device")" \
      "$(cat "$d/subsystem_vendor")" "$(cat "$d/subsystem_device")";;
  esac
done
```

Remove the 0x prefixes when transcribing the PCI IDs. Do not automatically
generate all pairs from this listing.

Use a temporary GRUB command-line edit on the development kernel in a
controlled trial boot. Repeat the option only for independently approved
pairs; each includes both directions. The policy allows up to 32 pairs,
subject to the boot-command-line length limit. Verify the complete
received command line and the exact bound-pair count. Large configurations
may need separate trial subsets. Do not rely on truncated input.

Malformed, duplicate (including reversed), unresolved or ineligible
entries reject the entire local policy. Pairs bind at late init to
referenced PCI device objects, not reusable BDFs. Check the kernel log
for "VM pair bound:" for each intended pair and absence of
"VM pair policy rejected". These messages do not prove correct DMA.
The native-host legacy force option is not a substitute in a detected
guest; see [native P2PDMA qualification](BARE-P2PDMA-QUALIFICATION.md)
for the hardened native-only policy introduced by Correction 4.

## Source and build gates

```bash
(cd patches && sha256sum -c SHA256SUMS)
python3 tests/test-iflb.py
python3 tests/test-pci-series.py
python3 tests/test-p2pdma-vm.py
bash -n scripts/build-kernel.sh
```

Build the exact pinned Ubuntu source 7.0.0-44.44 in a fresh workspace.
Keep the complete build log and provenance. The VM tests compile
extracted C with mock PCI objects, not a real kernel or DMA path.
Installer/GRUB safety is a separate correction. Installation never applies
ACS overrides, and the native planner refuses guests. Retire earlier
persistent overrides using the [ACS migration guide](ACS-QUALIFICATION.md).
Do not automatically promote a trial kernel.

## Physical test matrix

| Case | Required observation |
|---|---|
| No guest pair option | No local exception; upstream paths unchanged |
| Valid pair plus third eligible GPU | Only explicit pairs granted; no transitive grant |
| Wrong identity, missing endpoint, duplicate, self-pair, malformed syntax | Entire local policy rejected |
| Native boot or non-KVM | No local guest grant |
| VF, active VFs, untrusted or non-display endpoint | No local guest grant |
| Different virtual host bridges | No local guest grant |
| Legacy force flag in detected guest | No additional native-host grant |
| Upstream-approved path | Preserved without local exception |
| MPX XGMI path | Independent fabric qualification |
| Warm/cold boot and VM stop/start | Reconfirm ownership, binding and transfers |
| Replacement at same guest BDF | No inherited local grant (disposable test environment only) |

For every approved pair, test deterministic HIP peer copies in both
directions with content comparison, error and synchronization checks.
Cover applicable SM/SDMA and read/write paths; distinguish peer DMA from
host staging with profiling evidence. Record numerical RCCL correctness
separately from bandwidth. Check GPU faults, IOMMU errors, resets and
unrelated devices. Do not attempt DMA to another guest or unassigned
device to test negative cases. Accessibility or bandwidth alone is
insufficient. Existing generic verifiers are diagnostic, not authorization.

## Lifecycle limits and rollback

The new exception is not cached by BDF, but existing DMA mappings are
not revoked by this patch. No live migration, hotplug, rebind, dynamic
VF or cross-VM operation is qualified. Hypervisor detection is not
attestation; hidden hypervisor identity is unsupported. Late binding may
occur after built-in driver probes; qualify both built-in and modular
driver ordering. A fresh attach may be necessary.

Stop workloads before changes; reboot and requalify. Remove temporary
pair options at the next boot and return to the known-good kernel if
any check fails. Inspect earlier global ACS/IOMMU/force settings; this
patch does not clean them up. Do not persist options or promote until
boot/rollback and physical gates pass.

Mark unavailable configurations NOT TESTED, not PASS. The physical
qualification and full pinned-kernel build remain pending.
