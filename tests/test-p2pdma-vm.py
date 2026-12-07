#!/usr/bin/env python3
"""Compile the actual VM/native policy helpers and composed gate/cache wiring.

The PCI objects, boot environment and reference counts are mocked. This is
not a kernel compilation, a DMA transaction or host-side qualification.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'patches/suite'
HARNESS = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).with_name('p2pdma-vm-mock.c')


def postimages(path):
    result = []
    for line in path.read_text().splitlines(keepends=True):
        if line.startswith('@@ '):
            result.append([])
        elif result and line.startswith((' ', '+')):
            result[-1].append(line[1:])
    return [''.join(hunk) for hunk in result]


def extract(hunks, start, end):
    hits = [h for h in hunks if start in h and end in h]
    assert len(hits) == 1, (start, end)
    return hits[0].split(start, 1)[1].split(end, 1)[0]


vm = postimages(PATCH_DIR / 'p2pdma-vm-guest.patch')
bare = postimages(PATCH_DIR / 'p2pdma-bare-force.patch')
marker = '/* Local VM exception: explicit, boot-bound GPU pairs, never a topology guess. */\n'
helper = marker + extract(vm, marker, 'static unsigned long map_types_idx(')
bare_marker = '/* Native exception: explicit GPU identities and edges, not a global bypass. */\n'
bare_helper = bare_marker + extract(bare, bare_marker, 'static unsigned long map_types_idx(')
gate = 'map_through_host_bridge:\n' + extract(bare, 'map_through_host_bridge:\n', '\t\t\treturn map_type;\n') + '\t\t\treturn map_type;\n'
cache = '\t/* Re-evaluate bound pairs rather than consuming stale BDF cache entries. */\n'
cache += extract(bare, cache, '\n\trcu_read_lock();')
assert 'p2pdma_vm_pair_allowed(provider, client)' in gate
assert 'p2pdma_bare_pair(provider, client, true)' in gate
assert 'p2pdma_bare_pair(pdev, client, false)' in cache
assert 'return calc_map_type_and_dist(pdev, client, &dist, false);' in cache

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    (tmp / 'vm-helper.c').write_text(helper)
    (tmp / 'bare-helper.c').write_text(bare_helper)
    (tmp / 'vm-gate.c').write_text(gate.split('\n', 1)[1] + '\t\treturn PCI_P2PDMA_MAP_NOT_SUPPORTED;\n\t}\n\treturn map_type;\n')
    (tmp / 'vm-cache.c').write_text(cache)
    exe = tmp / 'test'
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=undefined', '-I', str(tmp), str(HARNESS), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
