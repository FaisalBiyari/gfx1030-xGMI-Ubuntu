#!/usr/bin/env python3
"""Synthetic sysfs and boot evidence; no real GPU or boot mutation."""
import contextlib
import copy
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hardware_verify as h
import package_integrity as pkg

G = 1024**3
REL, VER, _ = pkg.bundle_spec('4345')
SIGNATURE = 'Ubuntu ' + VER + '-generic 7.0.0'
MPX = '1002:73ab:106b:0222'
V620 = '1002:73a1:1002:0e34'
CONFIG = '''CONFIG_IOMMU_SUPPORT=y
CONFIG_INTEL_IOMMU=y
CONFIG_AMD_IOMMU=y
CONFIG_IRQ_REMAP=y
CONFIG_IOMMU_DEFAULT_DMA_STRICT=y
CONFIG_CMDLINE=""
CONFIG_HSA_AMD=y
CONFIG_HSA_AMD_SVM=y
CONFIG_HSA_AMD_P2P=y
CONFIG_PCI_P2PDMA=y
CONFIG_DEVICE_PRIVATE=y
CONFIG_ZONE_DEVICE=y
CONFIG_DRM_AMDGPU=m
CONFIG_VERSION_SIGNATURE="''' + SIGNATURE + '"\n'


def resource(start=32*G, size=32*G, flags=h.PREF64, index=0):
    rows = ['0x0 0x0 0x0'] * 7
    rows[index] = f'{start:#x} {start+size-1:#x} {flags:#x}'
    return '\n'.join(rows) + '\n'


class Evidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bus = self.root / 'sys/bus/pci/devices'
        self.bus.mkdir(parents=True)
        self.driver = self.root / 'sys/bus/pci/drivers/amdgpu'
        self.driver.mkdir(parents=True)
        self.kfd = self.root / 'sys/devices/virtual/kfd/kfd/topology/nodes'
        self.kfd.mkdir(parents=True)
        self.write(self.kfd / '0/gpu_id', '0')
        self.expected = {'schema': 1, 'release': REL, 'gpus': {}, 'hives': []}
        self.log = []
        self.write(self.root / 'proc/version_signature', SIGNATURE)
        self.write(self.root / 'proc/cmdline', 'quiet')
        self.write(self.root / 'boot' / ('config-' + REL), CONFIG)
        self.write(self.root / 'sys/module/amdgpu/srcversion', 'TESTSRC')

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)

    def gpu(self, index, pci_id=MPX, size=32*G, vram=32*G, visible=32*G, domain=0, gfx=100300):
        bdf = f'{domain:04x}:{index:02x}:00.0'
        p = self.root / 'sys/devices' / f'pci{domain:04x}:00' / bdf
        p.mkdir(parents=True)
        (self.bus / bdf).symlink_to(p)
        for key, val in zip(('vendor','device','subsystem_vendor','subsystem_device'), pci_id.split(':')):
            self.write(p / key, '0x' + val)
        self.write(p / 'class', '0x030000')
        (p / 'driver').symlink_to(self.driver)
        (p / 'config').write_bytes(b'\x02\x10' + int(pci_id.split(':')[1], 16).to_bytes(2,'little') + b'\x02\x00')
        self.write(p / 'resource', resource(index * 64 * G, size))
        self.write(p / 'mem_info_vram_total', str(vram))
        self.write(p / 'mem_info_vis_vram_total', str(visible))
        minor = 128 + index
        render = self.root / 'sys/class/drm' / f'renderD{minor}'
        render.mkdir(parents=True)
        (render / 'device').symlink_to(p)
        node = self.kfd / str(index)
        self.write(node / 'gpu_id', str(index+100))
        self.write(node / 'properties', f'domain {domain}\nlocation_id {index*256}\nvendor_id 4098\n'
                   f'device_id {int(pci_id.split(":")[1],16)}\ndrm_render_minor {minor}\nhive_id 0\n'
                   f'gfx_target_version {gfx}\n')
        self.expected['gpus'][bdf] = {'pci_id': pci_id, 'min_bar_bytes': size,
                                    'min_vram_bytes': vram, 'min_visible_vram_bytes': visible,
                                    'gfx_target_version': gfx}
        self.log.append('amdgpu ' + bdf + ': initialized')
        return bdf

    def hive(self, indexes, ident):
        names = [f'0000:{i:02x}:00.0' for i in indexes]
        hive = (self.bus / names[0]).resolve() / 'xgmi_hive_info'
        self.write(hive / 'xgmi_hive_id', str(ident))
        for n, (i, bdf) in enumerate(zip(indexes, names)):
            p = (self.bus / bdf).resolve()
            if n:
                (p / 'xgmi_hive_info').symlink_to(hive)
            self.write(p / 'xgmi_device_id', str(ident*100+n+1))
            self.write(p / 'xgmi_physical_id', str(n))
            (hive / f'node{n+1}').symlink_to(p)
            props = self.kfd / str(i) / 'properties'
            props.write_text(props.read_text().replace('hive_id 0', f'hive_id {ident}'))
            self.log.append(f'amdgpu {bdf}: XGMI: node {n} of {len(names)}-node hive detected')
        self.expected['hives'].append(names)

    def collect(self):
        devices = h.inventory(self.root)
        return devices, h.kfd_inventory(self.root, devices)

    def check(self):
        devices, nodes = self.collect()
        h.check_inventory(devices, nodes, self.expected)
        return devices, nodes

    def expectation_file(self):
        path = self.root / 'expected.json'
        path.write_text(json.dumps(self.expected))
        return path

    def test_standalone_small_bar_and_cpu_node(self):
        self.gpu(1, V620, size=256*1024**2, visible=256*1024**2)
        self.check()

    def test_two_independent_hives_and_mixed_pcie(self):
        for i in range(1,5):
            self.gpu(i)
        self.gpu(5,V620)
        self.hive([1,2], 100)
        self.hive([3,4], 200)
        d,_ = self.check()
        self.assertEqual(h.check_geometry('\n'.join(self.log), d), [])
        self.assertEqual(h.pair_evidence(d['0000:01:00.0'],d['0000:02:00.0']), 'reported-shared-hive')
        self.assertNotEqual(h.pair_evidence(d['0000:01:00.0'],d['0000:03:00.0']), 'reported-shared-hive')

    def test_checked_in_expectation_examples(self):
        examples = Path(__file__).resolve().parents[1] / 'examples'
        standalone = h.load_expected(examples / 'hardware-standalone-v620.json')
        mixed = h.load_expected(examples / 'hardware-independent-hives.json')
        self.assertEqual(standalone['release'], REL)
        self.assertEqual(mixed['release'], REL)
        self.assertEqual(len(standalone['gpus']), 1)
        self.assertEqual(standalone['hives'], [])
        self.assertEqual(len(mixed['gpus']), 5)
        self.assertEqual(sorted(map(len, mixed['hives'])), [2, 2])

    def test_checked_in_standalone_matches_synthetic_evidence(self):
        profile = h.load_expected(Path(__file__).resolve().parents[1] /
                                  'examples/hardware-standalone-v620.json')
        self.gpu(1, V620, size=256*1024**2, visible=256*1024**2)
        devices, nodes = self.collect()
        h.check_inventory(devices, nodes, profile)
        self.assertEqual(self.invoke(['--expect', str(Path(__file__).resolve().parents[1] /
                         'examples/hardware-standalone-v620.json')])[0], 0)

    def test_checked_in_independent_hives_match_synthetic_evidence(self):
        profile_path = Path(__file__).resolve().parents[1] / 'examples/hardware-independent-hives.json'
        profile = h.load_expected(profile_path)
        for i in range(1, 5):
            self.gpu(i)
        self.gpu(5, V620)
        self.hive([1, 2], 100)
        self.hive([3, 4], 200)
        devices, nodes = self.collect()
        h.check_inventory(devices, nodes, profile)
        self.assertEqual(self.invoke(['--expect', str(profile_path)])[0], 0)
        profile['hives'] = [list(profile['gpus'])[:4]]
        with self.assertRaises(ValueError):
            h.check_inventory(devices, nodes, profile)

    def test_wrong_hive_partition(self):
        for i in range(1,5):
            self.gpu(i)
        self.hive([1,2], 10)
        self.hive([3,4], 20)
        self.expected['hives'] = [list(self.expected['gpus'])]
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_physical_node(self):
        self.gpu(1); b = self.gpu(2)
        self.hive([1,2], 10)
        self.write(self.bus / b / 'xgmi_physical_id','0')
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_reciprocal_hive_member(self):
        a = self.gpu(1); self.gpu(2)
        self.hive([1,2], 10)
        (self.bus / a / 'xgmi_hive_info/node2').unlink()
        with self.assertRaises(ValueError):
            self.check()

    def test_partial_hive_attribute(self):
        a = self.gpu(1)
        self.write(self.bus / a / 'xgmi_device_id','123')
        with self.assertRaises(ValueError):
            h.inventory(self.root)

    def test_non_mpx_hive_rejected(self):
        self.gpu(1,V620); self.gpu(2,V620)
        self.hive([1,2],10)
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_and_extra_expected_gpu(self):
        a = self.gpu(1)
        expected = copy.deepcopy(self.expected)
        self.gpu(2)
        d,n = self.collect()
        with self.assertRaises(ValueError):
            h.check_inventory(d,n,expected)
        del d[a]
        with self.assertRaises(ValueError):
            h.check_inventory(d,n,self.expected)

    def test_wrong_driver_and_vf(self):
        a = self.gpu(1)
        d,n = self.collect()
        d[a].driver = 'vfio-pci'
        with self.assertRaises(ValueError):
            h.check_inventory(d,n,self.expected)
        d[a].driver = 'amdgpu'; d[a].vf = True
        with self.assertRaises(ValueError):
            h.check_inventory(d,n,self.expected)

    def test_memory_decode_disabled(self):
        a = self.gpu(1)
        p = self.bus / a / 'config'
        p.write_bytes(p.read_bytes()[:4]+b'\0\0')
        with self.assertRaises(ValueError):
            h.inventory(self.root)

    def test_bar_flags_and_rom_ignored(self):
        for flags in (h.PREF64|0x20000000, h.PREF64|0x10000000, 0x200):
            self.assertEqual(h.parse_bars(resource(flags=flags)), ())
        self.assertEqual(h.parse_bars(resource(index=6)), ())
        for start,size in ((32*G+1,32*G),(32*G,31*G),(0,32*G)):
            with self.assertRaises(ValueError):
                h.parse_bars(resource(start,size))

    def test_overlapping_gpu_bars(self):
        self.gpu(1); b=self.gpu(2)
        self.write(self.bus / b / 'resource',resource(64*G))
        with self.assertRaises(ValueError):
            self.check()

    def test_vram_and_bar_expectations(self):
        a = self.gpu(1)
        for key in ('min_bar_bytes','min_vram_bytes','min_visible_vram_bytes'):
            self.expected['gpus'][a][key] = 64*G
            with self.assertRaises(ValueError):
                self.check()
            self.expected['gpus'][a][key] = 32*G

    def test_kfd_domain_and_render_mapping(self):
        self.gpu(1,domain=1)
        self.check()
        prop = self.kfd / '1/properties'
        prop.write_text(prop.read_text().replace('domain 1','domain 0'))
        with self.assertRaises(ValueError):
            self.collect()

    def test_kfd_duplicate_gpu_id(self):
        self.gpu(1); self.gpu(2)
        self.write(self.kfd / '2/gpu_id','101')
        with self.assertRaises(ValueError):
            self.collect()

    def test_kfd_synthetic_id_does_not_create_hive(self):
        a=self.gpu(1,V620)
        prop=self.kfd / '1/properties'
        prop.write_text(prop.read_text().replace('hive_id 0','hive_id 256'))
        d,n=self.check()
        self.assertEqual(d[a].hive,0)
        self.assertEqual(n[a]['reported_kfd_hive_id'],256)

    def test_wrong_kfd_architecture(self):
        a=self.gpu(1)
        self.expected['gpus'][a]['gfx_target_version']=90000
        with self.assertRaises(ValueError):
            self.check()

    def test_faults_and_geometry_are_not_counts(self):
        self.gpu(1); self.gpu(2)
        self.hive([1,2],10)
        d,_=self.collect()
        log='\n'.join(self.log)
        self.assertEqual(h.log_evidence(log,d),([],True))
        self.assertEqual(h.check_geometry('',d),list(d))
        with self.assertRaises(ValueError):
            h.check_geometry(log.replace('2-node','4-node'),d)
        faults,covered=h.log_evidence(log+'\nPSP load kdb failed',d)
        self.assertTrue(covered and faults)
        self.assertFalse(h.log_evidence('',d)[1])

    def test_expected_schema_and_duplicate_keys(self):
        a=self.gpu(1)
        path=self.expectation_file()
        self.assertEqual(h.load_expected(path),self.expected)
        path.write_text(path.read_text().replace('"schema": 1','"schema": 1, "schema": 1'))
        with self.assertRaises(ValueError):
            h.load_expected(path)
        self.expected['gpus'][a]['min_bar_bytes']=True
        with self.assertRaises(ValueError):
            h.load_expected(self.expectation_file())

    def test_config_and_running_signature(self):
        self.assertEqual(h.verify_running_version(self.root,VER),SIGNATURE)
        h.verify_config(self.root,REL)
        with gzip.open(self.root/'proc/config.gz','wt') as f:
            f.write(CONFIG)
        h.verify_config(self.root,REL)
        with gzip.open(self.root/'proc/config.gz','wt') as f:
            f.write(CONFIG.replace('CONFIG_HSA_AMD_P2P=y','CONFIG_HSA_AMD_P2P=n'))
        with self.assertRaises(ValueError):
            h.verify_config(self.root,REL)
        self.write(self.root/'proc/version_signature','Ubuntu wrong 7.0.0')
        with self.assertRaises(ValueError):
            h.verify_running_version(self.root,VER)

    def invoke(self,args, **overrides):
        def command(cmd):
            if cmd[0]=='modinfo':
                return REL+' SMP' if cmd[-2]=='vermagic' else 'TESTSRC'
            if cmd[0]=='dmesg':
                if overrides.get('log_error'):
                    raise subprocess.CalledProcessError(1,cmd)
                return '\n'.join(self.log)
            if cmd[0]=='/usr/bin/python3':
                return 'IOMMU_PROFILE=native-candidate MACPRO7_1=0 CONFIG_DEFAULT=CONFIG_IOMMU_DEFAULT_DMA_STRICT\n'
            raise AssertionError(cmd)
        output=io.StringIO()
        with patch.object(h.os,'geteuid',return_value=0), \
             patch.object(h.os,'uname',return_value=type('Uname',(),{'release':REL})()), \
             patch.object(h,'run',side_effect=command), \
             patch.object(pkg,'verify_installed'), \
             patch.dict(h.os.environ,{},clear=True), contextlib.redirect_stdout(output):
            result=h.main(args, self.root)
        return result,output.getvalue()

    def test_cli_metadata_pass_and_p2p_not_tested(self):
        self.gpu(1); self.gpu(2)
        args=['--expect',str(self.expectation_file())]
        self.assertEqual(self.invoke(args)[0],0)
        code,out=self.invoke(args+['--p2p','--strict'])
        self.assertEqual(code,2)
        self.assertIn('P2P=NOT_TESTED',out)
        self.assertNotIn('P2P=PASS',out)

    def test_cli_missing_evidence_and_failure(self):
        self.gpu(1)
        self.assertEqual(self.invoke([])[0],2)
        args=['--expect',str(self.expectation_file())]
        self.assertEqual(self.invoke(args,log_error=True)[0],2)
        self.log.append('PSP load kdb failed')
        self.assertEqual(self.invoke(args+['--p2p'])[0],1)

    def test_cli_experimental_option_incomplete(self):
        self.gpu(1)
        self.write(self.root/'proc/cmdline','quiet p2pdma_force_host_bridge=1')
        self.assertEqual(self.invoke(['--expect',str(self.expectation_file())])[0],2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
