#!/usr/bin/env python3
"""Root-owned, durable GRUB trial journal. Never reboot or remove packages."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

from package_integrity import require

STATE_DIR = Path('/var/lib/gfx1030-xgmi/boot')
LOCK = Path('/run/gfx1030-xgmi/install.lock')
PHASES = {'probe-arming', 'probe-pending', 'baseline', 'installing', 'installed',
          'trial-arming', 'trial-pending', 'trial-booted', 'promoting', 'promoted',
          'rolling-back', 'rollback-pending', 'rolled-back'}


def secure_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(path.resolve() == path, 'symlinked state directory')
    st = path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o077,
            'state directory must be private and root-owned')
    for parent in path.parents:
        st = parent.stat()
        require(st.st_uid == 0 and not st.st_mode & 0o022,
                'unsafe state directory ancestor: ' + str(parent))


def lock():
    secure_dir(LOCK.parent)
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022,
                'unsafe install/boot lock')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BaseException:
        os.close(fd)
        raise


def load(directory=STATE_DIR):
    secure_dir(directory)
    path = directory / 'state.json'
    if not os.path.lexists(path):
        return None
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o077
            and 0 < st.st_size <= 256 * 1024, 'invalid state file')
    state = json.loads(path.read_text())
    require(isinstance(state, dict) and state.get('schema') == 1 and state.get('phase') in PHASES,
            'unknown boot journal schema or phase')
    return state


def save(state, directory=STATE_DIR):
    secure_dir(directory)
    require(state.get('schema') == 1 and state.get('phase') in PHASES, 'invalid state phase')
    data = (json.dumps(state, sort_keys=True, indent=2) + '\n').encode()
    require(len(data) <= 256 * 1024, 'boot journal too large')
    fd, name = tempfile.mkstemp(prefix='.state-', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, directory / 'state.json')
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if os.path.lexists(name):
            os.unlink(name)


def archive(directory=STATE_DIR):
    """Keep the complete rolled-back journal; never overwrite a prior record."""
    import uuid
    state = load(directory)
    require(state is not None and state['phase'] == 'rolled-back', 'rollback not confirmed')
    old = directory / 'state.json'
    record = directory / ('history-' + str(uuid.uuid4()) + '.json')
    os.link(old, record, follow_symlinks=False)
    # Make the history link durable before retiring the active journal.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
        old.unlink()
        os.fsync(fd)
    finally:
        os.close(fd)
    return record


def boot_id():
    value = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    import uuid
    require(str(uuid.UUID(value)) == value, 'invalid boot identity')
    return value


def host_id():
    value = Path('/etc/machine-id').read_text().strip()
    require(len(value) == 32 and all(c in '0123456789abcdef' for c in value),
            'invalid machine identity')
    return hashlib.sha256(value.encode()).hexdigest()


def checked_state(state):
    require(state is not None and state.get('host') == host_id(),
            'missing journal or journal belongs to another machine')
    return state
