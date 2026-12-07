#!/usr/bin/env python3
"""Exercise actual local patch arithmetic and staged git-apply failure paths.

Tests use synthetic address spaces and source fixtures, not real PCI devices.
"""
import difflib
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATCHES = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'patches'
HELPER = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / 'scripts/apply-pci-series.py'
LOCAL = PATCHES / 'suite/pci-child-window-align.patch'
LOCAL_NAME = 'suite/pci-child-window-align.patch'
UPSTREAM_ID = 'a' * 40
UPSTREAM_NAME = 'upstream/aaaaaaaa.patch'

spec = importlib.util.spec_from_file_location('pci_series', HELPER)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


def check_arithmetic(tmp):
    added = '\n'.join(line[1:] for line in LOCAL.read_text().splitlines()
                      if line.startswith('+') and not line.startswith('+++ '))
    expression = re.findall(r'^\s*size \+= (.+);$', added, re.M)
    guard = re.findall(r'^\s*if \((.+)\)\s*\n\s*goto bad_alignment;', added, re.M)
    assert len(expression) == len(guard) == 1
    assert '__ffs64(align)' in added
    src = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
typedef uint64_t resource_size_t;
#define max(a,b) ((a)>(b)?(a):(b))
#define ALIGN(x,a) (((x)+(a)-1)&~((a)-1))
#define M (1ULL<<20)
#define G (1ULL<<30)
static uint64_t contribution(uint64_t r_size, uint64_t align) {
    uint64_t size=0;
    size += EXPR;
    return size;
}
static bool valid_alignment(uint64_t align) {
    if (GUARD) goto bad_alignment;
    return true;
bad_alignment:
    return false;
}
/* A deliberately simple descending-alignment placement model, not Linux. */
struct req { uint64_t size, align; };
static bool fits(const struct req *r, unsigned n, uint64_t capacity) {
    uint64_t pos=0;
    for (unsigned i=0;i<n;i++) {
        if (!valid_alignment(r[i].align) || pos>UINT64_MAX-(r[i].align-1))
            return false;
        pos=ALIGN(pos,r[i].align);
        if (pos>capacity || r[i].size>capacity-pos) return false;
        pos+=r[i].size;
    }
    return true;
}
int main(void) {
    assert(valid_alignment(32*G) && valid_alignment(128ULL*1024*G));
    assert(!valid_alignment(0) && !valid_alignment(3*M));
    assert(contribution(32*G,32*G)==32*G);
    assert(contribution(0,32*G)==32*G);
    assert(contribution(256,256)==256);
    assert(contribution(32*G+2*M,32*G)==64*G);
    struct req duo[]={{32*G+2*M,32*G},{32*G+2*M,32*G}};
    uint64_t stock=2*(32*G+2*M), padded=2*contribution(duo[0].size,duo[0].align);
    assert(!fits(duo,2,stock));
    assert(!fits(duo,2,96*G));
    assert(fits(duo,2,96*G+2*M));
    assert(fits(duo,2,padded) && padded==128*G);
    struct req nested[]={{padded,32*G},{padded,32*G},{256*M,256*M}};
    uint64_t need=2*contribution(padded,32*G)+contribution(256*M,256*M);
    assert(fits(nested,3,need));
    assert(!fits(nested,3,need-1));
    struct req mixed[]={{32*G+2*M,32*G},{8*G+M,8*G},{2*M,2*M}};
    uint64_t budget=0;
    for (unsigned i=0;i<3;i++) budget+=contribution(mixed[i].size,mixed[i].align);
    assert(fits(mixed,3,budget));
    puts("PCI arithmetic and placement model: PASS");
}
'''.replace('EXPR', expression[0]).replace('GUARD', guard[0])
    c = tmp / 'arithmetic.c'
    exe = tmp / 'arithmetic'
    c.write_text(src)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)


def reconstruct_preimage(patch):
    """Place exact old hunk text at its original line offsets in a fixture."""
    lines = []
    old_start = None
    expected = 0
    old = []
    def flush():
        if old_start is None:
            return
        assert len(old) == expected and len(lines) <= old_start
        lines.extend(['/* fixture filler */'] * (old_start - len(lines)))
        lines.extend(old)
    for line in patch.splitlines():
        if line.startswith('@@ '):
            flush()
            match = re.match(r'@@ -(\d+),(\d+) \+', line)
            old_start, expected = int(match[1]) - 1, int(match[2])
            old = []
        elif old_start is not None and line.startswith((' ', '-')):
            old.append(line[1:])
    flush()
    return '\n'.join(lines) + '\n/* fixture end */\n'


def test_staging(tmp):
    patches = tmp / 'patches'
    source = tmp / 'source'
    (patches / 'suite').mkdir(parents=True)
    (patches / 'upstream').mkdir()
    (source / 'drivers/pci').mkdir(parents=True)
    local = patches / LOCAL_NAME
    local.write_bytes(LOCAL.read_bytes())
    first = patches / UPSTREAM_NAME
    a = 'one\ntwo\nthree\nfour\nfive\n'
    b = a.replace('three', 'changed')
    first.write_text(f'From {UPSTREAM_ID} Mon Sep 17 00:00:00 2001\n'
                     'diff --git a/example.c b/example.c\n' + ''.join(difflib.unified_diff(
                         a.splitlines(True), b.splitlines(True), 'a/example.c', 'b/example.c')))
    manifest = patches / 'pci-series.txt'
    manifest.write_text(f'{UPSTREAM_ID}  {UPSTREAM_NAME}\nLOCAL  {LOCAL_NAME}\n')
    sums = patches / 'SHA256SUMS'
    sums.write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(patches)}\n'
                            for p in (first, local, manifest)))
    f = source / 'example.c'
    g = source / 'drivers/pci/setup-bus.c'
    original = reconstruct_preimage(local.read_text())
    f.write_text(a)
    g.write_text(original)
    result = helper.apply_series(source, patches, check=True)
    assert [p['status'] for p in result['patches']] == ['APPLIED', 'APPLIED']
    assert f.read_text() == a and g.read_text() == original
    result = helper.apply_series(source, patches)
    assert f.read_text() == b and g.read_text() != original
    assert helper.digest(g) == result['after']['drivers/pci/setup-bus.c']
    result = helper.apply_series(source, patches, check=True)
    assert [p['status'] for p in result['patches']] == ['ALREADY_PRESENT', 'ALREADY_PRESENT']
    # If a later patch fails, the successful earlier stage must not leak.
    f.write_text(a)
    g.write_text('incompatible\n')
    try:
        helper.apply_series(source, patches)
    except ValueError:
        pass
    else:
        raise AssertionError('source drift accepted')
    assert f.read_text() == a and g.read_text() == 'incompatible\n'
    # A modified series manifest cannot silently omit an upstream fix.
    manifest.write_text(f'LOCAL  {LOCAL_NAME}\n')
    try:
        helper.apply_series(source, patches)
    except ValueError as exc:
        assert 'manifest checksum' in str(exc)
    else:
        raise AssertionError('tampered manifest accepted')
    assert f.read_text() == a
    print('PCI staging and failure isolation: PASS')


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    check_arithmetic(tmp)
    test_staging(tmp)
