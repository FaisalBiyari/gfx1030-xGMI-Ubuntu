#!/usr/bin/env python3
"""Explicit, recoverable stock-policy GRUB trial and promotion workflow."""
import argparse
import hashlib
import json
import stat
import os
from pathlib import Path
import subprocess

import boot_state as journal
import grub_policy as grub
import package_integrity as pkg
import legacy_policy as legacy

require = pkg.require
run = pkg.run


def audit():
    legacy.require_clean()
    here = Path(__file__).resolve().parent
    pkg.secure_boot()
    pkg.check_companion_baseline()
    run(['/usr/bin/python3', str(here / 'gpu-p2p-detect.py'), '--check-clean'])
    run(['/usr/bin/python3', str(here / 'iommu_policy.py'), '--check-install'])
    grub.check_layout()


def assert_entry(expected):
    require(grub.snapshot(expected['release']) == expected,
            'entry or boot files changed: ' + expected['release'])


def assert_config(state):
    require(grub.digest(grub.CFG) == state['config_sha256'],
            'generated GRUB config changed; inspect and recover manually')


def running(entry):
    require(os.uname().release == entry['release'], 'unexpected running kernel')
    grub.current_matches(entry, Path('/proc/cmdline').read_text())


def environment(saved, next_entry='', allow_failure=False):
    env = grub.read_env(allow_failure=allow_failure)
    require(env.get('saved_entry') == saved and env.get('next_entry', '') == next_entry,
            'unexpected GRUB saved/next entry; manual recovery required')
    return env


def write_env(saved, next_entry='', allow_failure=False):
    # Caller has journaled the intent and verified the prior environment.
    # Never restore raw grubenv bytes or overwrite unrelated variables.
    # One grub-editenv operation; not a crash-atomic disk transaction.
    run(['grub-editenv', str(grub.ENV), 'set', 'saved_entry=' + saved,
         'next_entry=' + next_entry])
    environment(saved, next_entry, allow_failure=allow_failure)


def transition(state, phase, **changes):
    state = dict(state, phase=phase, **changes)
    journal.save(state)
    return state


def state_for(*phases):
    state = journal.checked_state(journal.load())
    require(state['phase'] in phases, 'invalid phase: ' + state['phase'])
    if state['phase'] not in ('installing', 'rolling-back', 'rollback-pending', 'rolled-back'):
        assert_config(state)
    return state


def require_new_boot(state):
    require(journal.boot_id() != state['scheduled_boot'], 'a different boot is required')


def verify_target(state):
    pkg.verify_installed(state['abi'])
    _, _, expected = pkg.bundle_spec(state['abi'])
    held = set(run(['apt-mark', 'showhold']).splitlines())
    require({p for p, _ in expected.values()} <= held, 'target package holds changed')
    assert_entry(state['target'])
    run(['modinfo', '-k', state['target']['release'], 'amdgpu'])
    run(['/usr/bin/python3', str(Path(__file__).resolve().parent / 'iommu_policy.py'),
         '--check-config', '/boot/config-' + state['target']['release']])


def probe():
    audit()
    require(journal.load() is None, 'existing boot journal; inspect status')
    fallback = grub.snapshot(os.uname().release)
    running(fallback)
    # Never silently change the default of an unqualified GRUB setup.
    environment(fallback['id'])
    state = {'schema': 1, 'host': journal.host_id(), 'phase': 'probe-arming',
             'fallback': fallback, 'scheduled_boot': journal.boot_id(),
             'config_sha256': grub.digest(grub.CFG)}
    journal.save(state)
    write_env(fallback['id'], fallback['id'])
    transition(state, 'probe-pending')
    print('BASELINE_PROBE_SCHEDULED: reboot manually into the known-good kernel')


def confirm_baseline():
    audit()
    state = state_for('probe-pending')
    require_new_boot(state)
    assert_entry(state['fallback'])
    running(state['fallback'])
    environment(state['fallback']['id'])
    transition(state, 'baseline', baseline_boot=journal.boot_id())
    print('BASELINE_QUALIFIED: one-shot consumption observed on known-good kernel')


