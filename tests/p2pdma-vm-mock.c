#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
typedef uint8_t u8;
typedef uint16_t u16;
#define __init
#define __initdata
#define __ro_after_init
#define early_param(a,b)
#define late_initcall(a)
#define CONFIG_X86 1
#define X86_FEATURE_HYPERVISOR 1
#define X86_HYPER_KVM 1
#define X86_HYPER_NATIVE 0
#define PCI_EXP_TYPE_ENDPOINT 0
#define PCI_BASE_CLASS_DISPLAY 3
#define PCI_VENDOR_ID_ATI 0x1002
#define PCI_DEVFN(s,f) (((s)<<3)|(f))
#define smp_store_release(p,v) (*(p)=(v))
#define smp_load_acquire(p) (*(p))
#define pr_info(...) ((void)0)
#define pr_warn(...) ((void)0)
struct pci_host_bridge { int id; };
struct pci_bus { struct pci_host_bridge *host; int domain, number; };
struct device { bool registered; };
struct pci_dev {
    struct pci_bus *bus; struct device dev;
    unsigned class, vendor, device, subsystem_vendor, subsystem_device, devfn, refs, vfs;
    bool disconnected, untrusted, is_virtfn, pcie; int type;
};
static bool hypervisor = true;
static int hyper_type = X86_HYPER_KVM;
static struct pci_host_bridge host1={1},host2={2};
static struct pci_bus bus1={&host1,0,1},bus2={&host1,0,2},bus3={&host1,0,3};
static struct pci_dev devs[3];
static bool boot_cpu_has(int ignored) { (void)ignored; return hypervisor; }
static bool hypervisor_is_type(int type) {return type==hyper_type;}
static int hex_to_bin(char c) { if(c>='0'&&c<='9') return c-'0'; if(c>='a'&&c<='f') return c-'a'+10; if(c>='A'&&c<='F') return c-'A'+10; return -1; }
static bool pci_dev_is_disconnected(struct pci_dev *d) {return d->disconnected;}
static bool device_is_registered(struct device *d) {return d->registered;}
static unsigned pci_num_vf(struct pci_dev *d) {return d->vfs;}
static bool pci_is_pcie(struct pci_dev *d) {return d->pcie;}
static int pci_pcie_type(struct pci_dev *d) {return d->type;}
static struct pci_host_bridge *pci_find_host_bridge(struct pci_bus *b) {return b->host;}
static struct pci_dev *pci_get_domain_bus_and_slot(int dom, unsigned bus, unsigned fn) {
    for(unsigned i=0;i<3;i++) if(devs[i].bus->domain==dom && (unsigned)devs[i].bus->number==bus && devs[i].devfn==fn && devs[i].dev.registered) {devs[i].refs++; return &devs[i];}
    return NULL;
}
static void pci_dev_put(struct pci_dev *d) { if(d) {assert(d->refs);d->refs--;}}
#include "vm-helper.c"
enum { PCI_P2PDMA_MAP_NOT_SUPPORTED = -1, PCI_P2PDMA_MAP_THRU_HOST_BRIDGE = 2 };
static bool mock_cpu_support, mock_whitelist, p2pdma_force_host_bridge;
static unsigned recalc_count;
static bool cpu_supports_p2pdma(void) { return mock_cpu_support; }
static bool host_bridge_whitelist(struct pci_dev *a, struct pci_dev *b, bool acs) {
    (void)a; (void)b; (void)acs; return mock_whitelist;
}
static int map_gate(struct pci_dev *provider, struct pci_dev *client) {
    int map_type = PCI_P2PDMA_MAP_THRU_HOST_BRIDGE;
    bool acs_redirects = false;
#include "vm-gate.c"
}
static int calc_map_type_and_dist(struct pci_dev *a, struct pci_dev *b, int *dist, bool verbose) {
    (void)dist; (void)verbose; recalc_count++; return map_gate(a,b);
}
static int map_cache(struct pci_dev *pdev, struct pci_dev *client, int cached) {
    int dist;
#include "vm-cache.c"
    return cached;
}
#define A "0000:01:00.0@1002:73a1:1002:0e34"
#define B "0000:02:00.0@1002:73a1:1002:0e34"
#define C "0000:03:00.0@1002:73ab:106b:0222"
#define AB A "," B
#define AC A "," C
static void reset(void) {
    p2pdma_vm_requested_count=0; p2pdma_vm_invalid=false; p2pdma_vm_bound_count=0;
    memset(p2pdma_vm_bound,0,sizeof(p2pdma_vm_bound));
    hypervisor=true;hyper_type=X86_HYPER_KVM;bus2.host=&host1;bus3.host=&host1;
    for(unsigned i=0;i<3;i++) devs[i]=(struct pci_dev){.bus=i==0?&bus1:i==1?&bus2:&bus3,.dev={true},.class=0x030000,.vendor=0x1002,.device=i==2?0x73ab:0x73a1,.subsystem_vendor=i==2?0x106b:0x1002,.subsystem_device=i==2?0x0222:0x0e34,.pcie=true};
}
static void check_denied(void) { assert(!p2pdma_vm_bind_pairs()); assert(!p2pdma_vm_bound_count); assert(!p2pdma_vm_pair_allowed(&devs[0],&devs[1])); for(unsigned i=0;i<3;i++) assert(!devs[i].refs); }
int main(void) {
    reset();check_denied();assert(!p2pdma_native_host());
    reset();assert(!p2pdma_vm_pair_setup(AB));assert(!p2pdma_vm_bind_pairs());assert(p2pdma_vm_bound_count==1);assert(p2pdma_vm_pair_allowed(&devs[0],&devs[1]));assert(p2pdma_vm_pair_allowed(&devs[1],&devs[0]));assert(!p2pdma_vm_pair_allowed(&devs[0],&devs[2]));assert(!p2pdma_vm_pair_allowed(&devs[0],&devs[0]));assert(devs[0].refs==1 && devs[1].refs==1);
    struct pci_dev replacement=devs[1];assert(!p2pdma_vm_pair_allowed(&devs[0],&replacement));
    devs[1].disconnected=true;assert(!p2pdma_vm_pair_allowed(&devs[0],&devs[1]));devs[1].disconnected=false;
    devs[1].dev.registered=false;assert(!p2pdma_vm_pair_allowed(&devs[0],&devs[1]));devs[1].dev.registered=true;
    devs[1].vfs=1;assert(!p2pdma_vm_pair_allowed(&devs[0],&devs[1]));devs[1].vfs=0;
    reset();assert(!p2pdma_vm_pair_setup(AB));assert(!p2pdma_vm_pair_setup(AC));assert(!p2pdma_vm_bind_pairs());assert(p2pdma_vm_bound_count==2);assert(p2pdma_vm_pair_allowed(&devs[0],&devs[2]));assert(!p2pdma_vm_pair_allowed(&devs[1],&devs[2]));
    reset();assert(!p2pdma_vm_pair_setup(AB));assert(p2pdma_vm_pair_setup(B "," A)==-EINVAL);check_denied();
    reset();assert(p2pdma_vm_pair_setup(NULL)==-EINVAL);assert(p2pdma_vm_pair_setup(AB)==-EINVAL);check_denied();
    reset();assert(p2pdma_vm_pair_setup(A "," A)==-EINVAL);check_denied();
    reset();assert(p2pdma_vm_pair_setup("0000:01:20.0@1002:73a1:1002:0e34," B)==-EINVAL);check_denied();
    reset();assert(p2pdma_vm_pair_setup("0000:01:00.8@1002:73a1:1002:0e34," B)==-EINVAL);check_denied();
    reset();assert(p2pdma_vm_pair_setup(AB "x")==-EINVAL);check_denied();
    reset();assert(p2pdma_vm_pair_setup("0000:01:00.0@1002:73a1:1002:0g34," B)==-EINVAL);check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));hypervisor=false;hyper_type=X86_HYPER_NATIVE;assert(p2pdma_native_host());check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));hyper_type=2;assert(!p2pdma_native_host());check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));bus2.host=&host2;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));devs[1].subsystem_device=0x0e35;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));devs[1].is_virtfn=true;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));devs[1].vfs=1;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));devs[1].untrusted=true;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));devs[1].class=0x020000;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));devs[1].pcie=false;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));devs[1].type=4;check_denied();
    reset();assert(!p2pdma_vm_pair_setup(AB));assert(!p2pdma_vm_pair_setup(AC));devs[2].subsystem_device=0x0223;check_denied();
    reset();for(unsigned i=0;i<P2PDMA_VM_MAX_PAIRS;i++) { char p[66]; snprintf(p,sizeof(p),"0000:01:00.0@1002:73a1:1002:0e34,0000:%02x:00.0@1002:73a1:1002:0e34",i+2); assert(!p2pdma_vm_pair_setup(p));}assert(p2pdma_vm_pair_setup(AC)==-EINVAL);check_denied();
    reset(); mock_cpu_support=false; mock_whitelist=false; p2pdma_force_host_bridge=false;
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    p2pdma_force_host_bridge=true;
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    hypervisor=false; hyper_type=X86_HYPER_NATIVE;
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_THRU_HOST_BRIDGE);
    hypervisor=true; hyper_type=X86_HYPER_KVM; p2pdma_force_host_bridge=false;
    mock_cpu_support=true;
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_THRU_HOST_BRIDGE);
    mock_cpu_support=false; mock_whitelist=true;
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_THRU_HOST_BRIDGE);
    mock_whitelist=false;
    assert(!p2pdma_vm_pair_setup(AB)); assert(!p2pdma_vm_bind_pairs());
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_THRU_HOST_BRIDGE);
    assert(map_gate(&devs[0],&devs[2])==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    recalc_count=0;
    assert(map_cache(&devs[0],&devs[1],PCI_P2PDMA_MAP_NOT_SUPPORTED)==PCI_P2PDMA_MAP_THRU_HOST_BRIDGE);
    assert(recalc_count==1);
    devs[1].disconnected=true;
    assert(map_cache(&devs[0],&devs[1],PCI_P2PDMA_MAP_THRU_HOST_BRIDGE)==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    assert(recalc_count==2);
    assert(map_cache(&devs[0],&devs[2],PCI_P2PDMA_MAP_NOT_SUPPORTED)==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    assert(recalc_count==2);
    puts("VM P2PDMA parser, identity, binding, map-gate and cache mock tests PASS"); return 0;
}
