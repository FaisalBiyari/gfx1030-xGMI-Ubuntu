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
struct device_driver { const char *name; };
struct device { bool registered, bound; struct device_driver *driver; };
struct notifier_block { int (*notifier_call)(struct notifier_block *, unsigned long, void *); };
#define BUS_NOTIFY_BOUND_DRIVER 1
#define BUS_NOTIFY_UNBIND_DRIVER 2
#define BUS_NOTIFY_DEL_DEVICE 3
#define NOTIFY_DONE 0
#define BIT(n) (1UL<<(n))
#define READ_ONCE(v) (v)
#define WRITE_ONCE(p,v) ((p)=(v))
#define cmpxchg(p,old,new) ((void)(*(p)==(old) ? (*(p)=(new)) : *(p)))
static int pci_bus_type;
static struct notifier_block *registered_notifier;
static bool notifier_failure;
static struct device_driver amd_driver={"amdgpu"}, vfio_driver={"vfio-pci"};
static int bus_register_notifier(int *bus, struct notifier_block *nb) {
    (void)bus; if(notifier_failure) return -EINVAL; assert(!registered_notifier); registered_notifier=nb; return 0;
}
static int bus_unregister_notifier(int *bus, struct notifier_block *nb) {
    (void)bus; assert(registered_notifier==nb); registered_notifier=NULL; return 0;
}
static void device_lock(struct device *d) { (void)d; }
static void device_unlock(struct device *d) { (void)d; }
static bool device_is_bound(struct device *d) { return d->bound; }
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
#include "bare-helper.c"
enum { PCI_P2PDMA_MAP_NOT_SUPPORTED = -1, PCI_P2PDMA_MAP_THRU_HOST_BRIDGE = 2 };
static bool mock_cpu_support, mock_whitelist;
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
    memset(p2pdma_bare_ids,0,sizeof(p2pdma_bare_ids));
    memset(p2pdma_bare_edges,0,sizeof(p2pdma_bare_edges));
    memset(p2pdma_bare_devs,0,sizeof(p2pdma_bare_devs));
    memset(p2pdma_bare_state,0,sizeof(p2pdma_bare_state));
    p2pdma_bare_present=0; p2pdma_bare_seen=false; p2pdma_bare_enable=false;
    p2pdma_bare_invalid=false; p2pdma_bare_ready=false;
    registered_notifier=NULL; notifier_failure=false;
    hypervisor=true;hyper_type=X86_HYPER_KVM;bus2.host=&host1;bus3.host=&host1;
    for(unsigned i=0;i<3;i++) devs[i]=(struct pci_dev){.bus=i==0?&bus1:i==1?&bus2:&bus3,.dev={.registered=true},.class=0x030000,.vendor=0x1002,.device=i==2?0x73ab:0x73a1,.subsystem_vendor=i==2?0x106b:0x1002,.subsystem_device=i==2?0x0222:0x0e34,.pcie=true};
}
static void check_denied(void) { assert(!p2pdma_vm_bind_pairs()); assert(!p2pdma_vm_bound_count); assert(!p2pdma_vm_pair_allowed(&devs[0],&devs[1])); for(unsigned i=0;i<3;i++) assert(!devs[i].refs); }
static void native_reset(void) {
    reset(); hypervisor=false; hyper_type=X86_HYPER_NATIVE;
    mock_cpu_support=false; mock_whitelist=false;
}
static void native_ids(void) {
    assert(!p2pdma_bare_gpu_setup("0@" A));
    assert(!p2pdma_bare_gpu_setup("1@" B));
    assert(!p2pdma_bare_pair_setup("0,1"));
}
static void native_policy(void) { assert(!p2pdma_force_setup("1")); native_ids(); }
static void native_denied(void) {
    assert(!p2pdma_bare_bind()); assert(!p2pdma_bare_ready && !registered_notifier);
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    for(unsigned i=0;i<3;i++) assert(!devs[i].refs);
}
static void owner(unsigned i, struct device_driver *drv) {
    devs[i].dev.driver=drv; devs[i].dev.bound=true;
    if(registered_notifier) registered_notifier->notifier_call(registered_notifier,BUS_NOTIFY_BOUND_DRIVER,&devs[i].dev);
}
static void test_native(void) {
    native_reset(); native_denied();
    native_reset(); assert(!p2pdma_force_setup("0")); native_denied();
    native_reset(); assert(!p2pdma_force_setup("1")); native_denied();
    native_reset(); native_ids(); native_denied();
    native_reset(); assert(!p2pdma_force_setup("0")); native_ids(); native_denied();
    native_reset(); assert(p2pdma_force_setup(NULL)==-EINVAL); native_ids(); native_denied();
    native_reset(); assert(p2pdma_force_setup("yes")==-EINVAL); native_ids(); native_denied();
    native_reset(); native_policy(); assert(p2pdma_force_setup("0")==-EINVAL); native_denied();
    native_reset(); native_policy(); assert(p2pdma_bare_pair_setup("1,0")==-EINVAL); native_denied();
    native_reset(); native_policy(); assert(p2pdma_bare_gpu_setup("2@" A)==-EINVAL); native_denied();
    native_reset(); native_policy(); assert(p2pdma_bare_gpu_setup("1@" C)==-EINVAL); native_denied();
    native_reset(); native_policy(); assert(p2pdma_bare_pair_setup("1,1")==-EINVAL); native_denied();
    native_reset(); native_policy(); assert(p2pdma_bare_pair_setup("x,1")==-EINVAL); native_denied();
    native_reset(); native_policy(); assert(!p2pdma_bare_pair_setup("1,2")); native_denied();
    native_reset(); native_policy(); assert(!p2pdma_bare_gpu_setup("2@" C)); native_denied();
    native_reset(); native_policy(); devs[1].subsystem_device=0x0e35; native_denied();
    native_reset(); native_policy(); devs[1].is_virtfn=true; native_denied();
    native_reset(); native_policy(); devs[1].vfs=1; native_denied();
    native_reset(); native_policy(); devs[1].untrusted=true; native_denied();
    native_reset(); native_policy(); bus2.host=&host2; native_denied();
    native_reset(); native_policy(); hypervisor=true; hyper_type=X86_HYPER_KVM; native_denied();
    native_reset(); native_policy(); hypervisor=false; hyper_type=2; native_denied();
    native_reset(); native_policy(); owner(1,&vfio_driver); native_denied();
    native_reset(); native_policy(); notifier_failure=true; native_denied();
    native_reset(); native_policy(); owner(0,&amd_driver); owner(1,&amd_driver);
    assert(!p2pdma_bare_bind() && p2pdma_bare_ready && registered_notifier);
    assert(p2pdma_bare_pair(&devs[0],&devs[1],true));
    assert(p2pdma_bare_pair(&devs[1],&devs[0],true));
    assert(!p2pdma_bare_pair(&devs[0],&devs[2],true));
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_THRU_HOST_BRIDGE);
    assert(map_gate(&devs[0],&devs[2])==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    struct pci_dev replacement=devs[1]; assert(!p2pdma_bare_pair(&devs[0],&replacement,false));
    recalc_count=0;
    assert(map_cache(&devs[0],&devs[1],PCI_P2PDMA_MAP_NOT_SUPPORTED)==PCI_P2PDMA_MAP_THRU_HOST_BRIDGE);
    assert(recalc_count==1);
    devs[1].vfs=1; assert(!p2pdma_bare_pair(&devs[0],&devs[1],true)); devs[1].vfs=0;
    registered_notifier->notifier_call(registered_notifier,BUS_NOTIFY_UNBIND_DRIVER,&devs[1].dev);
    assert(!p2pdma_bare_pair(&devs[0],&devs[1],true));
    assert(map_cache(&devs[0],&devs[1],PCI_P2PDMA_MAP_THRU_HOST_BRIDGE)==PCI_P2PDMA_MAP_NOT_SUPPORTED);
    assert(recalc_count==2); owner(1,&amd_driver); assert(!p2pdma_bare_pair(&devs[0],&devs[1],true));
    native_reset(); native_policy(); assert(!p2pdma_bare_bind() && p2pdma_bare_ready);
    assert(!p2pdma_bare_pair(&devs[0],&devs[1],true)); owner(0,&amd_driver); owner(1,&amd_driver);
    assert(p2pdma_bare_pair(&devs[0],&devs[1],true));
    registered_notifier->notifier_call(registered_notifier,BUS_NOTIFY_DEL_DEVICE,&devs[1].dev);
    assert(!p2pdma_bare_pair(&devs[0],&devs[1],true));
    native_reset(); native_policy(); assert(!p2pdma_bare_bind()); owner(0,&amd_driver); owner(1,&vfio_driver);
    assert(!p2pdma_bare_pair(&devs[0],&devs[1],true)); owner(1,&amd_driver); assert(!p2pdma_bare_pair(&devs[0],&devs[1],true));
    native_reset(); native_policy(); assert(!p2pdma_bare_gpu_setup("2@" C)); assert(!p2pdma_bare_pair_setup("0,2"));
    owner(0,&amd_driver);owner(1,&amd_driver);owner(2,&amd_driver);assert(!p2pdma_bare_bind());
    assert(p2pdma_bare_pair(&devs[0],&devs[1],true));assert(p2pdma_bare_pair(&devs[0],&devs[2],true));assert(!p2pdma_bare_pair(&devs[1],&devs[2],true));
    native_reset(); assert(!p2pdma_force_setup("1"));
    for(unsigned i=0;i<8;i++) { char p[35]; snprintf(p,sizeof(p),"%x@0000:%02x:00.0@1002:73a1:1002:0e34",i,i+1); assert(!p2pdma_bare_gpu_setup(p)); }
    for(unsigned i=0;i<8;i++) for(unsigned j=i+1;j<8;j++) {char p[4];snprintf(p,sizeof(p),"%x,%x",i,j);assert(!p2pdma_bare_pair_setup(p));}
    assert(p2pdma_bare_present==0xff);for(unsigned i=0;i<8;i++) assert(p2pdma_bare_edges[i]==(0xff ^ BIT(i)));
    puts("Native P2PDMA parser, pair scope, driver lifecycle and cache mock tests PASS");
}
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
    reset(); mock_cpu_support=false; mock_whitelist=false;
    assert(map_gate(&devs[0],&devs[1])==PCI_P2PDMA_MAP_NOT_SUPPORTED);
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
    puts("VM P2PDMA parser, identity, binding, map-gate and cache mock tests PASS");
    test_native(); return 0;
}