def install_begin(abi, manifest):
    audit()
    state = state_for('baseline')
    fallback = state['fallback']
    assert_entry(fallback)
    running(fallback)
    environment(fallback['id'])
    # A later ordinary boot of the unchanged fallback is allowed only if
    # the saved selection and exact boot arguments still match.
    krel, _, _ = pkg.bundle_spec(abi)
    require(krel != fallback['release'], 'target equals fallback')
    require(pkg.DIGEST.fullmatch(manifest), 'invalid approved manifest digest')
    transition(state, 'installing', abi=abi, manifest_sha256=manifest, target_release=krel,
               baseline_boot=journal.boot_id())
    print('INSTALL_INTENT_RECORDED')


def install_finish(abi):
    audit()
    state = state_for('installing')
    require(state['abi'] == abi and state['baseline_boot'] == journal.boot_id(),
            'installation identity or running boot changed')
    assert_entry(state['fallback'])
    running(state['fallback'])
    environment(state['fallback']['id'])
    target = grub.snapshot(state['target_release'])
    require(target['args'] == state['fallback']['args'] and
            target['boot_uuid'] == state['fallback']['boot_uuid'],
            'target boot arguments or boot filesystem differ from fallback')
    state = dict(state, target=target, config_sha256=grub.digest(grub.CFG))
    verify_target(state)
    transition(state, 'installed')
    print('INSTALL_BOOT_STATE_VERIFIED: fallback remains saved default')


def trial():
    audit()
    state = state_for('installed')
    assert_entry(state['fallback'])
    running(state['fallback'])
    verify_target(state)
    environment(state['fallback']['id'])
    state = transition(state, 'trial-arming', scheduled_boot=journal.boot_id())
    write_env(state['fallback']['id'], state['target']['id'])
    transition(state, 'trial-pending')
    print('TRIAL_SCHEDULED: reboot manually; fallback remains the saved default')


def confirm_trial():
    audit()
    state = state_for('trial-pending')
    require_new_boot(state)
    assert_entry(state['fallback'])
    verify_target(state)
    running(state['target'])
    environment(state['fallback']['id'])
    transition(state, 'trial-booted', trial_boot=journal.boot_id())
    print('TRIAL_BOOT_OBSERVED: physical qualification still required')


def qualification_report(path, state):
    require(path is not None, 'operator-reviewed qualification report required')
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= 256 * 1024,
            'qualification report must be a bounded regular file')
    data = path.read_bytes()
    require(len(data) <= 256 * 1024, 'qualification report too large')
    report = json.loads(data)
    require(isinstance(report, dict) and set(report) ==
            {'schema', 'host', 'trial_boot', 'target', 'manifest_sha256', 'gates', 'operator_approval'},
            'invalid qualification report schema')
    require(report['schema'] == 1 and report['host'] == state['host'] and
            report['trial_boot'] == state['trial_boot'] and report['target'] == state['target'] and
            report['manifest_sha256'] == state['manifest_sha256'],
            'report not bound to this trial and package bundle')
    gates = {'boot', 'storage', 'gpu', 'iommu', 'workload', 'fallback'}
    require(isinstance(report['gates'], dict) and set(report['gates']) == gates and
            all(value == 'PASS' for value in report['gates'].values()) and report['operator_approval'] is True,
            'all required qualification gates and explicit operator approval required')
    return hashlib.sha256(data).hexdigest()


def promote(report, report_digest):
    audit()
    state = state_for('trial-booted')
    require(state['trial_boot'] == journal.boot_id(), 'not the observed trial boot')
    require(pkg.DIGEST.fullmatch(report_digest) and qualification_report(report, state) == report_digest,
            'approved qualification report SHA-256 mismatch')
    assert_entry(state['fallback'])
    verify_target(state)
    running(state['target'])
    environment(state['fallback']['id'])
    transition(state, 'promoting', qualification_report_sha256=report_digest)
    write_env(state['target']['id'])
    transition(state, 'promoted', qualification_report_sha256=report_digest)
    print('PROMOTED: qualification digest recorded; fallback retained')


