#!/usr/bin/env python3
"""Read-only detection of known legacy boot automation. Never retire it automatically."""
import argparse
import os
from pathlib import Path
import re
import stat
import subprocess

UNIT_RE = re.compile(r'^(?:macpro2019localai-postboot-verify|bare-p2p)(?:@[^/.]*)?\.(?:service|timer|path|socket)(?:\.d)?$')
MARKERS = ('macpro2019localai-postboot-verify', '/var/lib/macpro2019localai/pending.conf',
           'bare-p2p.service', 'bare-p2p.timer', 'bare-p2p.path', 'bare-p2p.socket',
           'bare-p2p@', '/bare-p2p')
ARTIFACTS = ('/usr/local/sbin/macpro2019localai-postboot-verify',
             '/var/lib/macpro2019localai/pending.conf',
             '/usr/local/sbin/bare-p2p', '/usr/local/sbin/bare-p2p.sh',
             '/usr/local/bin/bare-p2p', '/usr/local/bin/bare-p2p.sh',
             '/etc/default/grub.d/gfx1030-xgmi-p2p.cfg')
UNIT_DIRS = (
    '/etc/systemd/system.control', '/run/systemd/system.control', '/run/systemd/transient',
    '/run/systemd/generator.early', '/etc/systemd/system', '/etc/systemd/system.attached',
    '/run/systemd/system', '/run/systemd/system.attached', '/run/systemd/generator',
    '/usr/local/lib/systemd/system', '/usr/lib/systemd/system', '/lib/systemd/system',
    '/run/systemd/generator.late',
)
UNIT_SUFFIXES = ('.service', '.timer', '.path', '.socket', '.target', '.conf')
MAX_UNIT = 1024 * 1024


def command(args):
    return subprocess.run(['/usr/bin/systemctl', '--system', '--no-pager', *args],
                          check=True, capture_output=True, text=True, timeout=30,
                          env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'}).stdout


def known(name):
    return UNIT_RE.fullmatch(name) is not None


def mask(path):
    return path.is_symlink() and os.readlink(path) == '/dev/null'


def unit_findings(root, paths):
    """Inspect names, enablement links, drop-ins and literal helper references."""
    findings = set()
    visited = set()

    def walk_error(exc):
        raise exc

    for directory in sorted(set(paths)):
        base = root / directory.lstrip('/')
        if not os.path.lexists(base):
            continue
        if not base.is_dir():
            raise ValueError('unreadable unit directory: ' + str(base))
        real = base.resolve(strict=True)
        if real in visited:
            continue
        visited.add(real)
        for folder, dirs, files in os.walk(base, followlinks=False, onerror=walk_error):
            for name in dirs + files:
                path = Path(folder) / name
                if known(name):
                    # A direct mask at a unit search-path root is inert.
                    if path.parent == base and not name.endswith('.d') and mask(path):
                        continue
                    findings.add('legacy unit artifact: ' + str(path))
                    continue
                if path.is_symlink():
                    target = Path(os.readlink(path))
                    if known(target.name) or any(marker in str(target) for marker in MARKERS):
                        findings.add('legacy unit link: ' + str(path))
                    if path.is_dir() and name.endswith(('.d', '.wants', '.requires', '.upholds')):
                        findings.add('unreviewed linked unit directory: ' + str(path))
                if not name.endswith(UNIT_SUFFIXES) or path.is_dir() or mask(path):
                    continue
                if not path.exists():
                    # Broken nonlegacy enablement links are not executable.
                    continue
                st = path.stat()
                if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_UNIT:
                    raise ValueError('cannot inspect unit file: ' + str(path))
                with path.open('rb') as stream:
                    data = stream.read(MAX_UNIT + 1)
                if len(data) > MAX_UNIT:
                    raise ValueError('unit file exceeds inspection limit: ' + str(path))
                text = data.decode('utf-8')
                for line in text.splitlines():
                    if line.lstrip().startswith(('#', ';')):
                        continue
                    if any(marker in line for marker in MARKERS):
                        findings.add('legacy helper/unit reference: ' + str(path))
                        break
    return findings


def manager_findings(call=command):
    # Query the live system manager rather than assuming an absent on-disk
    # unit cannot still have an active process or queued activation.
    paths = call(['show', '--property=UnitPath', '--value']).split()
    if not paths or any(not p.startswith(('/etc/', '/run/', '/usr/', '/lib/')) or
                        '..' in Path(p).parts for p in paths):
        raise ValueError('unknown or unavailable systemd unit search path')
    findings = set()
    output = call(['list-units', '--all', '--plain', '--full', '--no-legend'])
    other_units = []
    for line in output.splitlines():
        fields = line.split()
        if not fields:
            continue
        if known(fields[0]):
            if len(fields) < 4 or fields[1:4] not in (['masked', 'inactive', 'dead'],
                                                       ['not-found', 'inactive', 'dead']):
                findings.add('legacy unit loaded/active: ' + fields[0])
        elif fields[0].endswith(('.service', '.timer', '.path', '.socket')):
            other_units.append(fields[0])
    # Inspect cached definitions as well as files: a renamed loaded service
    # may still refer to a removed helper, or expose the old name as an alias.
    props = ('Id', 'Names', 'FragmentPath', 'SourcePath', 'DropInPaths',
             'ExecCondition', 'ExecStartPre', 'ExecStart', 'ExecStartPost',
             'ExecStop', 'ExecStopPost', 'ExecReload', 'Triggers', 'TriggeredBy')
    for start in range(0, len(other_units), 32):
        batch = other_units[start:start+32]
        data = call(['show', *['--property=' + p for p in props], '--', *batch])
        blocks = [block for block in data.strip().split('\n\n') if block.strip()]
        if len(blocks) != len(batch):
            raise ValueError('incomplete loaded systemd unit evidence')
        for block in blocks:
            fields = {}
            for line in block.splitlines():
                key, sep, value = line.partition('=')
                if not sep or key not in props or key in fields:
                    raise ValueError('unreviewed systemd property output')
                fields[key] = value
            if not fields.get('Id') or not fields.get('Names'):
                raise ValueError('missing systemd loaded unit identity')
            if (any(known(n) for n in fields['Names'].split()) or
                    any(marker in value for value in fields.values() for marker in MARKERS)):
                findings.add('legacy reference in loaded unit: ' + fields['Id'])
    for line in call(['list-jobs', '--no-legend', '--full']).splitlines():
        for field in line.split():
            if known(field):
                findings.add('legacy systemd job: ' + field)
    return paths, findings


def inspect(root=Path('/'), call=command):
    paths, findings = manager_findings(call)
    findings.update(unit_findings(root, (*UNIT_DIRS, *paths)))
    for name in ARTIFACTS:
        if os.path.lexists(root / name.lstrip('/')):
            findings.add('legacy artifact: ' + name)
    return sorted(findings)


def require_clean():
    findings = inspect()
    if findings:
        raise ValueError('legacy automation not retired:\n' + '\n'.join(findings) +
                         '\nSee docs/LEGACY-MIGRATION.md; do not reboot blindly')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-clean', action='store_true', required=True)
    parser.parse_args()
    try:
        if os.geteuid() != 0:
            raise ValueError('root required for complete system-manager and filesystem inspection')
        require_clean()
        print('LEGACY_POLICY=NO_KNOWN_CONFLICTS (not a complete service/process audit)')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'LEGACY_POLICY=FAIL: {exc}\n')


if __name__ == '__main__':
    main()
