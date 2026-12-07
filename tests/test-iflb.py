#!/usr/bin/env python3
"""Compile the actual IFLB patch additions with a mock register interface.

This is a unit test, not a Linux kernel build or a physical fabric test.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import sys

PATCH = Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).resolve().parents[1] / 'patches/suite/iflb-xgmi-hive.patch'
added = '\n'.join(line[1:] for line in PATCH.read_text().splitlines()
                  if line.startswith('+') and not line.startswith('+++ '))


def block(start, end):
    assert added.count(start) == 1, start
    tail = added.split(start, 1)[1]
    assert end in tail, end
    return tail.split(end, 1)[0]


eligibility = block('/* MacPro2019LocalAI IFLB: only Apple Navi21 MPX candidates. */\n', '\n\tadev->gmc.real_vram_size')
geometry = 'static int gfxhub_v2_1_get_xgmi_info' + block('static int gfxhub_v2_1_get_xgmi_info', '\nconst struct amdgpu_gfxhub_funcs')
membership = block('/* Apple fabric must not merge inconsistent nodes into one PSP hive. */\n', '\n\ttop_info =')
same_end = '\n\t\tadev->gmc.xgmi.hive_id == bo_adev->gmc.xgmi.hive_id);'
same_hive = block('/* A numeric ID alone is not enough after failed Navi21 registration. */\n', same_end) + same_end
source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
typedef uint32_t u32;
typedef uint64_t u64;
#define U32_MAX UINT32_MAX
#define CHIP_SIENNA_CICHLID 1
#define GC_HWIP 0
#define IP_VERSION(a,b,c) ((a)*10000+(b)*100+(c))
#define AMD_IP_BLOCK_TYPE_PSP 1
#define GCMC_VM_FB_LOCATION_BASE__FB_BASE_MASK 0xffffffU
#define GCMC_VM_FB_LOCATION_TOP__FB_TOP_MASK 0xffffffU
#define GCMC_VM_XGMI_LFB_CNTL_PF_MAX_REGION(x) (((x)>>4)&15U)
#define GCMC_VM_XGMI_LFB_CNTL_PF_LFB_REGION(x) ((x)&15U)
#define GCMC_VM_XGMI_LFB_SIZE_PF_LFB_SIZE(x) ((x)&0x1ffffU)
#define REG_GET_FIELD(x, r, f) r##_##f(x)
#define RREG32_SOC15(a,b,r) (regs[r])
enum { mmGCMC_VM_XGMI_LFB_CNTL, mmGCMC_VM_XGMI_LFB_SIZE,
       mmGCMC_VM_FB_LOCATION_BASE, mmGCMC_VM_FB_LOCATION_TOP };
static u32 regs[4];
struct pci { unsigned vendor, device, subsystem_vendor; };
struct amdgpu_device {
    unsigned asic_type, ip; bool vf, psp; void *dev, *hive;
    struct pci *pdev;
    struct { struct { bool supported; unsigned num_physical_nodes, physical_node_id;
                      u64 node_segment_size, hive_id, node_id; } xgmi;
             u64 fb_start, fb_end; } gmc;
};
#define amdgpu_sriov_vf(a) ((a)->vf)
#define amdgpu_ip_version(a,b,c) ((a)->ip)
#define amdgpu_device_ip_get_ip_block(a,b) ((a)->psp)
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
static bool amdgpu_use_xgmi_p2p = true;
struct mock_list { struct amdgpu_device **items; unsigned count; };
struct mock_hive { unsigned number_devices; struct mock_list device_list; };
#define atomic_read(p) (*(p))
#define list_for_each_entry(pos,head,member) \
    for (unsigned i=0; i<(head)->count && ((pos)=(head)->items[i],true); i++)
static void eligible(struct amdgpu_device *adev) {
''' + eligibility + '\n}\n' + geometry + r'''
static bool same(struct amdgpu_device *adev, struct amdgpu_device *bo_adev) {
''' + same_hive + r'''
}
static int admit(struct amdgpu_device *adev, struct mock_hive *hive) {
    struct amdgpu_device *tmp_adev;
    int ret=0;
''' + membership + r'''
    return 0;
iflb_bad_hive:
    return ret;
}
static struct pci apple = { 0x1002, 0x73ab, 0x106b };
static struct amdgpu_device device(void) {
    return (struct amdgpu_device){ .asic_type=1, .ip=IP_VERSION(10,3,0),
                                  .psp=true, .pdev=&apple };
}
static void setup(unsigned count, unsigned node, unsigned seg, unsigned base, unsigned top) {
    regs[0]=((count-1)<<4)|node; regs[1]=seg; regs[2]=base; regs[3]=top;
}
static void invalid(struct amdgpu_device d) {
    eligible(&d);
    assert(gfxhub_v2_1_get_xgmi_info(&d)==-EINVAL);
    assert(!d.gmc.xgmi.num_physical_nodes && !d.gmc.xgmi.physical_node_id &&
           !d.gmc.xgmi.node_segment_size && !d.gmc.fb_start && !d.gmc.fb_end);
}
int main(void) {
    struct amdgpu_device d = device(), e;
    eligible(&d); assert(d.gmc.xgmi.supported);
    apple.device=0x73a2; d=device(); eligible(&d); assert(d.gmc.xgmi.supported);
    apple.device=0x73a1; d=device(); eligible(&d); assert(!d.gmc.xgmi.supported);
    apple.device=0x73bf; d=device(); eligible(&d); assert(!d.gmc.xgmi.supported);
    apple.device=0x73ab; apple.subsystem_vendor=0x1002; d=device(); eligible(&d); assert(!d.gmc.xgmi.supported);
    apple.subsystem_vendor=0x106b; d=device(); d.vf=true; eligible(&d); assert(!d.gmc.xgmi.supported);
    d=device(); d.ip=IP_VERSION(10,3,2); eligible(&d); assert(!d.gmc.xgmi.supported);
    d=device(); d.asic_type=2; eligible(&d); assert(!d.gmc.xgmi.supported);
    d=device(); eligible(&d); setup(1,0,0,0,0); assert(!gfxhub_v2_1_get_xgmi_info(&d)); assert(!d.gmc.xgmi.supported);
    for (unsigned count=2; count<=4; count++) for (unsigned node=0;node<count;node++) {
        d=device(); eligible(&d); setup(count,node,2048,8,8+count*2048-1);
        assert(!gfxhub_v2_1_get_xgmi_info(&d));
        assert(d.gmc.xgmi.num_physical_nodes==count && d.gmc.xgmi.physical_node_id==node);
        assert(d.gmc.xgmi.node_segment_size==(32ULL<<30));
        assert(d.gmc.fb_start==(8ULL<<24));
        assert(d.gmc.fb_end==((8ULL+count*2048)<<24)-1);
    }
    setup(2,2,2048,0,4095); invalid(device());
    setup(5,0,2048,0,10239); invalid(device());
    setup(2,0,0,0,4095); invalid(device());
    setup(2,0,2048,100,99); invalid(device());
    setup(2,0,2048,0,4094); invalid(device());
    for (unsigned i=0;i<4;i++) { setup(2,0,2048,0,4095); regs[i]=U32_MAX; invalid(device()); }
    d=device(); d.psp=false; setup(2,0,2048,0,4095); invalid(d);
    d=device(); d.gmc.xgmi.hive_id=5; e=d;
    assert(!same(&d,&e)); d.hive=&d; e.hive=&e; assert(!same(&d,&e));
    e.hive=d.hive; assert(same(&d,&e)); e.gmc.xgmi.hive_id=6; assert(!same(&d,&e));
    e.gmc.xgmi.hive_id=5; amdgpu_use_xgmi_p2p=false; assert(!same(&d,&e));
    d=device(); e=device();
    d.gmc.xgmi.num_physical_nodes=e.gmc.xgmi.num_physical_nodes=2;
    d.gmc.xgmi.node_segment_size=e.gmc.xgmi.node_segment_size=32ULL<<30;
    d.gmc.xgmi.node_id=100; e.gmc.xgmi.node_id=101;
    e.gmc.xgmi.physical_node_id=1;
    struct amdgpu_device *members[]={&d};
    struct mock_hive h={1,{members,1}};
    assert(!admit(&e,&h));
    e.gmc.xgmi.node_id=100; assert(admit(&e,&h)==-EINVAL);
    e.gmc.xgmi.node_id=101; e.gmc.xgmi.physical_node_id=0; assert(admit(&e,&h)==-EINVAL);
    e.gmc.xgmi.physical_node_id=1; e.gmc.xgmi.node_segment_size=1; assert(admit(&e,&h)==-EINVAL);
    e.gmc.xgmi.node_segment_size=32ULL<<30; e.gmc.xgmi.num_physical_nodes=4; assert(admit(&e,&h)==-EINVAL);
    e.gmc.xgmi.num_physical_nodes=2; h.number_devices=2; assert(admit(&e,&h)==-EINVAL);
    puts("IFLB unit tests PASS (mock registers, hive identities, membership)");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / 'iflb.c'
    exe = Path(tmp) / 'iflb'
    c.write_text(source)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
