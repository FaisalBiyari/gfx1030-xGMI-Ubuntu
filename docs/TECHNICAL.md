# Technical notes

## 1. XGMI hive for Sienna Cichlid (IFLB)

Dual-die Navi 21 cards (Radeon Pro W6800X/W6900X Duo) expose each die as a
separate PCI function interconnected by Infinity Fabric. Mainline amdgpu
enables hive logic only for datacenter parts, so on the stock kernel each die
operates in isolation: no peer access and no fabric links reported.

Two files restore the path for GC IP 10.3.0:

- `drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c` — sets `adev->gmc.xgmi.supported`
  when `amdgpu_ip_version(adev, GC_HWIP, 0) == IP_VERSION(10, 3, 0)`.
- `drivers/gpu/drm/amd/amdgpu/gfxhub_v2_1.c` — populates `fb_start`/`fb_end`
  in the VMhub (the framebuffer aperture used for peer addressing) and
  restores `gfxhub_v2_1_get_xgmi_info()`, which reads
  `GCMC_VM_XGMI_LFB_CNTL` to determine node id, hive size and link segment size.

Result: all dies enumerate into one hive
(`XGMI: node 0 of 4-node hive detected`, one line per die), which is the
foundation ROCm peer access and tensor-parallel runtimes use.

## 2. 32 GiB Resizable BAR behind PCIe switches

Each die reserves a 32 GiB prefetchable framebuffer BAR. The Ubuntu 26.04
kernel carries upstream commit `3958bf16e2fe` ("PCI: Stop over-estimating
bridge window size"), which accumulates child sizes in `pbus_size_mem()` as:

```c
size += max(r_size, align);
```

For leaf BARs this is exact. For child *bridge windows* — whose size is
arbitrary while their alignment is that of the largest BAR downstream — the
resulting window is under-sized, and descending-alignment placement leaves
holes. Concrete case: two child windows of `32 GiB + 2 MiB` with 32 GiB
alignment require a 96 GiB span; the kernel reserves 64 GiB. The second die of
every Duo then fails deterministically:

```
pci 0000:XX:00.0: bridge window [mem size 0x180200000 64bit pref]: can't assign; no space
```

The suite applies the corrective line:

```c
size += ALIGN(r_size, align);
```

This is a no-op for leaf BARs and restores correct span reservation for
children with non-integral alignment. It accompanies 10 individually merged
upstream PCI resource fixes collected in `patches/upstream/`
(verified-applied or already present at build time; see `AGENT.md` for the
full provenance chain).

## 3. Package normalization

- Custom ABI numbering: `4000 + stock ABI number` (e.g. stock `-44` becomes
  `-4044`), keeping package names distinct from archive packages while
  preserving apt metadata conventions.
- The generated `linux-modules` package depends on archive packages built only
  for the stock ABI (`linux-main-modules-zfs-<abi>`,
  `linux-main-modules-v4l2loopback-<abi>`). These cannot exist for a custom
  ABI; the published modules package strips both, leaving `wireless-regdb`.
- Builds are performed with `KBUILD_BUILD_USER=builder` and
  `KBUILD_BUILD_HOST=localhost` so no build-machine identity is embedded in
  the kernel banner.

## 4. VFIO / virtualization behavior

- Under VFIO passthrough the 32 GiB aperture may appear as **Region 0**
  instead of Region 1 on bare metal, depending on host-side BAR sizing;
  `verify-kernel.sh` accepts the largest 64-bit prefetchable region.
- With `rombar=0` (recommended for passthrough), the guest logs
  `ROM [??? ...]: can't assign; bogus alignment` per device. This is
  cosmetic and independent of the bridge-window fix.
- On Proxmox hosts, PVE kernels based on the same defective sizing must be
  avoided until the upstream fix lands; pin the host to a 6.x PVE kernel and
  run this kernel in the guest.

## 5. GPU peer-to-peer over PCIe switches (ACS selection)

For GPUs that share a PCIe switch but have no Infinity Fabric link between
them (e.g. Radeon Pro V620 multi-GPU configurations), ACS redirection forces
peer transactions upstream to the root complex and back down. Disabling ACS
redirection on those bridges lets the switch take the direct path.

`scripts/configure-gpu-p2p.sh` — invoked by `install-debs.sh` by default —
discovers eligible bridges (>= 2 same-vendor GPUs in a subtree with no
unrelated endpoints, no active SR-IOV VFs, no VFIO ownership) and writes
`pci=disable_acs_redir=<BDF list>` through the GRUB drop-in
`/etc/default/grub.d/gfx1030-xgmi-p2p.cfg`. Topologies with no qualifying
bridges (per-slot root ports, virtual machines) are a no-op.

ACS redirection lowers PCIe isolation on the selected bridges; the discovery
deliberately excludes any bridge shared with storage, networking or
Thunderbolt functions, and the setting must never be used with untrusted VFIO
guests on the affected fabric. ACS steering makes P2P possible; it is not
proof of correct peer transfers (verify with `rocm-smi --showtopo` and a
peer bandwidth test).

## 6. V620 minimum power limit floor

The V620 reference board's VBIOS declares 250 W as the *minimum* power
limit; the driver trusts that value, so `power1_cap` writes below 250 W are
rejected with `EINVAL` even though the SMU accepts down to 120 W. The suite
patches `sienna_cichlid_get_power_limit()` to clamp the reported minimum to
120 W — and only for the exact 4-tuple PCI match `1002:73a1:1002:0e34`
(AMD V620 reference board). No VBIOS, `pp_table` or `pp_features` access;
other boards execute the original code path unchanged. The kernel change
only opens the writable range; applying an actual cap remains a userspace
decision (`/sys/class/hwmon/*/power1_cap`).
