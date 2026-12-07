#!/usr/bin/env python3
"""Conservative GRUB entry and boot-environment evidence for managed trials."""
import hashlib
from pathlib import Path
import re
import shlex
import stat

from package_integrity import require, run
from iommu_policy import check_baseline

ID = re.compile(r'[A-Za-z0-9_.:+-]+')
RELEASE = re.compile(r'[A-Za-z0-9][A-Za-z0-9.+_-]{0,100}')
UUID = r'[0-9A-Fa-f-]+'
CFG = Path('/boot/grub/grub.cfg')
ENV = Path('/boot/grub/grubenv')


def digest(path):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022
            and st.st_size > 0, f'untrusted or empty boot file: {path}')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def section(text, name):
    tag = '/etc/grub.d/' + name
    pattern = r'^### BEGIN ' + re.escape(tag) + r' ###\n(.*?)^### END ' + re.escape(tag) + r' ###$'
    parts = re.findall(pattern, text, re.M | re.S)
    require(len(parts) == 1, 'missing or ambiguous generated GRUB section: ' + name)
    return parts[0]


def check_header(text):
    header = section(text, '00_header')
    # Match the ordinary Ubuntu saved-default/one-shot branch, not a
    # general GRUB interpreter. New generator variants need qualification.
    lines = [l.strip() for l in header.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    branch = [
        'if [ "${next_entry}" ] ; then',
        'set default="${next_entry}"',
        'set next_entry=',
        'save_env next_entry',
        'set boot_once=true',
        'else',
        'set default="${saved_entry}"',
        'fi',
    ]
    # GRUB 2.14 may have a guarded external env_block branch. We only
    # support the normal file, and read_env refuses an env_block variable.
    external_save = ['if [ "${env_block}" ] ; then',
                     'save_env -f "${env_block}" next_entry', 'else',
                     'save_env next_entry', 'fi']
    external_load = ['if [ "${env_block}" ] ; then',
                     'set env_block="(${root})${env_block}"',
                     'export env_block', 'load_env -f "${env_block}"', 'fi']
    def replace_block(block, replacement):
        matches = [i for i in range(len(lines)) if lines[i:i+len(block)] == block]
        require(len(matches) <= 1, 'ambiguous external environment guard')
        if matches:
            i = matches[0]
            lines[i:i+len(block)] = replacement
    replace_block(external_load, [])
    replace_block(external_save, ['save_env next_entry'])
    matches = [i for i in range(len(lines)) if lines[i:i+len(branch)] == branch]
    require(len(matches) == 1 and lines.count('load_env') == 1
            and lines.index('load_env') < matches[0], 'unsupported saved-default/one-shot GRUB header')
    assignments = re.findall(r'^\s*set\s+default\s*=.*$', text, re.M)
    require([a.strip() for a in assignments] == [branch[1], branch[6]],
            'unexpected default selection in generated GRUB')
    require(not re.search(r'^\s*savedefault(?:\s|$)', text, re.M),
            'automatic savedefault is enabled')
    require(not re.search(r'^\s*(?:set\s+)?fallback\s*=', text, re.M),
            'custom GRUB fallback policy unsupported')
    # Any remaining external accesses are unsupported except the known
    # guarded saved_entry write in the unused savedefault function.
    alt = [l for l in lines if re.match(r'(?:save_env|load_env)\s+(?:-f|--file)', l)]
    require(all(l == 'save_env -f "${env_block}" saved_entry' for l in alt) and len(alt) <= 1,
            'alternate GRUB environment unsupported')
    require(not re.search(r'^\s*(?:save_env|load_env)\s+(?:-f|--file)', text.replace(header, ''), re.M),
            'external environment access outside header')


def parse_entry(text, release):
    require(RELEASE.fullmatch(release), 'invalid kernel release')
    linux = section(text, '10_linux')
    # Generated Ubuntu entries are line-oriented. Ignore top-level simple
    # and recovery entries; require the unique advanced normal entry.
    submenu = None
    current = None
    entries = []
    ids = set()
    gfxmode = False
    for raw in linux.splitlines():
        line = raw.strip()
        if gfxmode:
            if line == '}':
                gfxmode = False
            else:
                require(not line.startswith(('menuentry ', 'submenu ', 'function ')), 'unexpected gfxmode body')
            continue
        if line == 'function gfxmode {' and not ids and current is None and submenu is None:
            gfxmode = True
            continue
        if line.startswith(('menuentry ', 'submenu ')):
            tokens = shlex.split(line, comments=False)
            require(tokens[-1] == '{', 'unsupported GRUB declaration')
            options = [i for i, token in enumerate(tokens) if token in ('--id', '$menuentry_id_option')]
            require(len(options) == 1 and options[0] + 1 < len(tokens) - 1,
                    'missing or ambiguous GRUB entry ID')
            ident = tokens[options[0]+1]
            require(ID.fullmatch(ident) and ident not in ids, 'invalid or duplicate GRUB entry ID')
            ids.add(ident)
            if tokens[0] == 'submenu':
                require(submenu is None and current is None, 'nested GRUB submenu unsupported')
                submenu = ident
            else:
                require(current is None, 'nested GRUB menuentry unsupported')
                current = [submenu, ident, []]
        elif line == '}':
            if current is not None:
                entries.append(current)
                current = None
            else:
                require(submenu is not None, 'unexpected GRUB closing brace')
                submenu = None
        elif current is not None:
            current[2].append(raw)
    require(current is None and submenu is None and not gfxmode, 'unterminated GRUB entry')
    matches = []
    for parent, ident, body in entries:
        match = re.fullmatch(r'gnulinux-' + re.escape(release) + r'-advanced-(' + UUID + ')', ident)
        if match and parent == 'gnulinux-advanced-' + match[1]:
            matches.append((parent, ident, body))
    require(len(matches) == 1, 'expected one stable advanced normal GRUB entry for ' + release)
    parent, ident, body = matches[0]
    require(not any(re.match(r'^\s*initrdfail(?:\s|$)', l) for l in body),
            'automatic initramfs retry in selected entry is unsupported for one-shot safety')
    # IDs must not be shadowed by another generated/custom section.
    require(text.count("'" + ident + "'") + text.count('"' + ident + '"') == 1 and
            text.count("'" + parent + "'") + text.count('"' + parent + '"') == 1,
            'ambiguous GRUB identifiers outside Linux section')
    commands = [shlex.split(l.strip(), comments=False) for l in body
                if re.match(r'^\s*(linux(?:efi|16)?|initrd(?:efi|16)?)\s', l)]
    require(len(commands) == 2 and commands[0][0] == 'linux' and commands[1][0] == 'initrd',
            'unsupported or ambiguous linux/initrd commands')
    require(len(commands[0]) >= 3 and len(commands[1]) >= 2, 'missing kernel/initrd path')
    args = commands[0][2:]
    require(all(not re.search(r'[$;|&<>(){}]', a) or a == '$vt_handoff' for a in args),
            'dynamic or complex kernel arguments unsupported')
    check_baseline(' '.join(args))
    require(not re.search(r'disable[-_]acs[-_]redir|config[-_]acs|pcie[-_]acs[-_]override|acs[-_]override',
                          ' '.join(args)), 'experimental ACS option in managed entry')
    require(sum(a.startswith('root=') for a in args) == 1, 'missing or ambiguous root argument')
    require(not any(a.startswith(('init=', 'rdinit=', 'BOOT_IMAGE=')) or a in ('single', 'recovery', 'emergency')
                    for a in args), 'non-normal boot entry')
    # The generated search commands may have separate hinted/unhinted
    # branches; both must select the same filesystem as the boot artifacts.
    roots = []
    for line in body:
        if re.match(r'^\s*search\s', line):
            tokens = shlex.split(line.strip())
            require('--fs-uuid' in tokens and '--set=root' in tokens and
                    len(tokens) >= 4 and re.fullmatch(UUID, tokens[-1]),
                    'unsupported boot filesystem search')
            roots.append(tokens[-1])
    require(roots and len(set(roots)) == 1, 'missing or ambiguous boot filesystem UUID')
    require(not any(re.match(r'^\s*(?:configfile|source|chainloader|normal|loopback)\b', l)
                    for l in body), 'indirect boot commands unsupported')
    return {'id': parent + '>' + ident, 'linux': commands[0][1], 'args': args,
            'search_uuid': roots[0],
            'initrds': commands[1][1:],
            'body_sha256': hashlib.sha256('\n'.join(body).encode()).hexdigest()}


def current_matches(entry, cmdline):
    args = shlex.split(cmdline)
    image = [a for a in args if a.startswith('BOOT_IMAGE=')]
    require(image == ['BOOT_IMAGE=' + entry['linux']], 'running BOOT_IMAGE differs from entry')
    actual = [a for a in args if not a.startswith('BOOT_IMAGE=')]
    expected = entry['args']
    variants = [expected]
    if '$vt_handoff' in expected:
        variants = [[a for a in expected if a != '$vt_handoff'],
                    ['vt.handoff=7' if a == '$vt_handoff' else a for a in expected]]
    require(actual in variants, 'running kernel arguments differ from managed entry')


def check_layout():
    for path in (CFG, ENV):
        digest(path)
        require(path.resolve() == path, 'symlinked GRUB path unsupported')
        require(run(['findmnt', '-n', '-o', 'FSTYPE', '-T', str(path)]).strip() == 'ext4',
                'only plain ext4 GRUB environment is supported')
    require(CFG.stat().st_dev == ENV.stat().st_dev, 'split GRUB config/environment unsupported')
    require(not run(['grub-probe', '--target=abstraction', str(ENV)]).strip(),
            'abstracted GRUB disk (RAID/LVM/crypt) unsupported')
    device = run(['grub-probe', '--target=device', str(ENV)]).strip()
    require(device.startswith('/dev/') and '\n' not in device and
            run(['lsblk', '-dn', '-o', 'TYPE', device]).strip() in ('disk', 'part'),
            'not a plain disk or partition')
    require(not Path('/boot/grub/custom.cfg').exists() and
            not Path('/boot/grub/custom.cfg').is_symlink(), 'custom GRUB config unsupported')
    run(['grub-script-check', str(CFG)])


def read_env(allow_failure=False):
    values = {}
    for line in run(['grub-editenv', str(ENV), 'list']).splitlines():
        key, sep, value = line.partition('=')
        require(sep and key not in values, 'malformed GRUB environment')
        values[key] = value
    allowed = {'saved_entry', 'next_entry', 'prev_saved_entry', 'recordfail',
               'boot_success', 'boot_indeterminate', 'menu_auto_hide', 'initrdfail', 'prev_entry'}
    require(not (values.keys() - allowed), 'unreviewed GRUB environment variable')
    require(not values.get('prev_saved_entry'), 'previous saved entry pending')
    require(not values.get('prev_entry') and values.get('initrdfail', '') in ('', '0'),
            'initramfs retry pending; manual recovery required')
    require(allow_failure or values.get('recordfail', '') in ('', '0'), 'boot failure pending')
    return values


def snapshot(release):
    text = CFG.read_text()
    check_header(text)
    entry = parse_entry(text, release)
    paths = [Path('/boot/vmlinuz-' + release), Path('/boot/initrd.img-' + release)]
    def relative(path):
        return run(['grub-mkrelpath', str(path)]).strip()
    require(entry['linux'] == relative(paths[0]) and entry['initrds'][-1] == relative(paths[1]),
            'entry does not load the exact expected boot files')
    extras = entry['initrds'][:-1]
    for extra in extras:
        candidates = [Path('/boot') / name for name in ('intel-ucode.img', 'amd-ucode.img')]
        matched = [p for p in candidates if p.is_file() and relative(p) == extra]
        require(len(matched) == 1 and matched[0] not in paths, 'unqualified early initrd')
        paths.append(matched[0])
    boot_uuid = run(['grub-probe', '--target=fs_uuid', str(paths[0])]).strip()
    require(re.fullmatch(UUID, boot_uuid) and all(run(['grub-probe', '--target=fs_uuid', str(p)]).strip() == boot_uuid
                                                for p in paths), 'boot artifacts not on one verified filesystem')
    require(run(['grub-probe', '--target=fs_uuid', str(ENV)]).strip() == boot_uuid,
            'boot artifacts and environment filesystem differ')
    require(entry['search_uuid'].lower() == boot_uuid.lower(),
            'entry search UUID does not identify the verified boot filesystem')
    entry['header_sha256'] = hashlib.sha256(section(text, '00_header').encode()).hexdigest()
    entry['boot_uuid'] = boot_uuid
    entry['files'] = {str(p): digest(p) for p in paths}
    entry['release'] = release
    return entry
