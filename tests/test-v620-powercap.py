#!/usr/bin/env python3
"""Compile the actual old/new power-limit getter and guarded setter with mocks.

This is a source-level test, not a kernel build or a physical SMU test.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATCH = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'patches/suite/v620-powercap-min-120W.patch'


def images(patch):
    old, new = [], []
    for line in patch.splitlines(keepends=True):
        if line.startswith(('--- ', '+++ ')):
            continue
        if line.startswith('@@ '):
            old.append([])
            new.append([])
        elif old and line.startswith((' ', '-', '+')):
            if line[0] != '+':
                old[-1].append(line[1:])
            if line[0] != '-':
                new[-1].append(line[1:])
    return [''.join(h) for h in old], [''.join(h) for h in new]


def extract(hunks, start, end):
    hits = [h for h in hunks if start in h and end in h]
    assert len(hits) == 1, (start, end)
    return start + hits[0].split(start, 1)[1].split(end, 1)[0]


old, new = images(PATCH.read_text())
marker = '/* Local experimental V620 range extension; no firmware or cap writes here. */\n'
getter = 'static int sienna_cichlid_get_power_limit('
end = '\nstatic void sienna_cichlid_get_smartshift_power_percentage('
original = extract(old, getter, end).replace(getter, 'static int original_getter(', 1)
modified = extract(new, marker, end)
assert '.set_power_limit = sienna_cichlid_v620_set_power_limit,' in ''.join(new)
assert 'bool v620_min_powercap_override;' in ''.join(new)
assert 'module_param_named(v620_min_powercap_120w, v620_min_powercap_120w, uint, 0444);' in modified

mocks = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
typedef uint32_t u32;
#define U32_MAX UINT32_MAX
#define CHIP_SIENNA_CICHLID 21
#define MP1_HWIP 1
#define IP_VERSION(a,b,c) (((a)<<16)|((b)<<8)|(c))
#define SMU_FEATURE_PPT_BIT 1
#define PPT_THROTTLER_PPT0 0
#define SMU_11_0_7_ODCAP_POWER_LIMIT 0
#define SMU_11_0_7_ODSETTING_POWERPERCENTAGE 0
#define module_param_named(name,value,type,perm)
#define MODULE_PARM_DESC(name,desc)
#define le32_to_cpu(x) (x)
#define dev_dbg(...) ((void)0)
#define dev_notice(...) (++notices)
struct pci_dev { unsigned vendor, device, subsystem_vendor, subsystem_device, vfs;
                 bool is_virtfn, untrusted, disconnected; };
struct amdgpu_device { struct pci_dev *pdev; unsigned asic_type, ip;
                      bool vf; struct {bool ac_power;} pm; void *dev; };
struct smu_11_0_7_overdrive_table { bool supported; };
struct smu_11_0_7_powerplay_table { struct {u32 min[1], max[1];} overdrive_table; };
struct smu_context { struct amdgpu_device *adev; bool pm_enabled, od_enabled;
    bool v620_min_powercap_override, ppt_enabled; u32 min_power_limit, max_power_limit;
    struct {void *power_play_table;} smu_table;
    struct smu_11_0_7_overdrive_table *od_settings; };
enum smu_ppt_limit_type { SMU_DEFAULT_PPT_LIMIT, SMU_FAST_PPT_LIMIT };
static unsigned notices, writes, last_limit;
static int query_error, set_error;
static u32 live_watts;
static uint16_t fallback[1];
#define GET_PPTABLE_MEMBER(field, ptr) (*(ptr)=fallback)
#define amdgpu_ip_version(a,b,c) ((a)->ip)
#define amdgpu_sriov_vf(a) ((a)->vf)
#define pci_num_vf(p) ((p)->vfs)
#define pci_dev_is_disconnected(p) ((p)->disconnected)
#define smu_cmn_feature_is_enabled(s,f) ((s)->ppt_enabled)
static bool sienna_cichlid_is_od_feature_supported(struct smu_11_0_7_overdrive_table *o, int cap) {
    (void)cap; return o->supported;
}
static int smu_v11_0_get_current_power_limit(struct smu_context *s, u32 *out) {
    (void)s; if (query_error) return query_error; *out=live_watts; return 0;
}
static int smu_v11_0_set_power_limit(struct smu_context *s, enum smu_ppt_limit_type t, u32 w) {
    (void)s; (void)t; ++writes; last_limit=w; return set_error;
}
'''
tests = r'''
static struct pci_dev pci;
static struct amdgpu_device adev;
static struct smu_11_0_7_overdrive_table od;
static struct smu_11_0_7_powerplay_table table;
static struct smu_context smu;
static void reset(void) {
    pci=(struct pci_dev){.vendor=0x1002,.device=0x73a1,.subsystem_vendor=0x1002,.subsystem_device=0x0e34};
    adev=(struct amdgpu_device){.pdev=&pci,.asic_type=CHIP_SIENNA_CICHLID,.ip=IP_VERSION(11,0,7),.pm={true}};
    od=(struct smu_11_0_7_overdrive_table){.supported=true};
    table=(struct smu_11_0_7_powerplay_table){.overdrive_table={{0},{0}}};
    smu=(struct smu_context){.adev=&adev,.pm_enabled=true,.ppt_enabled=true,
                            .smu_table={&table},.od_settings=&od};
    notices=writes=last_limit=0; query_error=set_error=0; live_watts=fallback[0]=250;
    v620_min_powercap_120w=0;
}
static void compare(bool extended) {
    u32 c,d,hi,lo,oc,odf,ohi,olo;
    assert(!original_getter(&smu,&oc,&odf,&ohi,&olo));
    assert(!sienna_cichlid_get_power_limit(&smu,&c,&d,&hi,&lo));
    assert(c==oc && d==odf && hi==ohi && lo==(extended?120:olo));
    assert(smu.v620_min_powercap_override==extended);
    assert(notices==(unsigned)extended && !writes);
    smu.min_power_limit=lo; smu.max_power_limit=hi;
}
static void eligible(void) { reset(); v620_min_powercap_120w=1; }
int main(void) {
    reset(); assert(v620_min_powercap_120w==0); compare(false);
    reset(); v620_min_powercap_120w=2; compare(false);
    eligible(); compare(true); assert(smu.min_power_limit==120 && smu.max_power_limit==250);
    u32 lo, hi; assert(!sienna_cichlid_get_power_limit(&smu,NULL,NULL,&hi,&lo));
    assert(lo==120 && hi==250 && notices==1 && !writes);
    eligible(); smu.od_enabled=true; table.overdrive_table.max[0]=10; compare(true); assert(smu.max_power_limit==275);
    eligible(); query_error=-EIO; compare(false);
    eligible(); pci.vendor=0x1234; compare(false);
    eligible(); pci.device=0x73ab; compare(false);
    eligible(); pci.subsystem_vendor=0x106b; compare(false);
    eligible(); pci.subsystem_device=0x0e35; compare(false);
    eligible(); adev.asic_type=0; compare(false);
    eligible(); adev.ip=IP_VERSION(11,0,11); compare(false);
    eligible(); adev.pdev=NULL; compare(false);
    eligible(); adev.vf=true; compare(false);
    eligible(); pci.is_virtfn=true; compare(false);
    eligible(); pci.vfs=1; compare(false);
    eligible(); pci.untrusted=true; compare(false);
    eligible(); pci.disconnected=true; compare(false);
    eligible(); adev.pm.ac_power=false; compare(false);
    eligible(); smu.pm_enabled=false; compare(false);
    eligible(); live_watts=300; compare(false);
    eligible(); live_watts=100; compare(false);
    eligible(); live_watts=0; compare(false);
    eligible(); table.overdrive_table.min[0]=101; compare(false);
    eligible(); smu.od_enabled=true; table.overdrive_table.max[0]=101; compare(false);
    eligible(); live_watts=5000; table.overdrive_table.min[0]=95; compare(false);
    eligible(); lo=250; assert(!sienna_cichlid_get_power_limit(&smu,NULL,NULL,NULL,&lo));
    assert(lo==250 && !smu.v620_min_powercap_override && !writes);
    eligible(); hi=249; lo=250; sienna_cichlid_v620_min_powercap_fix(&smu,true,250,0,0,&hi,&lo);
    assert(lo==250 && !smu.v620_min_powercap_override);
    eligible(); compare(true);
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,119)==-EINVAL && !writes);
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,0)==-EINVAL && !writes);
    assert(!sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,120));
    assert(writes==1 && last_limit==120);
    set_error=-EIO; assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,249)==-EIO);
    assert(writes==2 && last_limit==249);
    set_error=0; smu.ppt_enabled=false;
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,120)==-EOPNOTSUPP && writes==2);
    smu.ppt_enabled=true; pci.vfs=1;
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,120)==-EOPNOTSUPP && writes==2);
    pci.vfs=0; adev.pm.ac_power=false;
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,120)==-EOPNOTSUPP && writes==2);
    adev.pm.ac_power=true; pci.disconnected=true;
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,120)==-EOPNOTSUPP && writes==2);
    pci.disconnected=false; smu.min_power_limit=200;
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,120)==-EINVAL && writes==2);
    smu.min_power_limit=120; smu.max_power_limit=200;
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,249)==-EINVAL && writes==2);
    smu.max_power_limit=250; assert(!sienna_cichlid_v620_set_power_limit(&smu,SMU_DEFAULT_PPT_LIMIT,250));
    assert(writes==3 && last_limit==250);
    /* Unextended stock paths delegate unchanged; generic/firmware checks
     * are outside this mocked backend and must still run in the kernel. */
    reset(); set_error=-EOPNOTSUPP;
    assert(sienna_cichlid_v620_set_power_limit(&smu,SMU_FAST_PPT_LIMIT,120)==-EOPNOTSUPP && writes==1);
    puts("V620 opt-in, stock range, identity, SMU failure and below-stock setter mock tests PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    c = tmp / 'v620.c'
    exe = tmp / 'v620'
    c.write_text(mocks + original + modified + tests)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=undefined', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
