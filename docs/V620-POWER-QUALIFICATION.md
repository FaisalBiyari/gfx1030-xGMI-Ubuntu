# Correction 5 — V620 power-limit qualification

Status: experimental, unreleased development source. Historical release
binaries retain their original automatic range extension. The 120 W
minimum is not yet hardware-qualified on this implementation.

## Scope and activation

The local change is disabled by default. A controlled trial boot can
request the experimental range using:

```text
amdgpu.v620_min_powercap_120w=1
```

Only the value 1 enables it; other accepted numeric values leave it off.
The module parameter is read-only (0444) after load. It applies to each
matching, eligible device initialized by that driver, not to a particular
BDF selected by the parameter. For a first test, use one qualified card
on a dedicated system, not an entire production GPU fleet.

Eligibility requires the exact PCI tuple 1002:73a1:1002:0e34, Sienna
Cichlid ASIC and MP1 IP 11.0.7, enabled SMU power management, AC power,
no AMDGPU or PCI VF identity, no active VFs, and no untrusted or
disconnected endpoint. A live SMU current-PPT query must succeed;
both range outputs must be available. Only a computed stock 250 W
minimum with a coherent, representable upper bound and valid percentage
arithmetic is extended. Otherwise the original range remains unchanged.
This is intentionally narrower than the historical patch.

Only the lower bound is changed. Current, default and maximum limits
are untouched by the range extension. There is no automatic cap write,
firmware table modification, voltage or fan change, or thermal-protection
override. The existing firmware setter remains authoritative. For an
extended SMU context, subsequent requests below 250 W are additionally
checked against current device eligibility, the PPT feature and the
120 W floor and cached range. These checks do not restore an already
applied cap if eligibility later changes. Firmware acceptance of a
command does not prove stable operation.

Full-device VFIO is not automatically excluded by PCI identity checks,
but host power-management ownership and physical operating conditions
cannot be established inside a guest. Do not opt in on shared hardware
or in a VM without explicit host-owner qualification. Initial physical
qualification is bare metal.

## Read-only baseline

Use a maintenance window, recovery console and known-good kernel.
Confirm cooling, power supplies and airflow are appropriate for passive
V620 cards. Stop GPU workloads before changing boot configuration.
Record exact PCI identities, VBIOS/SMU firmware, driver and kernel
versions, ambient temperature and available thermal telemetry.

```bash
uname -r
cat /proc/cmdline
lspci -Dnnk
for d in /sys/bus/pci/devices/*; do
  [ "$(cat "$d/vendor")" = 0x1002 ] || continue
  [ "$(cat "$d/device")" = 0x73a1 ] || continue
  printf '\n%s subsystem=%s:%s\n' "${d##*/}" \
    "$(cat "$d/subsystem_vendor")" "$(cat "$d/subsystem_device")"
  for h in "$d"/hwmon/hwmon*; do
    [ -d "$h" ] || continue
    for a in name power1_cap_min power1_cap_max power1_cap_default power1_cap; do
      if [ -r "$h/$a" ]; then printf '%s=' "$a"; cat "$h/$a"; fi
    done
  done
done
```

The standard hwmon power-cap attributes use microwatts (250 W =
250000000, 120 W = 120000000). Do not treat these configured limits
as measured board or wall power.

Compare the known-good baseline with the development kernel without
the parameter. Then use an isolated temporary trial boot with the
parameter, retaining the original kernel and not persisting settings.
Check /sys/module/amdgpu/parameters/v620_min_powercap_120w and the
kernel log for the experimental extension notice. Verify the current,
default and maximum values did not change merely by enabling it.

## Source and physical gates

```bash
(cd patches && sha256sum -c SHA256SUMS)
python3 tests/test-v620-powercap.py
bash -n scripts/build-kernel.sh
```

The test compiles extracted original and patched getter and setter
logic against mock PCI and SMU objects. It does not execute kernel
module parsing or physical firmware transactions. Build the exact
pinned Ubuntu 7.0.0-44.44 source in a fresh workspace; retain build logs.

| Case | Required result |
|---|---|
| Parameter absent or 0 | Stock range; no automatic cap write |
| Numeric value other than 1 | Stock range |
| Eligible reference board with coherent stock 250 W minimum | Experimental 120 W minimum only |
| Different identity, ASIC, SMU IP, VF or active VFs | Stock range |
| Failed live SMU query, unexpected minimum, invalid range | No extension |
| Below 120 W requested on extended context | Rejected before firmware setter (mock test; no live out-of-range writes required) |
| PPT disabled or eligibility lost | Below-stock request rejected |
| Valid below-stock request and firmware error | Error propagated, no bypass |
| Mixed V620 and other GPU models | No range extension on other models |
| Reset, cold/warm boot and resume | Verify restored or changed limits; no automatic promotion |

After baseline and owner approval, a qualified operator may validate
one device at a time at conservative, progressively reduced caps within
its reported range. Record each requested limit and firmware readback,
actual telemetry, temperature (including hotspot and memory when
available), throttling, fan/airflow state, errors and numerical workload
correctness. Stop on instability, unexpected readings, resets, loss of
telemetry, or failure to restore the stock cap. Do not disable cooling
or safety protections. Do not automate writes to every device or force
an unsupported limit. A 120 W reported floor is not proof that 120 W
is accepted by firmware or stable for a particular workload.

Only after single-device qualification should mixed-device and
multi-V620 tests proceed. Measure power at the board and wall as
applicable, and compare throughput and numerical integrity under
equivalent conditions. Do not infer electrical savings from the cap.

## Rollback and limitations

Before leaving a trial, restore the recorded stock cap through the
ordinary supported power-management interface if a cap was changed,
then verify readback. If restoration or telemetry fails, stop workloads
and follow the hardware recovery procedure. Remove temporary options
and return to the known-good kernel; recheck actual cap after reboot.
Module reload, firmware reset and power-cycle behavior are not assumed
to restore settings. Do not persist settings until qualified.

No full kernel compilation, actual SMU acceptance, thermal or lifecycle
testing is implied by the mock suite. The patch does not enforce an
electrical budget and does not guarantee a particular wattage.
Record missing configurations as NOT TESTED.