def rollback():
    legacy.require_clean()
    # No target verification: rollback must remain possible after target failure.
    grub.check_layout()
    # A failed installation can legitimately regenerate the config. For
    # rollback, revalidate the exact fallback and accept no foreign IDs.
    state = journal.checked_state(journal.load())
    require(state['phase'] != 'rolled-back', 'rollback already confirmed')
    fallback = state['fallback']
    assert_entry(fallback)
    env = grub.read_env(allow_failure=True)
    known = {fallback['id']}
    if 'target' in state:
        known.add(state['target']['id'])
    require(env.get('saved_entry') in known and
            env.get('next_entry', '') in known | {''},
            'unrelated GRUB selection; recover manually')
    state = transition(state, 'rolling-back', scheduled_boot=journal.boot_id(),
                       config_sha256=grub.digest(grub.CFG))
    write_env(fallback['id'], allow_failure=True)
    if os.uname().release == fallback['release']:
        running(fallback)
        transition(state, 'rolled-back')
        print('ROLLED_BACK: known-good kernel running; packages retained')
    else:
        transition(state, 'rollback-pending', scheduled_boot=journal.boot_id())
        print('ROLLBACK_PENDING: reboot manually into fallback')


def confirm_rollback():
    legacy.require_clean()
    grub.check_layout()
    state = state_for('rollback-pending')
    assert_config(state)
    require_new_boot(state)
    assert_entry(state['fallback'])
    running(state['fallback'])
    environment(state['fallback']['id'])
    transition(state, 'rolled-back')
    print('ROLLED_BACK: fallback boot observed; packages retained')


def archive():
    legacy.require_clean()
    grub.check_layout()
    state = state_for('rolled-back')
    assert_config(state)
    require(not run(['dpkg', '--audit']).strip(), 'resolve incomplete dpkg state before archival')
    assert_entry(state['fallback'])
    running(state['fallback'])
    environment(state['fallback']['id'])
    print('ARCHIVED=' + str(journal.archive()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status', 'probe', 'confirm-baseline', 'install-begin',
                        'install-finish', 'trial', 'confirm-trial', 'promote', 'rollback',
                        'confirm-rollback', 'archive'))
    parser.add_argument('--abi')
    parser.add_argument('--manifest-sha256')
    parser.add_argument('--qualification-sha256')
    parser.add_argument('--qualification-report', type=Path)
    args = parser.parse_args()
    fd = None
    try:
        require(os.geteuid() == 0, 'run as root from a reviewed checkout')
        os.umask(0o077)
        # Installer passes an inherited locked descriptor; this is an internal
        # privileged interface, not an authorization boundary against root.
        if args.action in ('install-begin', 'install-finish'):
            require(args.abi is not None, 'ABI required')
            require(os.fstat(9).st_ino == journal.LOCK.stat().st_ino and
                    os.fstat(9).st_dev == journal.LOCK.stat().st_dev,
                    'installer lock not inherited')
            import fcntl
            fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            fd = journal.lock()
        if args.action == 'status':
            state = journal.load()
            if state is not None:
                journal.checked_state(state)
            print(json.dumps(state, indent=2, sort_keys=True))
        elif args.action == 'install-begin':
            install_begin(args.abi, args.manifest_sha256 or '')
        elif args.action == 'install-finish':
            install_finish(args.abi)
        elif args.action == 'promote':
            promote(args.qualification_report, args.qualification_sha256 or '')
        else:
            globals()[args.action.replace('-', '_')]()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'BOOT_POLICY=FAIL: {exc}; inspect state, do not reboot blindly\n')
    finally:
        if fd is not None:
            os.close(fd)


if __name__ == '__main__':
    main()
